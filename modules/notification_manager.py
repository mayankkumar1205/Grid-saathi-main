"""Consent-first demand-response requests; this module never sends or controls devices."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
import uuid
from typing import Any

from database import db_manager as db
import fairness_engine

REQUEST_STATUSES = ("PENDING", "ACCEPTED", "DECLINED", "NO_RESPONSE", "EXPIRED", "COMPLETED", "WITHDRAWN")
MODES = {"smart_plug_assisted", "manual"}

SMART_PLUG_TITLE = "Grid-Saathi - Energy Reduction Request"
MANUAL_TITLE = SMART_PLUG_TITLE


def notification_copy(mode: str, duration_hours: float) -> dict[str, str]:
    """Return an in-app voluntary request; no external delivery is attempted."""
    hours = float(duration_hours)
    if not math.isfinite(hours) or hours <= 0:
        raise ValueError("Request duration must be a positive number of hours.")
    if mode == "smart_plug_assisted":
        message = (
            "Your neighbourhood is currently experiencing an electricity shortage.\n\n"
            f"We request your voluntary participation in reducing electricity consumption for the next {hours:g} hours.\n\n"
            "Since your household has a smart plug system, you may use your own smart plug application to pause "
            "approved flexible appliances, or switch them off yourself where safe.\n\n"
            "Grid-Saathi does not directly control your smart plug or household electricity supply.\n\n"
            "Would you like to participate?"
        )
    elif mode == "manual":
        message = (
            "Your neighbourhood is currently experiencing an electricity shortage.\n\n"
            f"We request your voluntary participation in reducing electricity consumption for the next {hours:g} hours.\n\n"
            "Please consider manually switching off approved non-essential appliances, such as a geyser or washing "
            "machine, where safe and convenient.\n\n"
            "Grid-Saathi cannot remotely control your household electricity supply.\n\n"
            "Would you like to participate?"
        )
    else:
        raise ValueError("Unknown participation mode.")
    return {"title": SMART_PLUG_TITLE if mode == "smart_plug_assisted" else MANUAL_TITLE, "message": message}


def get_eligible_appliances(households: list[dict[str, Any]],
                            appliances: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Filter flexible loads for a human notification, without requiring Grid-Saathi device access."""
    homes = {str(home.get("household_id", "")): home for home in households}
    eligible, report = [], []
    for appliance in appliances:
        home = homes.get(str(appliance.get("household_id", "")))
        reason = "Eligible for voluntary request"
        if not home:
            reason = "Household record was not found"
        elif not home.get("registered", False):
            reason = "Household is not registered"
        elif not home.get("consent_active", False):
            reason = "Household consent is inactive"
        elif not appliance.get("permission_active", False):
            reason = "Appliance permission is inactive"
        elif appliance.get("critical_status", False) or str(appliance.get("category", "")).casefold() in {
            "medical", "medical equipment", "refrigerator", "refrigeration", "essential lighting",
        }:
            reason = "Critical or protected appliance"
        elif appliance.get("manual_override", False):
            reason = "Household has marked this appliance unavailable"
        elif not appliance.get("available_for_interrupt", True):
            reason = "Appliance is currently unavailable"
        elif str(appliance.get("category", "")).casefold() in {"water pump", "pump"} and (
            not appliance.get("safety_approved", False)
            or not appliance.get("operating_conditions_met", False)
        ):
            reason = "Water pump lacks safety approval or safe operating conditions"
        else:
            try:
                power = float(appliance.get("rated_power_kw", 0))
                if not math.isfinite(power) or power <= 0:
                    reason = "Appliance rated power must be positive and finite"
            except (TypeError, ValueError):
                reason = "Appliance rated power must be positive and finite"
        row = dict(appliance)
        row["household_name"] = home.get("household_name", "") if home else ""
        row["participation_mode"] = (
            "smart_plug_assisted" if home and home.get("smart_plug_available", False) else "manual"
        )
        row["eligible"] = reason == "Eligible for voluntary request"
        row["eligibility_reason"] = reason
        report.append(row)
        if row["eligible"]:
            eligible.append(row)
    return eligible, report


def eligible_households(households: list[dict[str, Any]],
                        eligible_appliances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return consenting, registered homes with at least one approved flexible appliance."""
    available_ids = {str(item["household_id"]) for item in eligible_appliances}
    return [
        home for home in households
        if str(home.get("household_id", "")) in available_ids
        and home.get("registered", False)
        and home.get("consent_active", False)
    ]


def create_requests_for_shortage(*, event_id: str, shortage_kwh: float,
                                 households: list[dict[str, Any]],
                                 appliances: list[dict[str, Any]],
                                 participation_history: list[dict[str, Any]],
                                 duration_hours: float,
                                 response_window_minutes: int = 30,
                                 monthly_limit: int = 2,
                                 now: datetime | None = None,
                                 db_path=None) -> list[dict[str, Any]]:
    """Queue fairly ranked in-app requests until estimated flexibility covers the target or homes run out."""
    shortage = float(shortage_kwh)
    duration = float(duration_hours)
    if not math.isfinite(shortage) or shortage < 0:
        raise ValueError("Shortage must be finite and non-negative.")
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Request duration must be finite and positive.")
    if isinstance(response_window_minutes, bool) or not isinstance(response_window_minutes, int) or response_window_minutes <= 0:
        raise ValueError("Response window must be a positive integer number of minutes.")
    if shortage <= 1e-9:
        return []
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    db.expire_overdue_demand_response_requests(now=current, db_path=db_path)
    eligible, _ = get_eligible_appliances(households, appliances)
    by_household: dict[str, list[dict[str, Any]]] = {}
    for appliance in eligible:
        by_household.setdefault(str(appliance["household_id"]), []).append(appliance)
    candidates = eligible_households(households, eligible)
    existing = db.fetch_demand_response_requests(event_id=event_id, db_path=db_path)
    already_notified = {str(item["household_id"]) for item in existing}
    # A completed resident report is an estimate only. It cannot satisfy the
    # target or clear the event's gap without a source-backed meter reading.
    # Pending/accepted requests reserve their requested target to avoid sending
    # an excessive first batch while responses are outstanding.
    reserved_kwh = sum(
        float(item.get("verified_reduction_kwh", 0))
        if item["response_status"] == "COMPLETED"
        else float(item.get("requested_reduction_kwh", 0))
        for item in existing if item["response_status"] in {"PENDING", "ACCEPTED", "COMPLETED"}
    )
    remaining = max(0.0, shortage - reserved_kwh)
    if remaining <= 1e-9:
        return []

    ranked = fairness_engine.rank_households_for_notifications(
        candidates, participation_history, monthly_limit=monthly_limit,
        now=current, excluded_household_ids=already_notified,
    )
    deadline = current + timedelta(minutes=response_window_minutes)
    created = []
    for home in ranked:
        if remaining <= 1e-9:
            break
        household_id = str(home["household_id"])
        loads = by_household[household_id]
        loads.sort(key=lambda row: (str(row.get("appliance_name", "")).casefold(),
                                    str(row.get("appliance_id", ""))))
        potential = sum(float(row["rated_power_kw"]) * duration for row in loads)
        if potential <= 0:
            continue
        requested = min(remaining, potential)
        mode = home.get("participation_mode") or (
            "smart_plug_assisted" if home.get("smart_plug_available", False) else "manual"
        )
        request = {
            "request_id": uuid.uuid4().hex,
            "event_id": event_id,
            "household_id": household_id,
            "participation_mode": mode,
            "requested_duration_hours": duration,
            "requested_at": current.isoformat(),
            "response_deadline": deadline.isoformat(),
            "requested_reduction_kwh": requested,
            "suggested_appliance_ids": [str(row["appliance_id"]) for row in loads],
        }
        if db.create_demand_response_request(request, db_path=db_path):
            created.append(request | {"response_status": "PENDING"})
            remaining = max(0.0, remaining - requested)
    return created


def accept_request(request_id: str, *, now: datetime | None = None, db_path=None) -> bool:
    return db.update_demand_response_request(
        request_id, "ACCEPTED", timestamp=(now or datetime.now(timezone.utc)).isoformat(), db_path=db_path,
    )


def decline_request(request_id: str, *, now: datetime | None = None, db_path=None) -> bool:
    return db.update_demand_response_request(
        request_id, "DECLINED", timestamp=(now or datetime.now(timezone.utc)).isoformat(), db_path=db_path,
    )


def expire_request(request_id: str, *, now: datetime | None = None, db_path=None) -> bool:
    return db.update_demand_response_request(
        request_id, "EXPIRED", timestamp=(now or datetime.now(timezone.utc)).isoformat(), db_path=db_path,
    )


def withdraw_request(request_id: str, *, now: datetime | None = None, db_path=None) -> bool:
    return db.update_demand_response_request(
        request_id, "WITHDRAWN", timestamp=(now or datetime.now(timezone.utc)).isoformat(), db_path=db_path,
    )


def complete_request(request_id: str, appliance_ids: list[str], *, now: datetime | None = None,
                     reported_duration_hours: float | None = None,
                     db_path=None) -> dict[str, float]:
    """Record a resident-reported action as an estimate; verified kWh remains zero without meter evidence."""
    requests = db.fetch_demand_response_requests(db_path=db_path)
    request = next((row for row in requests if row["request_id"] == request_id), None)
    if not request:
        raise db.DatabaseValidationError("Demand-response request was not found")
    if request["response_status"] != "ACCEPTED":
        raise db.DatabaseValidationError("Only an accepted request can be marked completed")
    if not appliance_ids or len(set(appliance_ids)) != len(appliance_ids):
        raise db.DatabaseValidationError("Choose one or more approved appliances for the estimate")
    homes = db.fetch_households(db_path=db_path)
    devices = db.fetch_appliances(db_path=db_path)
    eligible, _ = get_eligible_appliances(homes, devices)
    permitted_ids = {
        str(item["appliance_id"]) for item in eligible
        if str(item["household_id"]) == str(request["household_id"])
    }
    if not set(appliance_ids).issubset(permitted_ids):
        raise db.DatabaseValidationError("Only this household's currently approved flexible appliances can be selected")
    chosen = [item for item in eligible if str(item["appliance_id"]) in set(appliance_ids)]
    duration = (float(request["requested_duration_hours"]) if reported_duration_hours is None
                else float(reported_duration_hours))
    if not math.isfinite(duration) or duration <= 0 or duration > float(request["requested_duration_hours"]):
        raise db.DatabaseValidationError("Reported duration must be positive and no longer than requested")
    estimated = sum(float(item["rated_power_kw"]) for item in chosen) * duration
    stamp = now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    db.update_demand_response_request(
        request_id, "COMPLETED", timestamp=stamp.astimezone(timezone.utc).isoformat(),
        reported_duration_hours=duration,
        estimated_reduction_kwh=estimated, verified_reduction_kwh=0,
        verification_source="", db_path=db_path,
    )
    return {"estimated_reduction_kwh": estimated, "verified_reduction_kwh": 0.0}


def expire_overdue_requests(*, now: datetime | None = None, db_path=None) -> int:
    return db.expire_overdue_demand_response_requests(now=now, db_path=db_path)


def request_history(*, event_id: str | None = None, household_id: str | None = None,
                    db_path=None) -> list[dict[str, Any]]:
    return db.fetch_demand_response_requests(event_id=event_id, household_id=household_id, db_path=db_path)


def request_counts(requests: list[dict[str, Any]]) -> dict[str, int]:
    counts = {status: 0 for status in REQUEST_STATUSES}
    for request in requests:
        status = str(request.get("response_status", "")).upper()
        if status in counts:
            counts[status] += 1
    return counts


def reductions_for_event(event_id: str, *, db_path=None) -> dict[str, float]:
    requests = db.fetch_demand_response_requests(event_id=event_id, db_path=db_path)
    completed = [row for row in requests if row["response_status"] == "COMPLETED"]
    return {
        "requested_reduction_kwh": sum(float(row["requested_reduction_kwh"]) for row in requests),
        "estimated_reduction_kwh": sum(float(row["estimated_reduction_kwh"]) for row in completed),
        "verified_reduction_kwh": sum(float(row["verified_reduction_kwh"]) for row in completed),
    }
