"""Timestamp-based household participation rotation for demand response."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import smart_plug_manager as plugs


def _as_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _limit(monthly_limit: int) -> int:
    if isinstance(monthly_limit, bool) or not isinstance(monthly_limit, int) or monthly_limit < 0:
        raise ValueError("monthly_limit must be a non-negative integer")
    return monthly_limit


def _history_by_household(participation_history: list[dict[str, Any]], now: datetime):
    grouped: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
    for event in participation_history:
        household_id = str(event.get("household_id", ""))
        timestamp = _as_datetime(event.get("timestamp"))
        if household_id and timestamp is not None:
            grouped.setdefault(household_id, []).append((timestamp, event))
    current_month = (now.year, now.month)
    result = {}
    for household_id, records in grouped.items():
        records.sort(key=lambda row: row[0])
        month_records = [row for row in records if (row[0].year, row[0].month) == current_month]
        result[household_id] = {
            "total_interruptions": len(records),
            "monthly_interruptions": len(month_records),
            "last_interruption_at": records[-1][0].isoformat() if records else None,
        }
    return result


def household_fairness_report(households: list[dict[str, Any]],
                              participation_history: list[dict[str, Any]],
                              monthly_limit: int = 2,
                              now: datetime | None = None) -> list[dict[str, Any]]:
    """Report counts and the reason a household can or cannot be selected again."""
    cap = _limit(monthly_limit)
    current = _as_datetime(now) if now is not None else datetime.now(timezone.utc)
    assert current is not None
    stats = _history_by_household(participation_history, current)
    report = []
    for household in households:
        household_id = str(household.get("household_id", ""))
        counts = stats.get(household_id, {
            "total_interruptions": 0, "monthly_interruptions": 0,
            "last_interruption_at": None,
        })
        reason = "Eligible for rotation"
        if not household.get("registered", False):
            reason = "Household is not registered"
        elif not household.get("consent_active", False):
            reason = "Household consent is inactive"
        elif not household.get("smart_plug_available", False):
            reason = "Household smart plug is unavailable"
        elif counts["monthly_interruptions"] >= cap:
            reason = f"Monthly interruption limit reached ({cap})"
        report.append({
            "household_id": household_id,
            "household_name": household.get("household_name", ""),
            **counts,
            "monthly_limit": cap,
            "eligible_for_rotation": reason == "Eligible for rotation",
            "eligibility_reason": reason,
        })
    return report


def rank_households_for_fairness(households: list[dict[str, Any]],
                                 participation_history: list[dict[str, Any]],
                                 monthly_limit: int = 2,
                                 now: datetime | None = None) -> list[dict[str, Any]]:
    """Order available households by fewest prior events, oldest event, then ID.

    Never-participated households sort first when total counts tie. The current
    calendar month's cap is enforced before ranking.
    """
    current = _as_datetime(now) if now is not None else datetime.now(timezone.utc)
    assert current is not None
    report = household_fairness_report(households, participation_history, monthly_limit, current)
    allowed = [row for row in report if row["eligible_for_rotation"]]
    return sorted(
        allowed,
        key=lambda row: (
            row["total_interruptions"],
            0 if row["last_interruption_at"] is None else 1,
            _as_datetime(row["last_interruption_at"]) or datetime.min.replace(tzinfo=timezone.utc),
            row["household_id"].casefold(),
        ),
    )


def select_fair_appliances(shortage_kw: float,
                           eligible_appliances: list[dict[str, Any]],
                           households: list[dict[str, Any]],
                           participation_history: list[dict[str, Any]],
                           duration_hours: float,
                           monthly_limit: int = 2,
                           success_rate: float = 1.0,
                           seed: int = 0,
                           now: datetime | None = None) -> dict[str, Any]:
    """Legacy simulated-command path retained for older tests, not used by dashboard.

    The current app uses ``rank_households_for_notifications`` and never issues
    household device commands.
    """
    eligible_home_ids = {str(item.get("household_id", "")) for item in eligible_appliances}
    candidate_homes = [home for home in households if home.get("household_id") in eligible_home_ids]
    ranked = rank_households_for_fairness(
        candidate_homes, participation_history, monthly_limit=monthly_limit, now=now,
    )
    rank_by_id = {row["household_id"]: index for index, row in enumerate(ranked)}
    ranked_ids = set(rank_by_id)
    fair_appliances = [item for item in eligible_appliances if item.get("household_id") in ranked_ids]
    fair_appliances.sort(key=lambda item: (
        rank_by_id[str(item["household_id"])],
        str(item.get("appliance_id", "")).casefold(),
    ))
    result = plugs.schedule_smart_plugs(
        shortage_kw, fair_appliances, duration_hours,
        success_rate=success_rate, seed=seed,
    )
    selected_households = []
    selected_set = set()
    for command in result["commands"]:
        household_id = command["household_id"]
        if household_id not in selected_set:
            selected_set.add(household_id)
            selected_households.append(household_id)

    # One interruption record per participating household per event, regardless of
    # how many of that household's appliances were paused in this scheduler run.
    participation_events = []
    successful: dict[str, list[dict[str, Any]]] = {}
    for command in result["commands"]:
        if command["simulated_success"]:
            successful.setdefault(command["household_id"], []).append(command)
    for household_id in selected_households:
        commands = successful.get(household_id, [])
        if commands:
            participation_events.append({
                "household_id": household_id,
                "appliance_ids": [command["appliance_id"] for command in commands],
                "confirmed_power_kw": sum(command["rated_power_kw"] for command in commands),
                "confirmed_energy_kwh": sum(command["confirmed_energy_reduction_kwh"] for command in commands),
            })
    result["ranked_household_ids"] = [row["household_id"] for row in ranked]
    result["selected_household_ids"] = selected_households
    result["participation_events"] = participation_events
    result["household_interruption_count"] = len(participation_events)
    result["monthly_limit"] = _limit(monthly_limit)
    return result


def _completed_participation_stats(participation_history: list[dict[str, Any]], now: datetime):
    """Only completed participation affects fairness counts; declines remain voluntary."""
    current_month = (now.year, now.month)
    result: dict[str, dict[str, Any]] = {}
    for event in participation_history:
        if event.get("source", "notification") != "notification":
            continue
        if str(event.get("participation_status", "")).upper() != "COMPLETED":
            continue
        household_id = str(event.get("household_id", ""))
        timestamp = _as_datetime(event.get("timestamp"))
        if not household_id or timestamp is None:
            continue
        stats = result.setdefault(household_id, {
            "total_interruptions": 0, "monthly_interruptions": 0, "last_interruption_at": None,
        })
        stats["total_interruptions"] += 1
        if (timestamp.year, timestamp.month) == current_month:
            stats["monthly_interruptions"] += 1
        previous = _as_datetime(stats["last_interruption_at"])
        if previous is None or timestamp > previous:
            stats["last_interruption_at"] = timestamp.isoformat()
    return result


def notification_fairness_report(households: list[dict[str, Any]],
                                 participation_history: list[dict[str, Any]],
                                 monthly_limit: int = 2,
                                 now: datetime | None = None) -> list[dict[str, Any]]:
    """Report both participation modes using completed history, not decline/response counts."""
    cap = _limit(monthly_limit)
    current = _as_datetime(now) if now is not None else datetime.now(timezone.utc)
    assert current is not None
    stats_by_home = _completed_participation_stats(participation_history, current)
    requests_by_home: dict[str, int] = {}
    for record in participation_history:
        if record.get("source", "notification") != "notification":
            continue
        household_id = str(record.get("household_id", ""))
        if household_id:
            requests_by_home[household_id] = requests_by_home.get(household_id, 0) + 1
    report = []
    for home in households:
        household_id = str(home.get("household_id", ""))
        stats = stats_by_home.get(household_id, {
            "total_interruptions": 0, "monthly_interruptions": 0, "last_interruption_at": None,
        })
        reason = "Eligible for a voluntary request"
        if not home.get("registered", False):
            reason = "Household is not registered"
        elif not home.get("consent_active", False):
            reason = "Household consent is inactive"
        elif stats["monthly_interruptions"] >= cap:
            reason = f"Monthly participation limit reached ({cap})"
        report.append({
            "household_id": household_id,
            "household_name": home.get("household_name", ""),
            "participation_mode": "smart_plug_assisted" if home.get("smart_plug_available", False) else "manual",
            "requests_received": requests_by_home.get(household_id, 0),
            **stats,
            "monthly_limit": cap,
            "eligible_for_request": reason == "Eligible for a voluntary request",
            "eligibility_reason": reason,
        })
    return report


def rank_households_for_notifications(households: list[dict[str, Any]],
                                      participation_history: list[dict[str, Any]],
                                      monthly_limit: int = 2,
                                      now: datetime | None = None,
                                      excluded_household_ids: set[str] | None = None) -> list[dict[str, Any]]:
    """Fairly rank consented households across both device categories.

    Declined, expired, and no-response requests do not increase interruption counts.
    excluded_household_ids prevents duplicate outreach during the same event.
    """
    current = _as_datetime(now) if now is not None else datetime.now(timezone.utc)
    assert current is not None
    report = notification_fairness_report(households, participation_history, monthly_limit, current)
    excluded = {str(value) for value in (excluded_household_ids or set())}
    ranked = [
        row for row in report
        if row["eligible_for_request"] and row["household_id"] not in excluded
    ]
    return sorted(ranked, key=lambda row: (
        row["total_interruptions"],
        row["requests_received"],
        0 if row["last_interruption_at"] is None else 1,
        _as_datetime(row["last_interruption_at"]) or datetime.min.replace(tzinfo=timezone.utc),
        row["household_id"].casefold(),
    ))
