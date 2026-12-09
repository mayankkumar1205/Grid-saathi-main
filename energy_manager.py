"""Interval-based Grid-Saathi energy allocation: battery, solar, grid, then load response.

This module has no Streamlit dependency so the energy policy can be reused and tested
independently. All power values are kW, energy values are kWh, and duration is hours.
"""
from __future__ import annotations

import math
from typing import Any


def _number(value: Any, name: str, *, minimum: float = 0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(result) or result < minimum:
        raise ValueError(f"{name} must be finite and at least {minimum}")
    return result


def run_energy_management(
    demand_kw: float,
    battery_stations: list[dict[str, Any]],
    solar_generation_kw: float,
    grid_supply_kw: float,
    duration_hours: float,
    households: list[dict[str, Any]] | None = None,
    monthly_limit: int = 2,
) -> dict[str, Any]:
    """Allocate supply in policy order and reduce only eligible, permitted flexible loads.

    Household dictionaries may include ``registered``, ``consent_active``,
    ``monthly_interruptions``, ``last_interruption_at`` and an ``appliances`` list.
    Appliance records use ``power_kw``, ``permission_active``, ``critical``,
    ``smart_plug_available`` and ``available`` flags. Missing safety flags default
    to false, so incomplete records are never assumed eligible.
    """
    demand = _number(demand_kw, "demand_kw")
    solar = _number(solar_generation_kw, "solar_generation_kw")
    grid = _number(grid_supply_kw, "grid_supply_kw")
    duration = _number(duration_hours, "duration_hours", minimum=0.000001)
    if isinstance(monthly_limit, bool) or not isinstance(monthly_limit, int) or monthly_limit < 0:
        raise ValueError("monthly_limit must be a non-negative integer")

    remaining_kw = demand
    updated_stations: list[dict[str, Any]] = []
    battery_kw = battery_kwh = 0.0
    for raw in battery_stations:
        station = dict(raw)
        available = bool(station.get("available", True))
        operating = str(station.get("operating_status", "operational")).lower()
        stored = _number(station.get("available_energy_kwh", 0), "available_energy_kwh")
        reserve = _number(station.get("reserve_energy_kwh", 0), "reserve_energy_kwh")
        max_output = _number(station.get("max_output_kw", 0), "max_output_kw")
        dispatchable_kwh = max(0.0, stored - reserve) if available and operating == "operational" else 0.0
        station_limit_kw = min(max_output, dispatchable_kwh / duration)
        dispatched_kw = min(remaining_kw, station_limit_kw)
        dispatched_kwh = dispatched_kw * duration
        remaining_kw = max(0.0, remaining_kw - dispatched_kw)
        battery_kw += dispatched_kw
        battery_kwh += dispatched_kwh
        station.update({
            "dispatchable_energy_kwh": dispatchable_kwh,
            "dispatched_kw": dispatched_kw,
            "dispatched_kwh": dispatched_kwh,
            "remaining_energy_kwh": stored - dispatched_kwh,
        })
        updated_stations.append(station)

    solar_used_kw = min(remaining_kw, solar)
    remaining_after_solar_kw = max(0.0, remaining_kw - solar_used_kw)
    grid_used_kw = min(remaining_after_solar_kw, grid)
    shortage_before_response_kw = max(0.0, remaining_after_solar_kw - grid_used_kw)

    selected: list[dict[str, Any]] = []
    remaining_shortage_kw = shortage_before_response_kw
    if remaining_shortage_kw > 0:
        ordered_homes = sorted(
            households or [],
            key=lambda h: (
                int(h.get("monthly_interruptions", 0)),
                h.get("last_interruption_at") or "",
                str(h.get("household_id", "")),
            ),
        )
        for home in ordered_homes:
            if remaining_shortage_kw <= 1e-9:
                break
            if not home.get("registered", False) or not home.get("consent_active", False):
                continue
            if int(home.get("monthly_interruptions", 0)) >= monthly_limit:
                continue
            appliances = sorted(
                home.get("appliances", []),
                key=lambda a: (_number(a.get("power_kw", 0), "appliance power"), str(a.get("appliance_id", ""))),
            )
            for appliance in appliances:
                if remaining_shortage_kw <= 1e-9:
                    break
                if (not appliance.get("permission_active", False)
                        or appliance.get("critical", True)
                        or not appliance.get("smart_plug_available", False)
                        or not appliance.get("available", False)):
                    continue
                power = _number(appliance.get("power_kw", 0), "appliance power")
                # Never curtail more load than the remaining shortage requires.
                if power <= 0 or power > remaining_shortage_kw + 1e-9:
                    continue
                reduction_kwh = power * duration
                selected.append({
                    "household_id": str(home.get("household_id", "")),
                    "appliance_id": str(appliance.get("appliance_id", "")),
                    "power_kw": power,
                    "energy_kwh": reduction_kwh,
                    "device_status": "command simulated",
                })
                remaining_shortage_kw = max(0.0, remaining_shortage_kw - power)

    demand_kwh = demand * duration
    solar_kwh = solar_used_kw * duration
    grid_kwh = grid_used_kw * duration
    response_kw = sum(item["power_kw"] for item in selected)
    response_kwh = response_kw * duration
    return {
        "original_demand_kw": demand,
        "duration_hours": duration,
        "original_demand_kwh": demand_kwh,
        "battery_kw": battery_kw,
        "battery_kwh": battery_kwh,
        "remaining_after_battery_kw": max(0.0, demand - battery_kw),
        "updated_battery_stations": updated_stations,
        "solar_available_kw": solar,
        "solar_contribution_kw": solar_used_kw,
        "solar_contribution_kwh": solar_kwh,
        "remaining_after_solar_kw": remaining_after_solar_kw,
        "grid_available_kw": grid,
        "grid_contribution_kw": grid_used_kw,
        "grid_contribution_kwh": grid_kwh,
        "shortage_before_response_kw": shortage_before_response_kw,
        "shortage_before_response_kwh": shortage_before_response_kw * duration,
        "smart_plug_required": shortage_before_response_kw > 1e-9,
        "household_reduction_kw": response_kw,
        "household_reduction_kwh": response_kwh,
        "final_shortage_kw": max(0.0, remaining_shortage_kw),
        "final_shortage_kwh": max(0.0, remaining_shortage_kw) * duration,
        "adjusted_demand_kw": max(0.0, demand - response_kw),
        "selected_appliances": selected,
    }
