"""SQLite repository for Grid-Saathi records and simulation history.

The public functions accept an optional ``db_path`` so tests can use an isolated
temporary database. The application uses ``database/gridsaathi.db`` by default.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sqlite3
import uuid
from typing import Any, Callable, Iterator

DEFAULT_DB_PATH = Path(os.environ.get(
    "GRIDSAATHI_DB_PATH", str(Path(__file__).with_name("gridsaathi.db")),
)).expanduser()

SCHEMA = """
CREATE TABLE IF NOT EXISTS households (
    household_id TEXT PRIMARY KEY,
    household_name TEXT NOT NULL,
    registration_status INTEGER NOT NULL CHECK (registration_status IN (0, 1)),
    consent_status INTEGER NOT NULL CHECK (consent_status IN (0, 1)),
    smart_plug_available INTEGER NOT NULL CHECK (smart_plug_available IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS appliances (
    appliance_id TEXT PRIMARY KEY,
    household_id TEXT NOT NULL,
    appliance_name TEXT NOT NULL,
    appliance_category TEXT NOT NULL,
    rated_power_kw REAL NOT NULL CHECK (rated_power_kw > 0),
    permission_status INTEGER NOT NULL CHECK (permission_status IN (0, 1)),
    critical_status INTEGER NOT NULL CHECK (critical_status IN (0, 1)),
    smart_plug_available INTEGER NOT NULL CHECK (smart_plug_available IN (0, 1)),
    device_status TEXT NOT NULL DEFAULT 'available',
    available_for_interrupt INTEGER NOT NULL DEFAULT 1 CHECK (available_for_interrupt IN (0, 1)),
    safety_approved INTEGER NOT NULL DEFAULT 0 CHECK (safety_approved IN (0, 1)),
    operating_conditions_met INTEGER NOT NULL DEFAULT 0 CHECK (operating_conditions_met IN (0, 1)),
    manual_override INTEGER NOT NULL DEFAULT 0 CHECK (manual_override IN (0, 1)),
    created_at TEXT NOT NULL,
    FOREIGN KEY (household_id) REFERENCES households(household_id) ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS energy_records (
    record_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    timestamp TEXT NOT NULL,
    total_demand_kwh REAL NOT NULL CHECK (total_demand_kwh >= 0),
    battery_energy_used_kwh REAL NOT NULL CHECK (battery_energy_used_kwh >= 0),
    solar_energy_used_kwh REAL NOT NULL CHECK (solar_energy_used_kwh >= 0),
    grid_energy_used_kwh REAL NOT NULL CHECK (grid_energy_used_kwh >= 0),
    smart_plug_reduction_kwh REAL NOT NULL CHECK (smart_plug_reduction_kwh >= 0),
    estimated_smart_plug_reduction_kwh REAL NOT NULL DEFAULT 0 CHECK (estimated_smart_plug_reduction_kwh >= 0),
    remaining_shortage_kwh REAL NOT NULL CHECK (remaining_shortage_kwh >= 0),
    demand_kw REAL NOT NULL DEFAULT 0 CHECK (demand_kw >= 0),
    duration_hours REAL NOT NULL DEFAULT 0 CHECK (duration_hours >= 0),
    battery_power_kw REAL NOT NULL DEFAULT 0 CHECK (battery_power_kw >= 0),
    solar_generation_kw REAL NOT NULL DEFAULT 0 CHECK (solar_generation_kw >= 0),
    grid_supply_kw REAL NOT NULL DEFAULT 0 CHECK (grid_supply_kw >= 0),
    available_supply_kwh REAL NOT NULL DEFAULT 0 CHECK (available_supply_kwh >= 0)
);

CREATE TABLE IF NOT EXISTS smart_plug_events (
    event_id TEXT PRIMARY KEY,
    simulation_event_id TEXT,
    household_id TEXT NOT NULL,
    appliance_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    command_status TEXT NOT NULL,
    device_status TEXT NOT NULL,
    estimated_reduction_kwh REAL NOT NULL DEFAULT 0 CHECK (estimated_reduction_kwh >= 0),
    confirmed_reduction_kwh REAL NOT NULL DEFAULT 0 CHECK (confirmed_reduction_kwh >= 0),
    FOREIGN KEY (simulation_event_id) REFERENCES energy_records(event_id) ON DELETE RESTRICT,
    FOREIGN KEY (household_id) REFERENCES households(household_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (appliance_id) REFERENCES appliances(appliance_id) ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS fairness_history (
    history_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    household_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    appliances_selected TEXT NOT NULL DEFAULT '[]',
    interruption_count INTEGER NOT NULL DEFAULT 1 CHECK (interruption_count >= 0),
    monthly_interruption_count INTEGER NOT NULL DEFAULT 0 CHECK (monthly_interruption_count >= 0),
    total_interruption_count INTEGER NOT NULL DEFAULT 0 CHECK (total_interruption_count >= 0),
    reason TEXT NOT NULL DEFAULT '',
    UNIQUE (event_id, household_id),
    FOREIGN KEY (household_id) REFERENCES households(household_id) ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS demand_response_requests (
    request_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    household_id TEXT NOT NULL,
    participation_mode TEXT NOT NULL CHECK (participation_mode IN ('smart_plug_assisted', 'manual')),
    requested_duration_hours REAL NOT NULL CHECK (requested_duration_hours > 0),
    reported_duration_hours REAL CHECK (reported_duration_hours IS NULL OR reported_duration_hours > 0),
    requested_at TEXT NOT NULL,
    response_deadline TEXT NOT NULL,
    response_status TEXT NOT NULL DEFAULT 'PENDING' CHECK (
        response_status IN ('PENDING', 'ACCEPTED', 'DECLINED', 'NO_RESPONSE', 'EXPIRED', 'COMPLETED', 'WITHDRAWN')
    ),
    response_timestamp TEXT,
    withdrawal_timestamp TEXT,
    completion_timestamp TEXT,
    requested_reduction_kwh REAL NOT NULL DEFAULT 0 CHECK (requested_reduction_kwh >= 0),
    suggested_appliance_ids TEXT NOT NULL DEFAULT '[]',
    estimated_reduction_kwh REAL NOT NULL DEFAULT 0 CHECK (estimated_reduction_kwh >= 0),
    verified_reduction_kwh REAL NOT NULL DEFAULT 0 CHECK (verified_reduction_kwh >= 0),
    verification_source TEXT NOT NULL DEFAULT '',
    UNIQUE (event_id, household_id),
    FOREIGN KEY (event_id) REFERENCES energy_records(event_id) ON DELETE RESTRICT,
    FOREIGN KEY (household_id) REFERENCES households(household_id) ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS participation_history (
    history_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    household_id TEXT NOT NULL,
    participation_mode TEXT NOT NULL CHECK (participation_mode IN ('smart_plug_assisted', 'manual')),
    participation_status TEXT NOT NULL CHECK (
        participation_status IN ('PENDING', 'ACCEPTED', 'DECLINED', 'NO_RESPONSE', 'EXPIRED', 'COMPLETED', 'WITHDRAWN')
    ),
    estimated_reduction_kwh REAL NOT NULL DEFAULT 0 CHECK (estimated_reduction_kwh >= 0),
    verified_reduction_kwh REAL NOT NULL DEFAULT 0 CHECK (verified_reduction_kwh >= 0),
    timestamp TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'notification',
    UNIQUE (event_id, household_id),
    FOREIGN KEY (household_id) REFERENCES households(household_id) ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS marketplace_neighborhoods (
    neighborhood_id TEXT PRIMARY KEY,
    neighborhood_name TEXT NOT NULL,
    declared_surplus_kwh REAL NOT NULL DEFAULT 0 CHECK (declared_surplus_kwh >= 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplace_energy_offers (
    offer_id TEXT PRIMARY KEY,
    neighborhood_id TEXT NOT NULL,
    neighborhood_name TEXT NOT NULL,
    available_energy_kwh REAL NOT NULL CHECK (available_energy_kwh > 0),
    minimum_price_per_kwh REAL NOT NULL CHECK (minimum_price_per_kwh >= 0),
    offer_timestamp TEXT NOT NULL,
    remaining_energy_kwh REAL NOT NULL CHECK (remaining_energy_kwh >= 0 AND remaining_energy_kwh <= available_energy_kwh),
    offer_status TEXT NOT NULL DEFAULT 'active' CHECK (offer_status IN ('active', 'completed', 'cancelled')),
    FOREIGN KEY (neighborhood_id) REFERENCES marketplace_neighborhoods(neighborhood_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS marketplace_energy_requests (
    request_id TEXT PRIMARY KEY,
    neighborhood_id TEXT NOT NULL,
    neighborhood_name TEXT NOT NULL,
    required_energy_kwh REAL NOT NULL CHECK (required_energy_kwh > 0),
    maximum_price_per_kwh REAL NOT NULL CHECK (maximum_price_per_kwh >= 0),
    request_timestamp TEXT NOT NULL,
    remaining_energy_kwh REAL NOT NULL CHECK (remaining_energy_kwh >= 0 AND remaining_energy_kwh <= required_energy_kwh),
    request_status TEXT NOT NULL DEFAULT 'active' CHECK (request_status IN ('active', 'completed', 'cancelled')),
    FOREIGN KEY (neighborhood_id) REFERENCES marketplace_neighborhoods(neighborhood_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS marketplace_transactions (
    transaction_id TEXT PRIMARY KEY,
    offer_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    seller_neighborhood_id TEXT NOT NULL,
    buyer_neighborhood_id TEXT NOT NULL,
    seller_neighborhood TEXT NOT NULL,
    buyer_neighborhood TEXT NOT NULL,
    matched_energy_kwh REAL NOT NULL CHECK (matched_energy_kwh > 0),
    agreed_price_per_kwh REAL NOT NULL CHECK (agreed_price_per_kwh >= 0),
    estimated_transaction_value REAL NOT NULL CHECK (estimated_transaction_value >= 0),
    transaction_timestamp TEXT NOT NULL,
    transaction_status TEXT NOT NULL DEFAULT 'simulated' CHECK (transaction_status = 'simulated'),
    UNIQUE (offer_id, request_id),
    FOREIGN KEY (offer_id) REFERENCES marketplace_energy_offers(offer_id) ON DELETE RESTRICT,
    FOREIGN KEY (request_id) REFERENCES marketplace_energy_requests(request_id) ON DELETE RESTRICT,
    FOREIGN KEY (seller_neighborhood_id) REFERENCES marketplace_neighborhoods(neighborhood_id) ON DELETE RESTRICT,
    FOREIGN KEY (buyer_neighborhood_id) REFERENCES marketplace_neighborhoods(neighborhood_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_appliances_household ON appliances(household_id);
CREATE INDEX IF NOT EXISTS idx_energy_timestamp ON energy_records(timestamp);
CREATE INDEX IF NOT EXISTS idx_smart_events_timestamp ON smart_plug_events(timestamp);
CREATE INDEX IF NOT EXISTS idx_smart_events_household_time ON smart_plug_events(household_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_fairness_household_time ON fairness_history(household_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_fairness_timestamp ON fairness_history(timestamp);
CREATE INDEX IF NOT EXISTS idx_dr_requests_status_deadline ON demand_response_requests(response_status, response_deadline);
CREATE INDEX IF NOT EXISTS idx_dr_requests_household_time ON demand_response_requests(household_id, requested_at);
CREATE INDEX IF NOT EXISTS idx_participation_household_time ON participation_history(household_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_participation_status_time ON participation_history(participation_status, timestamp);
CREATE INDEX IF NOT EXISTS idx_marketplace_offers_status_price ON marketplace_energy_offers(offer_status, minimum_price_per_kwh, offer_timestamp);
CREATE INDEX IF NOT EXISTS idx_marketplace_requests_status_time ON marketplace_energy_requests(request_status, request_timestamp);
CREATE INDEX IF NOT EXISTS idx_marketplace_transactions_time ON marketplace_transactions(transaction_timestamp);
"""

BOOL_HOUSEHOLD_FIELDS = {
    "registration_status": "registered",
    "consent_status": "consent_active",
    "smart_plug_available": "smart_plug_available",
}
BOOL_APPLIANCE_FIELDS = {
    "permission_status": "permission_active",
    "critical_status": "critical_status",
    "smart_plug_available": "smart_plug_available",
    "available_for_interrupt": "available_for_interrupt",
    "safety_approved": "safety_approved",
    "operating_conditions_met": "operating_conditions_met",
    "manual_override": "manual_override",
}


class DatabaseValidationError(ValueError):
    """Raised when an invalid record is about to be written."""


@contextmanager
def _connection(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bool(value: Any) -> int:
    return 1 if bool(value) else 0


def _number(value: Any, name: str, *, positive: bool = False) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise DatabaseValidationError(f"{name} must be numeric") from exc
    if not math.isfinite(number) or number < 0 or (positive and number <= 0):
        comparator = "greater than zero" if positive else "non-negative and finite"
        raise DatabaseValidationError(f"{name} must be {comparator}")
    return number


def initialize_database(db_path: str | Path | None = None) -> Path:
    """Create missing tables and apply safe, non-destructive schema migrations."""
    path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with _connection(path) as conn:
        conn.executescript(SCHEMA)
        # The new source marker distinguishes voluntary household actions from
        # older simulated pauses. Keep old records intact; never count them as
        # verified participation in the notification-first fairness engine.
        participation_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(participation_history)")
        }
        if "source" not in participation_columns:
            conn.execute(
                "ALTER TABLE participation_history ADD COLUMN source TEXT NOT NULL DEFAULT 'notification'"
            )
            conn.execute(
                "UPDATE participation_history SET source = 'legacy_simulated' "
                "WHERE history_id LIKE 'LEGACY-%'"
            )
        request_columns = {row["name"] for row in conn.execute("PRAGMA table_info(demand_response_requests)")}
        if "reported_duration_hours" not in request_columns:
            conn.execute("ALTER TABLE demand_response_requests ADD COLUMN reported_duration_hours REAL")
        if "withdrawal_timestamp" not in request_columns:
            conn.execute("ALTER TABLE demand_response_requests ADD COLUMN withdrawal_timestamp TEXT")
        conn.execute("PRAGMA user_version = 5")
    return path


def _as_household(row: sqlite3.Row) -> dict[str, Any]:
    result = dict(row)
    for db_key, app_key in BOOL_HOUSEHOLD_FIELDS.items():
        result[app_key] = bool(result.pop(db_key))
    return result


def _as_appliance(row: sqlite3.Row) -> dict[str, Any]:
    result = dict(row)
    result["category"] = result.pop("appliance_category")
    result["permission_active"] = bool(result.pop("permission_status"))
    for key in ("critical_status", "smart_plug_available", "available_for_interrupt",
                "safety_approved", "operating_conditions_met", "manual_override"):
        result[key] = bool(result[key])
    return result


def household_count(*, registered_only: bool = False, db_path: str | Path | None = None) -> int:
    query = "SELECT COUNT(*) FROM households" + (" WHERE registration_status = 1" if registered_only else "")
    with _connection(db_path) as conn:
        return int(conn.execute(query).fetchone()[0])


def appliance_count(*, db_path: str | Path | None = None) -> int:
    with _connection(db_path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM appliances").fetchone()[0])


def add_household(household: dict[str, Any], *, db_path: str | Path | None = None) -> None:
    household_id = str(household.get("household_id", "")).strip()
    name = str(household.get("household_name", "")).strip()
    if not household_id or not name:
        raise DatabaseValidationError("Household ID and name are required")
    with _connection(db_path) as conn:
        conn.execute(
            """INSERT INTO households
            (household_id, household_name, registration_status, consent_status, smart_plug_available, created_at)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (household_id, name, _bool(household.get("registered", False)),
             _bool(household.get("consent_active", False)), _bool(household.get("smart_plug_available", False)),
             str(household.get("created_at") or _now())),
        )


def add_appliance(appliance: dict[str, Any], *, db_path: str | Path | None = None) -> None:
    appliance_id = str(appliance.get("appliance_id", "")).strip()
    household_id = str(appliance.get("household_id", "")).strip()
    name = str(appliance.get("appliance_name", "")).strip()
    category = str(appliance.get("category", appliance.get("appliance_category", "other"))).strip()
    if not appliance_id or not household_id or not name or not category:
        raise DatabaseValidationError("Appliance ID, household, name, and category are required")
    power = _number(appliance.get("rated_power_kw"), "rated_power_kw", positive=True)
    with _connection(db_path) as conn:
        conn.execute(
            """INSERT INTO appliances (
                appliance_id, household_id, appliance_name, appliance_category, rated_power_kw,
                permission_status, critical_status, smart_plug_available, device_status,
                available_for_interrupt, safety_approved, operating_conditions_met, manual_override, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (appliance_id, household_id, name, category, power,
             _bool(appliance.get("permission_active", appliance.get("permission_status", False))),
             _bool(appliance.get("critical_status", False)), _bool(appliance.get("smart_plug_available", False)),
             str(appliance.get("device_status", "available")),
             _bool(appliance.get("available_for_interrupt", True)),
             _bool(appliance.get("safety_approved", False)),
             _bool(appliance.get("operating_conditions_met", False)),
             _bool(appliance.get("manual_override", False)), str(appliance.get("created_at") or _now())),
        )


def fetch_households(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    with _connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM households ORDER BY household_id").fetchall()
    return [_as_household(row) for row in rows]


def fetch_appliances(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    with _connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM appliances ORDER BY household_id, appliance_id").fetchall()
    return [_as_appliance(row) for row in rows]


def update_household(household_id: str, *, db_path: str | Path | None = None, **changes: Any) -> None:
    allowed = {"household_name", "registered", "consent_active", "smart_plug_available"}
    if not changes or set(changes) - allowed:
        raise DatabaseValidationError("Provide supported household fields to update")
    if "household_name" in changes and not str(changes["household_name"]).strip():
        raise DatabaseValidationError("Household name cannot be empty")
    columns = {
        "household_name": "household_name",
        "registered": "registration_status",
        "consent_active": "consent_status",
        "smart_plug_available": "smart_plug_available",
    }
    assignments, values = [], []
    for key, value in changes.items():
        assignments.append(f"{columns[key]} = ?")
        values.append(str(value).strip() if key == "household_name" else _bool(value))
    values.append(household_id)
    with _connection(db_path) as conn:
        cursor = conn.execute(f"UPDATE households SET {', '.join(assignments)} WHERE household_id = ?", values)
        if cursor.rowcount == 0:
            raise DatabaseValidationError(f"Household {household_id} was not found")


def update_household_consent(household_id: str, consent_active: bool,
                             *, db_path: str | Path | None = None) -> None:
    with _connection(db_path) as conn:
        cursor = conn.execute("UPDATE households SET consent_status = ? WHERE household_id = ?",
                              (_bool(consent_active), household_id))
        if cursor.rowcount == 0:
            raise DatabaseValidationError(f"Household {household_id} was not found")
        if not consent_active:
            # Consent withdrawal also closes any outstanding request so it
            # cannot be accepted or completed after the household opts out.
            stamp = _now()
            conn.execute(
                "UPDATE demand_response_requests SET response_status = 'WITHDRAWN', "
                "response_timestamp = COALESCE(response_timestamp, ?), withdrawal_timestamp = ? "
                "WHERE household_id = ? AND response_status IN ('PENDING', 'ACCEPTED')",
                (stamp, stamp, household_id),
            )
            conn.execute(
                "UPDATE participation_history SET participation_status = 'WITHDRAWN', timestamp = ? "
                "WHERE household_id = ? AND participation_status IN ('PENDING', 'ACCEPTED') "
                "AND source = 'notification'",
                (stamp, household_id),
            )


def update_appliance(appliance_id: str, *, db_path: str | Path | None = None, **changes: Any) -> None:
    allowed = {
        "appliance_name", "category", "rated_power_kw", "permission_active", "critical_status",
        "smart_plug_available", "device_status", "available_for_interrupt", "safety_approved",
        "operating_conditions_met", "manual_override",
    }
    if not changes or set(changes) - allowed:
        raise DatabaseValidationError("Provide supported appliance fields to update")
    for field in ("appliance_name", "category"):
        if field in changes and not str(changes[field]).strip():
            raise DatabaseValidationError(f"{field} cannot be empty")
    columns = {
        "appliance_name": "appliance_name", "category": "appliance_category",
        "rated_power_kw": "rated_power_kw", "permission_active": "permission_status",
        "critical_status": "critical_status", "smart_plug_available": "smart_plug_available",
        "device_status": "device_status", "available_for_interrupt": "available_for_interrupt",
        "safety_approved": "safety_approved", "operating_conditions_met": "operating_conditions_met",
        "manual_override": "manual_override",
    }
    assignments, values = [], []
    for key, value in changes.items():
        assignments.append(f"{columns[key]} = ?")
        if key == "rated_power_kw":
            values.append(_number(value, key, positive=True))
        elif key in {"permission_active", "critical_status", "smart_plug_available", "available_for_interrupt",
                     "safety_approved", "operating_conditions_met", "manual_override"}:
            values.append(_bool(value))
        else:
            values.append(str(value).strip())
    values.append(appliance_id)
    with _connection(db_path) as conn:
        cursor = conn.execute(f"UPDATE appliances SET {', '.join(assignments)} WHERE appliance_id = ?", values)
        if cursor.rowcount == 0:
            raise DatabaseValidationError(f"Appliance {appliance_id} was not found")


def update_appliance_permission(appliance_id: str, permission_active: bool,
                                *, db_path: str | Path | None = None) -> None:
    with _connection(db_path) as conn:
        cursor = conn.execute("UPDATE appliances SET permission_status = ? WHERE appliance_id = ?",
                              (_bool(permission_active), appliance_id))
        if cursor.rowcount == 0:
            raise DatabaseValidationError(f"Appliance {appliance_id} was not found")


def _normalize_energy_record(record: dict[str, Any]) -> dict[str, Any]:
    required = ("event_id", "total_demand_kwh", "battery_energy_used_kwh", "solar_energy_used_kwh",
                "grid_energy_used_kwh", "smart_plug_reduction_kwh", "remaining_shortage_kwh")
    missing = [key for key in required if key not in record]
    if missing:
        raise DatabaseValidationError(f"Energy record is missing fields: {', '.join(missing)}")
    out = dict(record)
    out["event_id"] = str(out["event_id"]).strip()
    if not out["event_id"]:
        raise DatabaseValidationError("event_id is required")
    out["record_id"] = str(out.get("record_id") or uuid.uuid4().hex)
    out["timestamp"] = str(out.get("timestamp") or _now())
    for key in (
        "total_demand_kwh", "battery_energy_used_kwh", "solar_energy_used_kwh", "grid_energy_used_kwh",
        "smart_plug_reduction_kwh", "estimated_smart_plug_reduction_kwh", "remaining_shortage_kwh",
        "demand_kw", "duration_hours", "battery_power_kw", "solar_generation_kw", "grid_supply_kw",
        "available_supply_kwh",
    ):
        out[key] = _number(out.get(key, 0), key)
    return out


def _insert_energy_record(conn: sqlite3.Connection, record: dict[str, Any]) -> None:
    normalized = _normalize_energy_record(record)
    conn.execute(
        """INSERT INTO energy_records (
            record_id, event_id, timestamp, total_demand_kwh, battery_energy_used_kwh,
            solar_energy_used_kwh, grid_energy_used_kwh, smart_plug_reduction_kwh,
            estimated_smart_plug_reduction_kwh, remaining_shortage_kwh, demand_kw,
            duration_hours, battery_power_kw, solar_generation_kw, grid_supply_kw, available_supply_kwh
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        tuple(normalized[key] for key in (
            "record_id", "event_id", "timestamp", "total_demand_kwh", "battery_energy_used_kwh",
            "solar_energy_used_kwh", "grid_energy_used_kwh", "smart_plug_reduction_kwh",
            "estimated_smart_plug_reduction_kwh", "remaining_shortage_kwh", "demand_kw",
            "duration_hours", "battery_power_kw", "solar_generation_kw", "grid_supply_kw", "available_supply_kwh",
        )),
    )


def save_energy_record(record: dict[str, Any], *, db_path: str | Path | None = None) -> bool:
    """Save one interval result. A repeated event_id is treated as an idempotent retry."""
    with _connection(db_path) as conn:
        if conn.execute("SELECT 1 FROM energy_records WHERE event_id = ?", (record.get("event_id"),)).fetchone():
            return False
        _insert_energy_record(conn, record)
    return True


def _insert_smart_plug_event(conn: sqlite3.Connection, event: dict[str, Any],
                              simulation_event_id: str | None = None) -> bool:
    event_id = str(event.get("event_id") or event.get("command_id") or "").strip()
    household_id = str(event.get("household_id", "")).strip()
    appliance_id = str(event.get("appliance_id", "")).strip()
    if not event_id or not household_id or not appliance_id:
        raise DatabaseValidationError("Smart Plug event ID, household ID, and appliance ID are required")
    simulated = event.get("simulated_success")
    status = str(event.get("command_status", ""))
    device_status = str(event.get("device_status", "")).casefold()
    failed = simulated is False or status.casefold() in {"failed", "simulated failure"} or device_status == "failed"
    if failed:
        status = "simulated failure"
    elif simulated is True:
        status = "simulated success"
    if not status:
        status = str(event.get("device_status", "recorded"))
    estimated = _number(event.get("estimated_energy_reduction_kwh", 0), "estimated_reduction_kwh")
    confirmed = 0.0 if failed or simulated is not True else _number(
        event.get("confirmed_energy_reduction_kwh", 0), "confirmed_reduction_kwh",
    )
    cursor = conn.execute(
        """INSERT OR IGNORE INTO smart_plug_events (
            event_id, simulation_event_id, household_id, appliance_id, timestamp, action,
            command_status, device_status, estimated_reduction_kwh, confirmed_reduction_kwh
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (event_id, simulation_event_id or event.get("simulation_event_id"), household_id, appliance_id,
         str(event.get("timestamp") or event.get("time") or _now()),
         str(event.get("action") or event.get("command") or "simulated action"), status,
         str(event.get("device_status", "unknown")), estimated, confirmed),
    )
    return cursor.rowcount == 1


def save_smart_plug_event(event: dict[str, Any], *, db_path: str | Path | None = None) -> bool:
    with _connection(db_path) as conn:
        return _insert_smart_plug_event(conn, event)


def _parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise DatabaseValidationError("Fairness timestamp must be ISO-8601") from exc
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _insert_fairness_history(conn: sqlite3.Connection, history: dict[str, Any],
                             simulation_event_id: str | None = None) -> bool:
    household_id = str(history.get("household_id", "")).strip()
    event_id = str(history.get("event_id") or simulation_event_id or "").strip()
    if not household_id or not event_id:
        raise DatabaseValidationError("Fairness history requires household_id and event_id")
    timestamp = str(history.get("timestamp") or _now())
    timestamp_dt = _parse_time(timestamp)
    if conn.execute("SELECT 1 FROM fairness_history WHERE event_id = ? AND household_id = ?",
                    (event_id, household_id)).fetchone():
        return False
    previous = conn.execute(
        "SELECT timestamp FROM fairness_history WHERE household_id = ?", (household_id,),
    ).fetchall()
    lifetime_count = len(previous) + 1
    month_count = sum(
        1 for row in previous
        if (_parse_time(row["timestamp"]).year, _parse_time(row["timestamp"]).month)
        == (timestamp_dt.year, timestamp_dt.month)
    ) + 1
    appliances = history.get("appliances_selected", history.get("appliance_ids", []))
    if isinstance(appliances, str):
        try:
            appliances = json.loads(appliances)
        except json.JSONDecodeError:
            appliances = [appliances]
    conn.execute(
        """INSERT INTO fairness_history (
            history_id, event_id, household_id, timestamp, appliances_selected,
            interruption_count, monthly_interruption_count, total_interruption_count, reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (str(history.get("history_id") or uuid.uuid4().hex), event_id, household_id, timestamp,
         json.dumps(appliances, ensure_ascii=False), int(history.get("interruption_count", 1)),
         month_count, lifetime_count, str(history.get("reason", ""))),
    )
    return True


def save_fairness_history(history: dict[str, Any], *, db_path: str | Path | None = None) -> bool:
    with _connection(db_path) as conn:
        return _insert_fairness_history(conn, history)


def save_completed_simulation(energy_record: dict[str, Any],
                              smart_plug_events: list[dict[str, Any]],
                              fairness_events: list[dict[str, Any]],
                              *, db_path: str | Path | None = None) -> bool:
    """Atomically save a completed energy run and all linked Phase 2/3 results.

    Returns False for a repeated simulation event ID; all writes are committed or
    rolled back together so partial history cannot be mistaken for a complete run.
    """
    event_id = str(energy_record.get("event_id", "")).strip()
    if not event_id:
        raise DatabaseValidationError("A completed simulation needs a unique event_id")
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM energy_records WHERE event_id = ?", (event_id,)).fetchone():
            return False
        _insert_energy_record(conn, energy_record)
        timestamp = str(energy_record.get("timestamp") or _now())
        for event in smart_plug_events:
            _insert_smart_plug_event(conn, event, simulation_event_id=event_id)
            state = str(event.get("device_status", "unknown"))
            conn.execute(
                "UPDATE appliances SET device_status = ?, available_for_interrupt = ? WHERE appliance_id = ?",
                (state, _bool(state != "paused"), str(event["appliance_id"])),
            )
        for history in fairness_events:
            _insert_fairness_history(conn, history | {"timestamp": history.get("timestamp") or timestamp},
                                     simulation_event_id=event_id)
    return True


def fetch_energy_records(*, limit: int | None = None, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM energy_records ORDER BY timestamp DESC, record_id DESC"
    params: tuple[Any, ...] = ()
    if limit is not None:
        query += " LIMIT ?"
        params = (max(0, int(limit)),)
    with _connection(db_path) as conn:
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def fetch_smart_plug_events(*, limit: int | None = None,
                            db_path: str | Path | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM smart_plug_events ORDER BY timestamp DESC, event_id DESC"
    params: tuple[Any, ...] = ()
    if limit is not None:
        query += " LIMIT ?"
        params = (max(0, int(limit)),)
    with _connection(db_path) as conn:
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def fetch_fairness_history(*, limit: int | None = None,
                           db_path: str | Path | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM fairness_history ORDER BY timestamp DESC, history_id DESC"
    params: tuple[Any, ...] = ()
    if limit is not None:
        query += " LIMIT ?"
        params = (max(0, int(limit)),)
    with _connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    results = []
    for row in rows:
        result = dict(row)
        try:
            result["appliances_selected"] = json.loads(result["appliances_selected"])
        except (json.JSONDecodeError, TypeError):
            result["appliances_selected"] = []
        results.append(result)
    return results


def history_summary(*, db_path: str | Path | None = None) -> dict[str, Any]:
    with _connection(db_path) as conn:
        household_total = conn.execute("SELECT COUNT(*) FROM households WHERE registration_status = 1").fetchone()[0]
        appliance_total = conn.execute("SELECT COUNT(*) FROM appliances").fetchone()[0]
        simulation_total = conn.execute("SELECT COUNT(*) FROM energy_records").fetchone()[0]
        reductions = conn.execute(
            "SELECT COALESCE(SUM(verified_reduction_kwh), 0) FROM demand_response_requests"
        ).fetchone()[0]
        interruptions = conn.execute(
            "SELECT COUNT(*) FROM participation_history "
            "WHERE participation_status = 'COMPLETED' AND source = 'notification'"
        ).fetchone()[0]
    return {
        "registered_households": int(household_total),
        "registered_appliances": int(appliance_total),
        "energy_simulations": int(simulation_total),
        "confirmed_smart_plug_reduction_kwh": float(reductions),
        "household_interruptions": int(interruptions),
    }


DEMAND_RESPONSE_STATUSES = {
    "PENDING", "ACCEPTED", "DECLINED", "NO_RESPONSE", "EXPIRED", "COMPLETED", "WITHDRAWN",
}


def create_demand_response_request(request: dict[str, Any], *, db_path: str | Path | None = None) -> bool:
    """Save one consent-checked notification request; repeated event/household pairs are rejected."""
    request_id = str(request.get("request_id") or uuid.uuid4().hex).strip()
    event_id = str(request.get("event_id", "")).strip()
    household_id = str(request.get("household_id", "")).strip()
    mode = str(request.get("participation_mode", ""))
    if not event_id or not household_id:
        raise DatabaseValidationError("A demand-response request needs an event and household")
    if mode not in {"smart_plug_assisted", "manual"}:
        raise DatabaseValidationError("participation_mode must be smart_plug_assisted or manual")
    duration = _number(request.get("requested_duration_hours"), "requested_duration_hours", positive=True)
    requested_at = str(request.get("requested_at") or _now())
    deadline = str(request.get("response_deadline", ""))
    requested_dt, deadline_dt = _parse_time(requested_at), _parse_time(deadline)
    if deadline_dt <= requested_dt:
        raise DatabaseValidationError("response_deadline must be after requested_at")
    target_kwh = _number(request.get("requested_reduction_kwh", 0), "requested_reduction_kwh")
    suggestions = request.get("suggested_appliance_ids", [])
    if not isinstance(suggestions, list) or any(not isinstance(item, str) for item in suggestions):
        raise DatabaseValidationError("suggested_appliance_ids must be a list of IDs")
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        household = conn.execute(
            "SELECT registration_status, consent_status FROM households WHERE household_id = ?",
            (household_id,),
        ).fetchone()
        if not household or not household["registration_status"] or not household["consent_status"]:
            raise DatabaseValidationError("Only registered households with active consent can be notified")
        if conn.execute(
            "SELECT 1 FROM demand_response_requests WHERE event_id = ? AND household_id = ?",
            (event_id, household_id),
        ).fetchone():
            return False
        conn.execute(
            """INSERT INTO demand_response_requests (
                request_id, event_id, household_id, participation_mode, requested_duration_hours,
                requested_at, response_deadline, response_status, requested_reduction_kwh,
                suggested_appliance_ids
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)""",
            (request_id, event_id, household_id, mode, duration, requested_at, deadline,
             target_kwh, json.dumps(suggestions)),
        )
        conn.execute(
            """INSERT INTO participation_history (
                history_id, event_id, household_id, participation_mode, participation_status,
                timestamp, source
            ) VALUES (?, ?, ?, ?, 'PENDING', ?, 'notification')""",
            (uuid.uuid4().hex, event_id, household_id, mode, requested_at),
        )
    return True


def _demand_request(row: sqlite3.Row) -> dict[str, Any]:
    record = dict(row)
    try:
        record["suggested_appliance_ids"] = json.loads(record["suggested_appliance_ids"])
    except (KeyError, TypeError, ValueError):
        record["suggested_appliance_ids"] = []
    return record


def fetch_demand_response_requests(*, event_id: str | None = None, household_id: str | None = None,
                                  statuses: list[str] | None = None,
                                  db_path: str | Path | None = None) -> list[dict[str, Any]]:
    clauses, params = [], []
    if event_id is not None:
        clauses.append("event_id = ?")
        params.append(str(event_id))
    if household_id is not None:
        clauses.append("household_id = ?")
        params.append(str(household_id))
    if statuses is not None:
        valid = [str(status).upper() for status in statuses]
        if any(status not in DEMAND_RESPONSE_STATUSES for status in valid):
            raise DatabaseValidationError("Unknown demand-response status filter")
        if not valid:
            return []
        clauses.append("response_status IN (" + ",".join("?" for _ in valid) + ")")
        params.extend(valid)
    query = "SELECT * FROM demand_response_requests"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY requested_at, request_id"
    with _connection(db_path) as conn:
        return [_demand_request(row) for row in conn.execute(query, params).fetchall()]


def fetch_participation_history(*, household_id: str | None = None, event_id: str | None = None,
                                db_path: str | Path | None = None) -> list[dict[str, Any]]:
    clauses, params = [], []
    if household_id is not None:
        clauses.append("household_id = ?")
        params.append(str(household_id))
    if event_id is not None:
        clauses.append("event_id = ?")
        params.append(str(event_id))
    query = "SELECT * FROM participation_history"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY timestamp, history_id"
    with _connection(db_path) as conn:
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def update_demand_response_request(request_id: str, new_status: str, *,
                                   timestamp: str | None = None,
                                   reported_duration_hours: float | None = None,
                                   estimated_reduction_kwh: float | None = None,
                                   verified_reduction_kwh: float | None = None,
                                   verification_source: str | None = None,
                                   db_path: str | Path | None = None) -> bool:
    """Apply a valid request-state transition and synchronize its participation-history row."""
    target = str(new_status).upper()
    if target not in DEMAND_RESPONSE_STATUSES or target == "PENDING":
        raise DatabaseValidationError("Invalid target response status")
    stamp = str(timestamp or _now())
    stamp_dt = _parse_time(stamp)
    estimated = _number(estimated_reduction_kwh or 0, "estimated_reduction_kwh")
    verified = _number(verified_reduction_kwh or 0, "verified_reduction_kwh")
    source = str(verification_source or "").strip()
    reported_duration = None
    if reported_duration_hours is not None:
        reported_duration = _number(reported_duration_hours, "reported_duration_hours", positive=True)
    if verified > 0 and not source:
        raise DatabaseValidationError("Verified reduction requires a verification source")
    transitions = {
        "PENDING": {"ACCEPTED", "DECLINED", "NO_RESPONSE", "EXPIRED"},
        "ACCEPTED": {"COMPLETED", "WITHDRAWN"},
    }
    with _connection(db_path) as conn:
        row = conn.execute("SELECT * FROM demand_response_requests WHERE request_id = ?", (request_id,)).fetchone()
        if not row:
            raise DatabaseValidationError("Demand-response request was not found")
        current = row["response_status"]
        if target == current:
            return False
        if target not in transitions.get(current, set()):
            raise DatabaseValidationError(f"Cannot change a request from {current} to {target}")
        if reported_duration is not None and reported_duration > float(row["requested_duration_hours"]):
            raise DatabaseValidationError("Reported participation duration cannot exceed the requested duration")
        if target == "COMPLETED" and reported_duration is None:
            reported_duration = float(row["requested_duration_hours"])
        if current == "PENDING" and target in {"ACCEPTED", "DECLINED"}:
            if stamp_dt >= _parse_time(row["response_deadline"]):
                raise DatabaseValidationError("The response deadline has passed")
        response_timestamp = stamp if current == "PENDING" else row["response_timestamp"]
        withdrawal_timestamp = stamp if target == "WITHDRAWN" else row["withdrawal_timestamp"]
        completion_timestamp = stamp if target == "COMPLETED" else row["completion_timestamp"]
        conn.execute(
            """UPDATE demand_response_requests SET response_status = ?, response_timestamp = ?,
                withdrawal_timestamp = ?, completion_timestamp = ?, estimated_reduction_kwh = ?, verified_reduction_kwh = ?,
                verification_source = ?, reported_duration_hours = COALESCE(?, reported_duration_hours)
                WHERE request_id = ?""",
            (target, response_timestamp, withdrawal_timestamp, completion_timestamp, estimated, verified, source,
             reported_duration, request_id),
        )
        conn.execute(
            """UPDATE participation_history SET participation_status = ?,
                estimated_reduction_kwh = ?, verified_reduction_kwh = ?, timestamp = ?
                WHERE event_id = ? AND household_id = ?""",
            (target, estimated, verified, stamp, row["event_id"], row["household_id"]),
        )
        event_id = row["event_id"]
    update_energy_response_totals(event_id, db_path=db_path)
    return True


def record_verified_reduction(request_id: str, verified_reduction_kwh: float, verification_source: str,
                              *, db_path: str | Path | None = None) -> None:
    """Attach source-backed meter evidence to a completed household report."""
    verified = _number(verified_reduction_kwh, "verified_reduction_kwh")
    source = str(verification_source or "").strip()
    if not source:
        raise DatabaseValidationError("A verification source is required")
    with _connection(db_path) as conn:
        row = conn.execute(
            "SELECT event_id, household_id, response_status FROM demand_response_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if not row:
            raise DatabaseValidationError("Demand-response request was not found")
        if row["response_status"] != "COMPLETED":
            raise DatabaseValidationError("Only completed participation can receive meter verification")
        conn.execute(
            "UPDATE demand_response_requests SET verified_reduction_kwh = ?, verification_source = ? "
            "WHERE request_id = ?",
            (verified, source, request_id),
        )
        conn.execute(
            "UPDATE participation_history SET verified_reduction_kwh = ? "
            "WHERE event_id = ? AND household_id = ? AND source = 'notification'",
            (verified, row["event_id"], row["household_id"]),
        )
        event_id = row["event_id"]
    update_energy_response_totals(event_id, db_path=db_path)


def expire_overdue_demand_response_requests(*, now: datetime | None = None,
                                            db_path: str | Path | None = None) -> int:
    """Turn requests with a passed deadline into NO_RESPONSE, preserving other statuses."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    expired_count = 0
    with _connection(db_path) as conn:
        rows = conn.execute(
            "SELECT request_id, event_id, household_id, response_deadline FROM demand_response_requests "
            "WHERE response_status = 'PENDING'"
        ).fetchall()
        for row in rows:
            if _parse_time(row["response_deadline"]) > current:
                continue
            stamp = current.isoformat()
            updated = conn.execute(
                "UPDATE demand_response_requests SET response_status = 'NO_RESPONSE', response_timestamp = ? "
                "WHERE request_id = ? AND response_status = 'PENDING'", (stamp, row["request_id"]),
            ).rowcount
            if updated:
                conn.execute(
                    "UPDATE participation_history SET participation_status = 'NO_RESPONSE', timestamp = ? "
                    "WHERE event_id = ? AND household_id = ?",
                    (stamp, row["event_id"], row["household_id"]),
                )
                expired_count += 1
    return expired_count


def update_energy_response_totals(event_id: str, *, db_path: str | Path | None = None) -> None:
    """Store estimates separately; only source-backed verified kWh reduces the recorded gap."""
    with _connection(db_path) as conn:
        energy = conn.execute("SELECT * FROM energy_records WHERE event_id = ?", (event_id,)).fetchone()
        if not energy:
            raise DatabaseValidationError("Energy event was not found")
        reductions = conn.execute(
            """SELECT COALESCE(SUM(estimated_reduction_kwh), 0),
                      COALESCE(SUM(verified_reduction_kwh), 0)
               FROM demand_response_requests WHERE event_id = ? AND response_status = 'COMPLETED'""",
            (event_id,),
        ).fetchone()
        estimated, verified = float(reductions[0]), float(reductions[1])
        initial_gap = max(0.0, float(energy["total_demand_kwh"]) - float(energy["battery_energy_used_kwh"])
                         - float(energy["solar_energy_used_kwh"]) - float(energy["grid_energy_used_kwh"]))
        conn.execute(
            """UPDATE energy_records SET estimated_smart_plug_reduction_kwh = ?,
                smart_plug_reduction_kwh = ?, remaining_shortage_kwh = ? WHERE event_id = ?""",
            (estimated, verified, max(0.0, initial_gap - verified), event_id),
        )


def marketplace_write_transaction(operation: Callable[[sqlite3.Connection], Any],
                                  *, db_path: str | Path | None = None) -> Any:
    """Run marketplace writes under one immediate transaction to prevent double allocation."""
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        return operation(conn)


def fetch_marketplace_neighborhoods(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    with _connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM marketplace_neighborhoods ORDER BY neighborhood_name, neighborhood_id"
        ).fetchall()
    return [dict(row) for row in rows]


def register_marketplace_neighborhood(neighborhood_id: str, neighborhood_name: str,
                                      declared_surplus_kwh: float,
                                      *, db_path: str | Path | None = None) -> dict[str, Any]:
    neighborhood_id = str(neighborhood_id).strip()
    neighborhood_name = str(neighborhood_name).strip()
    declared = _number(declared_surplus_kwh, "declared_surplus_kwh")
    if not neighborhood_id or not neighborhood_name:
        raise DatabaseValidationError("Neighborhood ID and name are required")

    def write(conn: sqlite3.Connection) -> dict[str, Any]:
        current = conn.execute(
            "SELECT created_at FROM marketplace_neighborhoods WHERE neighborhood_id = ?",
            (neighborhood_id,),
        ).fetchone()
        if current:
            active_remaining = conn.execute(
                "SELECT COALESCE(SUM(remaining_energy_kwh), 0) FROM marketplace_energy_offers "
                "WHERE neighborhood_id = ? AND offer_status = 'active'", (neighborhood_id,),
            ).fetchone()[0]
            committed = conn.execute(
                "SELECT COALESCE(SUM(matched_energy_kwh), 0) FROM marketplace_transactions "
                "WHERE seller_neighborhood_id = ?", (neighborhood_id,),
            ).fetchone()[0]
            if declared + 1e-9 < float(active_remaining) + float(committed):
                raise DatabaseValidationError("Declared surplus cannot be lower than active and already matched quantities")
            created_at = current["created_at"]
            conn.execute(
                "UPDATE marketplace_neighborhoods SET neighborhood_name = ?, declared_surplus_kwh = ? "
                "WHERE neighborhood_id = ?",
                (neighborhood_name, declared, neighborhood_id),
            )
        else:
            created_at = _now()
            conn.execute(
                "INSERT INTO marketplace_neighborhoods (neighborhood_id, neighborhood_name, declared_surplus_kwh, created_at) "
                "VALUES (?, ?, ?, ?)", (neighborhood_id, neighborhood_name, declared, created_at),
            )
        return {"neighborhood_id": neighborhood_id, "neighborhood_name": neighborhood_name,
                "declared_surplus_kwh": declared, "created_at": created_at}

    return marketplace_write_transaction(write, db_path=db_path)


def create_marketplace_offer(neighborhood_id: str, available_energy_kwh: float,
                             minimum_price_per_kwh: float, *, offer_id: str | None = None,
                             db_path: str | Path | None = None) -> dict[str, Any]:
    quantity = _number(available_energy_kwh, "available_energy_kwh", positive=True)
    price = _number(minimum_price_per_kwh, "minimum_price_per_kwh")
    offer_id = str(offer_id or uuid.uuid4().hex)
    timestamp = _now()

    def write(conn: sqlite3.Connection) -> dict[str, Any]:
        neighborhood = conn.execute(
            "SELECT * FROM marketplace_neighborhoods WHERE neighborhood_id = ?", (neighborhood_id,),
        ).fetchone()
        if neighborhood is None:
            raise DatabaseValidationError(f"Neighborhood {neighborhood_id} is not registered")
        active_remaining = conn.execute(
            "SELECT COALESCE(SUM(remaining_energy_kwh), 0) FROM marketplace_energy_offers "
            "WHERE neighborhood_id = ? AND offer_status = 'active'", (neighborhood_id,),
        ).fetchone()[0]
        committed = conn.execute(
            "SELECT COALESCE(SUM(matched_energy_kwh), 0) FROM marketplace_transactions "
            "WHERE seller_neighborhood_id = ?", (neighborhood_id,),
        ).fetchone()[0]
        available = float(neighborhood["declared_surplus_kwh"]) - float(active_remaining) - float(committed)
        if quantity > available + 1e-9:
            raise DatabaseValidationError(
                f"Offer exceeds undeclared surplus available ({max(0.0, available):.2f} kWh). "
                "Matched energy stays committed; cancelling an offer releases its unmatched remainder."
            )
        row = {
            "offer_id": offer_id, "neighborhood_id": neighborhood_id,
            "neighborhood_name": neighborhood["neighborhood_name"],
            "available_energy_kwh": quantity, "minimum_price_per_kwh": price,
            "offer_timestamp": timestamp, "remaining_energy_kwh": quantity,
            "offer_status": "active",
        }
        conn.execute(
            """INSERT INTO marketplace_energy_offers (
                offer_id, neighborhood_id, neighborhood_name, available_energy_kwh,
                minimum_price_per_kwh, offer_timestamp, remaining_energy_kwh, offer_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active')""",
            tuple(row[key] for key in ("offer_id", "neighborhood_id", "neighborhood_name",
                                       "available_energy_kwh", "minimum_price_per_kwh", "offer_timestamp",
                                       "remaining_energy_kwh")),
        )
        return row

    return marketplace_write_transaction(write, db_path=db_path)


def create_marketplace_request(neighborhood_id: str, required_energy_kwh: float,
                               maximum_price_per_kwh: float, *, request_id: str | None = None,
                               db_path: str | Path | None = None) -> dict[str, Any]:
    quantity = _number(required_energy_kwh, "required_energy_kwh", positive=True)
    price = _number(maximum_price_per_kwh, "maximum_price_per_kwh")
    request_id = str(request_id or uuid.uuid4().hex)
    timestamp = _now()

    def write(conn: sqlite3.Connection) -> dict[str, Any]:
        neighborhood = conn.execute(
            "SELECT * FROM marketplace_neighborhoods WHERE neighborhood_id = ?", (neighborhood_id,),
        ).fetchone()
        if neighborhood is None:
            raise DatabaseValidationError(f"Neighborhood {neighborhood_id} is not registered")
        row = {
            "request_id": request_id, "neighborhood_id": neighborhood_id,
            "neighborhood_name": neighborhood["neighborhood_name"],
            "required_energy_kwh": quantity, "maximum_price_per_kwh": price,
            "request_timestamp": timestamp, "remaining_energy_kwh": quantity,
            "request_status": "active",
        }
        conn.execute(
            """INSERT INTO marketplace_energy_requests (
                request_id, neighborhood_id, neighborhood_name, required_energy_kwh,
                maximum_price_per_kwh, request_timestamp, remaining_energy_kwh, request_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active')""",
            tuple(row[key] for key in ("request_id", "neighborhood_id", "neighborhood_name",
                                       "required_energy_kwh", "maximum_price_per_kwh", "request_timestamp",
                                       "remaining_energy_kwh")),
        )
        return row

    return marketplace_write_transaction(write, db_path=db_path)


def fetch_marketplace_offers(*, neighborhood_id: str | None = None, active_only: bool = False,
                             db_path: str | Path | None = None) -> list[dict[str, Any]]:
    clauses, values = [], []
    if active_only:
        clauses.append("offer_status = 'active'")
    if neighborhood_id:
        clauses.append("neighborhood_id = ?")
        values.append(neighborhood_id)
    query = "SELECT * FROM marketplace_energy_offers"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY offer_timestamp DESC, offer_id"
    with _connection(db_path) as conn:
        return [dict(row) for row in conn.execute(query, values).fetchall()]


def fetch_marketplace_requests(*, neighborhood_id: str | None = None, active_only: bool = False,
                               db_path: str | Path | None = None) -> list[dict[str, Any]]:
    clauses, values = [], []
    if active_only:
        clauses.append("request_status = 'active'")
    if neighborhood_id:
        clauses.append("neighborhood_id = ?")
        values.append(neighborhood_id)
    query = "SELECT * FROM marketplace_energy_requests"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY request_timestamp DESC, request_id"
    with _connection(db_path) as conn:
        return [dict(row) for row in conn.execute(query, values).fetchall()]


def fetch_marketplace_transactions(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    with _connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM marketplace_transactions ORDER BY transaction_timestamp DESC, transaction_id DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def cancel_marketplace_offer(offer_id: str, *, db_path: str | Path | None = None) -> None:
    with _connection(db_path) as conn:
        cursor = conn.execute(
            "UPDATE marketplace_energy_offers SET offer_status = 'cancelled' "
            "WHERE offer_id = ? AND offer_status = 'active'", (offer_id,),
        )
        if cursor.rowcount == 0:
            raise DatabaseValidationError("Offer was not found or is no longer active")


def cancel_marketplace_request(request_id: str, *, db_path: str | Path | None = None) -> None:
    with _connection(db_path) as conn:
        cursor = conn.execute(
            "UPDATE marketplace_energy_requests SET request_status = 'cancelled' "
            "WHERE request_id = ? AND request_status = 'active'", (request_id,),
        )
        if cursor.rowcount == 0:
            raise DatabaseValidationError("Request was not found or is no longer active")


def marketplace_summary(*, db_path: str | Path | None = None) -> dict[str, Any]:
    with _connection(db_path) as conn:
        offers = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(remaining_energy_kwh), 0) "
            "FROM marketplace_energy_offers WHERE offer_status = 'active'"
        ).fetchone()
        requests = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(remaining_energy_kwh), 0) "
            "FROM marketplace_energy_requests WHERE request_status = 'active'"
        ).fetchone()
        matched = conn.execute(
            "SELECT COALESCE(SUM(matched_energy_kwh), 0), COALESCE(SUM(estimated_transaction_value), 0) "
            "FROM marketplace_transactions WHERE transaction_status = 'simulated'"
        ).fetchone()
    return {
        "active_offers": int(offers[0]), "active_requests": int(requests[0]),
        "surplus_offered_kwh": float(offers[1]), "energy_requested_kwh": float(requests[1]),
        "matched_energy_kwh": float(matched[0]), "estimated_transaction_value": float(matched[1]),
    }
