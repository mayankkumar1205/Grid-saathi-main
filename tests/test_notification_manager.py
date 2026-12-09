import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from database import db_manager as db
import fairness_engine
from modules import notification_manager as notifications


class NotificationManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "notification_test.db"
        db.initialize_database(self.path)
        self.now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
        self.homes = [
            {"household_id": "H1", "household_name": "Plug home", "registered": True,
             "consent_active": True, "smart_plug_available": True},
            {"household_id": "H2", "household_name": "Manual home", "registered": True,
             "consent_active": True, "smart_plug_available": False},
        ]
        self.appliances = [
            {"appliance_id": "A1", "household_id": "H1", "appliance_name": "Geyser",
             "category": "water heating", "rated_power_kw": 1.0, "permission_active": True,
             "critical_status": False, "smart_plug_available": True, "available_for_interrupt": True},
            {"appliance_id": "A2", "household_id": "H2", "appliance_name": "Washer",
             "category": "laundry", "rated_power_kw": 1.0, "permission_active": True,
             "critical_status": False, "smart_plug_available": False, "available_for_interrupt": True},
        ]
        for home in self.homes:
            db.add_household(home, db_path=self.path)
        for appliance in self.appliances:
            db.add_appliance(appliance, db_path=self.path)
        self.save_energy("EVENT-1")

    def tearDown(self):
        self.temp_dir.cleanup()

    def save_energy(self, event_id):
        db.save_energy_record({
            "event_id": event_id, "timestamp": self.now.isoformat(),
            "total_demand_kwh": 10, "battery_energy_used_kwh": 0,
            "solar_energy_used_kwh": 0, "grid_energy_used_kwh": 0,
            "smart_plug_reduction_kwh": 0, "remaining_shortage_kwh": 10,
            "demand_kw": 10, "duration_hours": 1,
        }, db_path=self.path)

    def create_batch(self, event_id="EVENT-1", shortage=2):
        return notifications.create_requests_for_shortage(
            event_id=event_id, shortage_kwh=shortage,
            households=db.fetch_households(db_path=self.path),
            appliances=db.fetch_appliances(db_path=self.path),
            participation_history=db.fetch_participation_history(db_path=self.path),
            duration_hours=2, response_window_minutes=30, monthly_limit=2,
            now=self.now, db_path=self.path,
        )

    def test_households_with_and_without_plugs_get_different_guidance(self):
        batch = self.create_batch(shortage=3)
        by_home = {row["household_id"]: row for row in batch}
        self.assertEqual(by_home["H1"]["participation_mode"], "smart_plug_assisted")
        self.assertEqual(by_home["H2"]["participation_mode"], "manual")
        self.assertIn("does not directly control", notifications.notification_copy("smart_plug_assisted", 2)["message"])
        self.assertIn("manually switching off", notifications.notification_copy("manual", 2)["message"])

    def test_consent_and_critical_appliance_rules_filter_households(self):
        homes = self.homes + [{"household_id": "H3", "registered": True,
                               "consent_active": False, "smart_plug_available": False}]
        devices = self.appliances + [{
            "appliance_id": "A3", "household_id": "H3", "appliance_name": "Medical device",
            "category": "medical", "rated_power_kw": 0.5, "permission_active": True,
            "critical_status": True,
        }]
        eligible, report = notifications.get_eligible_appliances(homes, devices)
        self.assertEqual({row["appliance_id"] for row in eligible}, {"A1", "A2"})
        self.assertEqual(report[-1]["eligibility_reason"], "Household consent is inactive")

    def test_duplicate_requests_for_event_household_are_prevented(self):
        batch = self.create_batch(shortage=1)
        self.assertEqual(len(batch), 1)
        again = self.create_batch(shortage=1)
        self.assertEqual(len(again), 0)
        self.assertEqual(len(db.fetch_demand_response_requests(event_id="EVENT-1", db_path=self.path)), 1)

    def test_accept_decline_expiry_and_completion_are_persisted(self):
        batch = self.create_batch(shortage=3)
        by_home = {row["household_id"]: row for row in batch}
        notifications.accept_request(by_home["H1"]["request_id"], now=self.now, db_path=self.path)
        notifications.decline_request(by_home["H2"]["request_id"], now=self.now, db_path=self.path)
        result = notifications.complete_request(
            by_home["H1"]["request_id"], ["A1"], reported_duration_hours=1,
            now=self.now, db_path=self.path,
        )
        self.assertEqual(result, {"estimated_reduction_kwh": 1.0, "verified_reduction_kwh": 0.0})
        completed = db.fetch_demand_response_requests(household_id="H1", db_path=self.path)[0]
        self.assertEqual(completed["reported_duration_hours"], 1)
        self.assertEqual(notifications.expire_overdue_requests(
            now=datetime(2026, 12, 4, 10, 31, tzinfo=timezone.utc), db_path=self.path), 0)
        statuses = {row["household_id"]: row["response_status"]
                    for row in notifications.request_history(event_id="EVENT-1", db_path=self.path)}
        self.assertEqual(statuses, {"H1": "COMPLETED", "H2": "DECLINED"})
        self.assertEqual(db.history_summary(db_path=self.path)["household_interruptions"], 1)
        self.assertEqual(db.history_summary(db_path=self.path)["confirmed_smart_plug_reduction_kwh"], 0)
        report = {row["household_id"]: row for row in fairness_engine.notification_fairness_report(
            db.fetch_households(db_path=self.path),
            db.fetch_participation_history(db_path=self.path), now=self.now,
        )}
        self.assertEqual(report["H2"]["total_interruptions"], 0)
        self.assertEqual(report["H2"]["monthly_interruptions"], 0)

    def test_completed_estimate_does_not_close_gap_or_block_next_request(self):
        first = self.create_batch(shortage=2)
        self.assertEqual(len(first), 1)
        request = first[0]
        notifications.accept_request(request["request_id"], now=self.now, db_path=self.path)
        notifications.complete_request(request["request_id"], ["A1"], now=self.now, db_path=self.path)
        totals = notifications.reductions_for_event("EVENT-1", db_path=self.path)
        self.assertEqual(totals["estimated_reduction_kwh"], 2)
        self.assertEqual(totals["verified_reduction_kwh"], 0)
        second = self.create_batch(shortage=2)
        self.assertEqual([row["household_id"] for row in second], ["H2"])

    def test_meter_verification_updates_shortage_only_with_source(self):
        request, = self.create_batch(shortage=2)
        notifications.accept_request(request["request_id"], now=self.now, db_path=self.path)
        notifications.complete_request(request["request_id"], ["A1"], now=self.now, db_path=self.path)
        with self.assertRaises(db.DatabaseValidationError):
            db.record_verified_reduction(request["request_id"], 1, "", db_path=self.path)
        db.record_verified_reduction(request["request_id"], 1, "demo meter M-1", db_path=self.path)
        record = db.fetch_energy_records(db_path=self.path)[0]
        self.assertEqual(record["smart_plug_reduction_kwh"], 1)
        self.assertEqual(record["remaining_shortage_kwh"], 9)

    def test_revoked_consent_prevents_new_request(self):
        created = self.create_batch(shortage=1)
        self.assertEqual([row["household_id"] for row in created], ["H1"])
        db.update_household_consent("H1", False, db_path=self.path)
        current = db.fetch_demand_response_requests(event_id="EVENT-1", db_path=self.path)
        self.assertEqual(current[0]["response_status"], "WITHDRAWN")
        batch = self.create_batch(shortage=2)
        self.assertEqual([row["household_id"] for row in batch], ["H2"])

    def test_prior_request_exposure_rotates_outreach_without_counting_declines_as_participation(self):
        first = self.create_batch(shortage=1)
        self.assertEqual([row["household_id"] for row in first], ["H1"])
        self.save_energy("EVENT-2")
        second = self.create_batch(event_id="EVENT-2", shortage=1)
        self.assertEqual([row["household_id"] for row in second], ["H2"])


if __name__ == "__main__":
    unittest.main()
