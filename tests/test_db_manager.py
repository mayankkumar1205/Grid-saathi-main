import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from database import db_manager as db
import fairness_engine


class DatabaseManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "test_gridsaathi.db"
        db.initialize_database(self.path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def add_home_and_device(self):
        db.add_household({
            "household_id": "H1", "household_name": "Test Home",
            "registered": True, "consent_active": True, "smart_plug_available": True,
        }, db_path=self.path)
        db.add_appliance({
            "appliance_id": "A1", "household_id": "H1", "appliance_name": "Geyser",
            "category": "water heating", "rated_power_kw": 2.0,
            "permission_active": True, "critical_status": False,
            "smart_plug_available": True, "device_status": "available",
            "available_for_interrupt": True,
        }, db_path=self.path)

    def energy_record(self, event_id="EV1"):
        return {
            "event_id": event_id, "timestamp": "2026-12-04T10:00:00+00:00",
            "total_demand_kwh": 10, "battery_energy_used_kwh": 2,
            "solar_energy_used_kwh": 3, "grid_energy_used_kwh": 1,
            "smart_plug_reduction_kwh": 2, "estimated_smart_plug_reduction_kwh": 2.5,
            "remaining_shortage_kwh": 2, "demand_kw": 10, "duration_hours": 1,
            "battery_power_kw": 2, "solar_generation_kw": 3, "grid_supply_kw": 1,
            "available_supply_kwh": 6,
        }

    def test_initialization_creates_expected_tables_and_reuses_existing_data(self):
        db.add_household({"household_id": "H1", "household_name": "One"}, db_path=self.path)
        db.initialize_database(self.path)
        self.assertEqual(db.household_count(db_path=self.path), 1)
        with closing(sqlite3.connect(self.path)) as conn:
            names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"households", "appliances", "energy_records", "smart_plug_events", "fairness_history"}.issubset(names))
            self.assertTrue({"demand_response_requests", "participation_history"}.issubset(names))
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 5)

    def test_household_and_appliance_records_round_trip_with_foreign_key(self):
        self.add_home_and_device()
        self.assertEqual(db.fetch_households(db_path=self.path)[0]["household_id"], "H1")
        appliance = db.fetch_appliances(db_path=self.path)[0]
        self.assertEqual(appliance["household_id"], "H1")
        self.assertTrue(appliance["permission_active"])
        with self.assertRaises(sqlite3.IntegrityError):
            db.add_appliance({
                "appliance_id": "ORPHAN", "household_id": "missing", "appliance_name": "Pump",
                "category": "water pump", "rated_power_kw": 1,
            }, db_path=self.path)

    def test_consent_and_appliance_permission_updates_persist(self):
        self.add_home_and_device()
        db.update_household_consent("H1", False, db_path=self.path)
        db.update_appliance_permission("A1", False, db_path=self.path)
        db.initialize_database(self.path)
        self.assertFalse(db.fetch_households(db_path=self.path)[0]["consent_active"])
        self.assertFalse(db.fetch_appliances(db_path=self.path)[0]["permission_active"])

    def test_energy_record_is_saved_and_duplicate_event_id_is_idempotent(self):
        self.assertTrue(db.save_energy_record(self.energy_record(), db_path=self.path))
        self.assertFalse(db.save_energy_record(self.energy_record(), db_path=self.path))
        rows = db.fetch_energy_records(db_path=self.path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["battery_energy_used_kwh"], 2)

    def test_simulation_saves_events_and_never_counts_failed_energy(self):
        self.add_home_and_device()
        failed = {
            "command_id": "CMD1", "household_id": "H1", "appliance_id": "A1",
            "command": "simulated pause", "command_status": "command simulated",
            "device_status": "failed", "simulated_success": False,
            "estimated_energy_reduction_kwh": 1.0, "confirmed_energy_reduction_kwh": 1.0,
        }
        created = db.save_completed_simulation(self.energy_record(), [failed], [], db_path=self.path)
        self.assertTrue(created)
        event = db.fetch_smart_plug_events(db_path=self.path)[0]
        self.assertEqual(event["command_status"], "simulated failure")
        self.assertEqual(event["confirmed_reduction_kwh"], 0)
        self.assertEqual(db.history_summary(db_path=self.path)["confirmed_smart_plug_reduction_kwh"], 0)

    def test_fairness_history_survives_reinitialization_and_keeps_month_count(self):
        self.add_home_and_device()
        energy = self.energy_record()
        participation = {"household_id": "H1", "appliance_ids": ["A1"], "reason": "Lowest participation count"}
        db.save_completed_simulation(energy, [], [participation], db_path=self.path)
        db.initialize_database(self.path)
        history = db.fetch_fairness_history(db_path=self.path)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["monthly_interruption_count"], 1)
        ranked = fairness_engine.rank_households_for_fairness(
            db.fetch_households(db_path=self.path), history, monthly_limit=1,
            now=datetime(2026, 12, 4, tzinfo=timezone.utc),
        )
        self.assertEqual(ranked, [])

    def test_failed_device_status_cannot_be_counted_without_success_flag(self):
        self.add_home_and_device()
        db.save_smart_plug_event({
            "event_id": "FAILED-WITHOUT-FLAG", "household_id": "H1", "appliance_id": "A1",
            "command_status": "simulated failure", "device_status": "failed",
            "estimated_energy_reduction_kwh": 1, "confirmed_energy_reduction_kwh": 1,
        }, db_path=self.path)
        event, = db.fetch_smart_plug_events(db_path=self.path)
        self.assertEqual(event["confirmed_reduction_kwh"], 0)
        self.assertEqual(db.history_summary(db_path=self.path)["confirmed_smart_plug_reduction_kwh"], 0)

    def test_duplicate_simulation_submission_does_not_duplicate_related_rows(self):
        self.add_home_and_device()
        energy = self.energy_record("SAME-EVENT")
        command = {
            "command_id": "CMD-1", "household_id": "H1", "appliance_id": "A1",
            "command": "simulated pause", "device_status": "paused", "simulated_success": True,
            "estimated_energy_reduction_kwh": 1, "confirmed_energy_reduction_kwh": 1,
        }
        history = {"household_id": "H1", "appliance_ids": ["A1"]}
        self.assertTrue(db.save_completed_simulation(energy, [command], [history], db_path=self.path))
        self.assertFalse(db.save_completed_simulation(energy, [command], [history], db_path=self.path))
        self.assertEqual(len(db.fetch_energy_records(db_path=self.path)), 1)
        self.assertEqual(len(db.fetch_smart_plug_events(db_path=self.path)), 1)
        self.assertEqual(len(db.fetch_fairness_history(db_path=self.path)), 1)
        # Old simulated pauses are preserved as legacy rows, not counted as
        # voluntary household actions in the new notification-first workflow.
        self.assertEqual(db.history_summary(db_path=self.path)["household_interruptions"], 0)

    def test_failed_transaction_rolls_back_all_simulation_rows(self):
        energy = self.energy_record("BAD-FK")
        invalid_command = {
            "command_id": "CMD-X", "household_id": "missing", "appliance_id": "missing",
            "device_status": "paused", "simulated_success": True,
        }
        with self.assertRaises(sqlite3.IntegrityError):
            db.save_completed_simulation(energy, [invalid_command], [], db_path=self.path)
        self.assertEqual(db.fetch_energy_records(db_path=self.path), [])


if __name__ == "__main__":
    unittest.main()
