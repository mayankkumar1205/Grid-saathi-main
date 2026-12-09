"""Household and appliance registry helpers plus a legacy offline simulator.

Business logic uses plain dictionaries; the dashboard repository persists the same
records in SQLite. The notification-first dashboard does not call the command
simulator below and never connects to or controls physical devices.
"""
from __future__ import annotations

import math
import random
import uuid
from datetime import datetime, timezone
from typing import Any

DEVICE_STATES = {
    "available", "selected", "command simulated", "paused", "failed",
    "resumed", "manually overridden",
}


def _positive_power(value: Any) -> float:
    try:
        power = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Rated power must be a valid number greater than zero.") from exc
    if not math.isfinite(power) or power <= 0:
        raise ValueError("Rated power must be a valid number greater than zero.")
    return power


def make_demo_data() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return a reproducible 100-home demo: 60 own smart plugs, 40 manual-only."""
    households = []
    appliances = []
    flexible_specs = [
        ("Geyser", "water heating", 2.0),
        ("Washing machine", "laundry", 0.5),
        ("Water pump", "water pump", 1.0),
        ("Air conditioner", "cooling", 1.2),
        ("Geyser", "water heating", 1.5),
    ]
    for index in range(1, 101):
        household_id = f"H{index:04d}"
        has_smart_plug = index <= 60
        household = {
            "household_id": household_id,
            "household_name": f"Demo Household {index:03d}",
            "registered": True,
            "consent_active": index % 7 != 0,
            "smart_plug_available": has_smart_plug,
            "created_at": f"2026-01-{(index - 1) % 28 + 1:02d}",
        }
        households.append(household)
        name, category, power = flexible_specs[(index - 1) % len(flexible_specs)]
        is_pump = category == "water pump"
        permitted = index % 9 != 0
        safe_now = not is_pump or index % 3 != 0
        appliances.append({
            "appliance_id": f"A{index:04d}",
            "household_id": household_id,
            "appliance_name": name,
            "category": category,
            "rated_power_kw": power,
            "permission_active": permitted,
            "critical_status": False,
            "smart_plug_available": has_smart_plug,
            "available_for_interrupt": index % 11 != 0,
            "safety_approved": not is_pump or index % 2 == 0,
            "operating_conditions_met": safe_now,
            "manual_override": False,
            "device_status": "available",
        })
        appliances.append({
            "appliance_id": f"A{index + 1000:04d}",
            "household_id": household_id,
            "appliance_name": "Refrigerator",
            "category": "refrigeration",
            "rated_power_kw": 0.2,
            "permission_active": False,
            "critical_status": True,
            "smart_plug_available": has_smart_plug,
            "available_for_interrupt": False,
            "safety_approved": False,
            "operating_conditions_met": False,
            "manual_override": False,
            "device_status": "available",
        })
    return households, appliances


def register_household(households: list[dict[str, Any]], household_id: str,
                       household_name: str, *, registered: bool = True,
                       consent_active: bool = False, smart_plug_available: bool = False) -> dict[str, Any]:
    household_id, household_name = household_id.strip(), household_name.strip()
    if not household_id or not household_name:
        raise ValueError("Household ID and display name are required.")
    if any(h["household_id"].casefold() == household_id.casefold() for h in households):
        raise ValueError(f"Household {household_id} already exists.")
    record = {
        "household_id": household_id, "household_name": household_name,
        "registered": bool(registered), "consent_active": bool(consent_active),
        "smart_plug_available": bool(smart_plug_available),
        "created_at": datetime.now(timezone.utc).date().isoformat(),
    }
    households.append(record)
    return record


def update_household(households: list[dict[str, Any]], household_id: str, **changes: Any) -> dict[str, Any]:
    allowed = {"household_name", "registered", "consent_active", "smart_plug_available"}
    if set(changes) - allowed:
        raise ValueError("Unsupported household field.")
    record = next((h for h in households if h["household_id"] == household_id), None)
    if record is None:
        raise ValueError(f"Household {household_id} was not found.")
    for key, value in changes.items():
        record[key] = value.strip() if key == "household_name" and isinstance(value, str) else value
    return record


def add_appliance(appliances: list[dict[str, Any]], households: list[dict[str, Any]], *,
                  appliance_id: str, household_id: str, appliance_name: str,
                  category: str, rated_power_kw: float, permission_active: bool = False,
                  critical_status: bool = False, smart_plug_available: bool = False,
                  safety_approved: bool = False, operating_conditions_met: bool = False) -> dict[str, Any]:
    if not any(h["household_id"] == household_id for h in households):
        raise ValueError(f"Household {household_id} was not found.")
    appliance_id, appliance_name = appliance_id.strip(), appliance_name.strip()
    if not appliance_id or not appliance_name:
        raise ValueError("Appliance ID and name are required.")
    if any(a["appliance_id"].casefold() == appliance_id.casefold() for a in appliances):
        raise ValueError(f"Appliance {appliance_id} already exists.")
    record = {
        "appliance_id": appliance_id, "household_id": household_id,
        "appliance_name": appliance_name, "category": category.strip() or "other",
        "rated_power_kw": _positive_power(rated_power_kw),
        "permission_active": bool(permission_active), "critical_status": bool(critical_status),
        "smart_plug_available": bool(smart_plug_available),
        "available_for_interrupt": True, "safety_approved": bool(safety_approved),
        "operating_conditions_met": bool(operating_conditions_met),
        "manual_override": False, "device_status": "available",
    }
    appliances.append(record)
    return record


def update_appliance(appliances: list[dict[str, Any]], appliance_id: str, **changes: Any) -> dict[str, Any]:
    allowed = {
        "appliance_name", "category", "rated_power_kw", "permission_active",
        "critical_status", "smart_plug_available", "available_for_interrupt",
        "safety_approved", "operating_conditions_met",
    }
    if set(changes) - allowed:
        raise ValueError("Unsupported appliance field.")
    record = next((a for a in appliances if a["appliance_id"] == appliance_id), None)
    if record is None:
        raise ValueError(f"Appliance {appliance_id} was not found.")
    if "rated_power_kw" in changes:
        changes["rated_power_kw"] = _positive_power(changes["rated_power_kw"])
    for key, value in changes.items():
        record[key] = value.strip() if key in {"appliance_name", "category"} and isinstance(value, str) else value
    return record


def get_eligible_appliances(households: list[dict[str, Any]],
                            appliances: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return eligible appliance copies and an all-record eligibility/reason report."""
    household_by_id = {h["household_id"]: h for h in households}
    eligible: list[dict[str, Any]] = []
    report: list[dict[str, Any]] = []
    for appliance in appliances:
        home = household_by_id.get(appliance["household_id"])
        reason = "Eligible: all consent, safety, permission, and device checks passed"
        if home is None or not home.get("registered", False):
            reason = "Household is not registered"
        elif not home.get("consent_active", False):
            reason = "Household consent is inactive"
        elif not home.get("smart_plug_available", False):
            reason = "Household smart plug is unavailable"
        elif appliance.get("critical_status", False) or appliance.get("category", "").casefold() == "medical":
            reason = "Critical or medical appliance is protected"
        elif not appliance.get("permission_active", False):
            reason = "Appliance permission is inactive"
        elif not appliance.get("smart_plug_available", False):
            reason = "Compatible appliance smart plug is unavailable"
        elif appliance.get("manual_override", False) or appliance.get("device_status") == "manually overridden":
            reason = "Manual override is active"
        elif not appliance.get("available_for_interrupt", False) or appliance.get("device_status") == "paused":
            reason = "Appliance is currently unavailable"
        elif appliance.get("category", "").casefold() in {"water pump", "pump"} and (
            not appliance.get("safety_approved", False)
            or not appliance.get("operating_conditions_met", False)
        ):
            reason = "Water pump lacks safety approval or safe operating conditions"
        row = dict(appliance)
        row["household_name"] = home.get("household_name", "") if home else "Unknown household"
        row["eligible"] = reason.startswith("Eligible:")
        row["eligibility_reason"] = reason
        report.append(row)
        if row["eligible"]:
            eligible.append(row)
    return eligible, report


def schedule_smart_plugs(shortage_kw: float, eligible_appliances: list[dict[str, Any]],
                         duration_hours: float, *, success_rate: float = 1.0,
                         seed: int = 0) -> dict[str, Any]:
    """Legacy test-only command simulation; no physical devices are contacted.

    Current demand response uses ``modules.notification_manager`` instead.
    """
    shortage = float(shortage_kw)
    duration = float(duration_hours)
    rate = float(success_rate)
    if not math.isfinite(shortage) or shortage < 0:
        raise ValueError("shortage_kw must be a finite non-negative value")
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration_hours must be a finite positive value")
    if not math.isfinite(rate) or not 0 <= rate <= 1:
        raise ValueError("success_rate must be between 0 and 1")
    if shortage <= 1e-9:
        return {
            "activated": False, "initial_shortage_kw": 0.0, "selected_count": 0,
            "selected_load_kw": 0.0, "estimated_reduction_kw": 0.0,
            "estimated_reduction_kwh": 0.0, "confirmed_reduction_kw": 0.0,
            "confirmed_reduction_kwh": 0.0, "final_shortage_kw": 0.0,
            "fully_addressed": True, "more_flexible_load_required": False, "commands": [],
        }

    # Whole-appliance selection with a bounded subset-sum. Power is represented at
    # 0.01 kW resolution; a final exact check prevents rounding from exceeding need.
    target = int(math.floor(shortage * 100 + 1e-8))
    candidates = []
    for appliance in eligible_appliances:
        power = _positive_power(appliance.get("rated_power_kw"))
        units = int(math.ceil(power * 100 - 1e-9))
        if units > 0 and units <= target:
            candidates.append((appliance, power, units))
    # DP maps covered hundredths of kW to a list of candidate indices. Prefer the
    # greatest coverage without exceeding shortage, then fewer devices.
    states: dict[int, tuple[int, ...]] = {0: ()}
    if len(candidates) <= 120:
        for index, (_, _, units) in enumerate(candidates):
            for covered, path in list(states.items()):
                new_covered = covered + units
                if new_covered <= target:
                    proposed = path + (index,)
                    old = states.get(new_covered)
                    if old is None or len(proposed) < len(old):
                        states[new_covered] = proposed
        best_total = max(states)
        chosen_indices = states[best_total]
    else:
        chosen_indices = ()
        best_total = 0
        for index, (_, _, units) in sorted(enumerate(candidates), key=lambda pair: -pair[1][2]):
            if best_total + units <= target:
                chosen_indices += (index,)
                best_total += units

    rng = random.Random(seed)
    commands = []
    estimated_kw = confirmed_kw = 0.0
    for index in chosen_indices:
        appliance, power, _ = candidates[index]
        passed = rng.random() < rate
        status = "paused" if passed else "failed"
        estimated_kw += power
        if passed:
            confirmed_kw += power
        commands.append({
            "command_id": f"CMD-{uuid.uuid4().hex[:10]}",
            "appliance_id": appliance["appliance_id"],
            "household_id": appliance["household_id"],
            "appliance_name": appliance["appliance_name"],
            "rated_power_kw": power,
            "pause_duration_hours": duration,
            "estimated_energy_reduction_kwh": power * duration,
            "confirmed_energy_reduction_kwh": power * duration if passed else 0.0,
            "command": "simulated pause",
            "command_status": "command simulated",
            "device_status": status,
            "simulated_success": passed,
        })
    final_shortage = max(0.0, shortage - confirmed_kw)
    return {
        "activated": True,
        "initial_shortage_kw": shortage,
        "selected_count": len(commands),
        "selected_load_kw": sum(c["rated_power_kw"] for c in commands),
        "estimated_reduction_kw": estimated_kw,
        "estimated_reduction_kwh": estimated_kw * duration,
        "confirmed_reduction_kw": confirmed_kw,
        "confirmed_reduction_kwh": confirmed_kw * duration,
        "final_shortage_kw": final_shortage,
        "fully_addressed": final_shortage <= 1e-9,
        "more_flexible_load_required": final_shortage > 1e-9,
        "commands": commands,
    }


def apply_manual_override(appliance: dict[str, Any]) -> None:
    appliance["manual_override"] = True
    appliance["device_status"] = "manually overridden"


def clear_manual_override(appliance: dict[str, Any]) -> None:
    appliance["manual_override"] = False
    appliance["device_status"] = "available"


def apply_command_result(appliances: list[dict[str, Any]], command: dict[str, Any]) -> None:
    appliance = next((a for a in appliances if a["appliance_id"] == command["appliance_id"]), None)
    if appliance is None:
        return
    appliance["device_status"] = command["device_status"]
    appliance["available_for_interrupt"] = command["device_status"] != "paused"


def simulate_resume_command(appliances: list[dict[str, Any]], appliance_id: str | None = None) -> list[dict[str, Any]]:
    resumed = []
    for appliance in appliances:
        if appliance_id is not None and appliance["appliance_id"] != appliance_id:
            continue
        if appliance.get("device_status") != "paused":
            continue
        appliance["device_status"] = "resumed"
        appliance["available_for_interrupt"] = True
        resumed.append({
            "appliance_id": appliance["appliance_id"],
            "household_id": appliance["household_id"],
            "appliance_name": appliance["appliance_name"],
            "command": "simulated resume", "command_status": "command simulated",
            "device_status": "resumed", "simulated_success": True,
        })
    return resumed


def reset_device_states(appliances: list[dict[str, Any]]) -> None:
    for appliance in appliances:
        if not appliance.get("manual_override", False):
            appliance["device_status"] = "available"
            appliance["available_for_interrupt"] = True
