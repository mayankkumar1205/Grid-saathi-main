"""Deterministic, database-backed Community Solar marketplace matching."""
from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import Any
import sqlite3

from database import db_manager as db


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _match_in_transaction(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Match cheapest active offers to earliest eligible requests inside one write lock."""
    offers = conn.execute(
        """SELECT * FROM marketplace_energy_offers
        WHERE offer_status = 'active' AND remaining_energy_kwh > 0
        ORDER BY minimum_price_per_kwh ASC, offer_timestamp ASC, offer_id ASC"""
    ).fetchall()
    created: list[dict[str, Any]] = []
    for offer in offers:
        requests = conn.execute(
            """SELECT * FROM marketplace_energy_requests
            WHERE request_status = 'active' AND remaining_energy_kwh > 0
              AND maximum_price_per_kwh >= ?
            ORDER BY request_timestamp ASC, request_id ASC""",
            (offer["minimum_price_per_kwh"],),
        ).fetchall()
        offer_remaining = float(offer["remaining_energy_kwh"])
        for request in requests:
            if offer_remaining <= 1e-9:
                break
            request_remaining = float(request["remaining_energy_kwh"])
            quantity = min(offer_remaining, request_remaining)
            if quantity <= 1e-9:
                continue
            price = float(offer["minimum_price_per_kwh"])
            value = quantity * price
            timestamp = _utc_now()
            transaction = {
                "transaction_id": uuid.uuid4().hex,
                "offer_id": offer["offer_id"], "request_id": request["request_id"],
                "seller_neighborhood_id": offer["neighborhood_id"],
                "buyer_neighborhood_id": request["neighborhood_id"],
                "seller_neighborhood": offer["neighborhood_name"],
                "buyer_neighborhood": request["neighborhood_name"],
                "matched_energy_kwh": quantity,
                "agreed_price_per_kwh": price,
                "estimated_transaction_value": value,
                "transaction_timestamp": timestamp,
                "transaction_status": "simulated",
            }
            conn.execute(
                """INSERT INTO marketplace_transactions (
                    transaction_id, offer_id, request_id, seller_neighborhood_id,
                    buyer_neighborhood_id, seller_neighborhood, buyer_neighborhood,
                    matched_energy_kwh, agreed_price_per_kwh, estimated_transaction_value,
                    transaction_timestamp, transaction_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'simulated')""",
                tuple(transaction[key] for key in (
                    "transaction_id", "offer_id", "request_id", "seller_neighborhood_id",
                    "buyer_neighborhood_id", "seller_neighborhood", "buyer_neighborhood",
                    "matched_energy_kwh", "agreed_price_per_kwh", "estimated_transaction_value",
                    "transaction_timestamp",
                )),
            )
            offer_remaining = max(0.0, offer_remaining - quantity)
            request_remaining = max(0.0, request_remaining - quantity)
            conn.execute(
                "UPDATE marketplace_energy_requests SET remaining_energy_kwh = ?, request_status = ? "
                "WHERE request_id = ? AND request_status = 'active'",
                (request_remaining, "completed" if request_remaining <= 1e-9 else "active", request["request_id"]),
            )
            created.append(transaction)
        conn.execute(
            "UPDATE marketplace_energy_offers SET remaining_energy_kwh = ?, offer_status = ? "
            "WHERE offer_id = ? AND offer_status = 'active'",
            (offer_remaining, "completed" if offer_remaining <= 1e-9 else "active", offer["offer_id"]),
        )
    return created


def run_marketplace_matching(*, db_path=None) -> list[dict[str, Any]]:
    """Commit all matches atomically; matched values are estimates, not delivery."""
    return db.marketplace_write_transaction(_match_in_transaction, db_path=db_path)


def get_marketplace_overview(*, db_path=None) -> dict[str, Any]:
    """Expose live marketplace totals without mixing them into feeder energy balance."""
    return db.marketplace_summary(db_path=db_path)
