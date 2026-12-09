import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from database import db_manager as db
import energy_manager
import fairness_engine
from modules import notification_manager as notifications


class GridSaathiIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "integration.db"
        db.initialize_database(self.path)
        self.now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
        self.households = [
            {"household_id": "H1", "household_name": "North Block", "registered": True,
             "consent_active": True, "smart_plug_available": True},
            {"household_id": "H2", "household_name": "South Block", "registered": True,
             "consent_active": True, "smart_plug_available": False},
            {"household_id": "H3", "household_name": "East Block", "registered": True,
             "consent_active": True, "smart_plug_available": True},
        ]
        self.appliances = [
            {"appliance_id": "A1", "household_id": "H1", "appliance_name": "Flexible load 1",
             "category": "other", "rated_power_kw": 100, "permission_active": True,
             "critical_status": False, "smart_plug_available": True, "available_for_interrupt": True,
             "device_status": "available"},
            {"appliance_id": "A2", "household_id": "H2", "appliance_name": "Flexible load 2",
             "category": "other", "rated_power_kw": 100, "permission_active": True,
             "critical_status": False, "smart_plug_available": False, "available_for_interrupt": True,
             "device_status": "available"},
            {"appliance_id": "A3", "household_id": "H3", "appliance_name": "Flexible load 3",
             "category": "other", "rated_power_kw": 100, "permission_active": True,
             "critical_status": False, "smart_plug_available": True, "available_for_interrupt": True,
             "device_status": "available"},
        ]
        for home in self.households:
            db.add_household(home, db_path=self.path)
        for appliance in self.appliances:
            db.add_appliance(appliance, db_path=self.path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_energy_shortage_flows_through_voluntary_requests_and_persists(self):
        energy = energy_manager.run_energy_management(
            demand_kw=1000,
            battery_stations=[{
                "station_id": "B1", "capacity_kwh": 200, "available_energy_kwh": 200,
                "reserve_energy_kwh": 0, "max_output_kw": 200,
                "available": True, "operating_status": "operational",
            }],
            solar_generation_kw=300, grid_supply_kw=200, duration_hours=1,
            households=[],
        )
        self.assertEqual(energy["shortage_before_response_kwh"], 300)
        event_id = "E2E-NOTIFICATION-001"
        timestamp = self.now.isoformat()
        self.assertTrue(db.save_energy_record({
            "event_id": event_id, "timestamp": timestamp,
            "total_demand_kwh": energy["original_demand_kwh"],
            "battery_energy_used_kwh": energy["battery_kwh"],
            "solar_energy_used_kwh": energy["solar_contribution_kwh"],
            "grid_energy_used_kwh": energy["grid_contribution_kwh"],
            "smart_plug_reduction_kwh": 0,
            "estimated_smart_plug_reduction_kwh": 0,
            "remaining_shortage_kwh": energy["shortage_before_response_kwh"],
            "demand_kw": 1000, "duration_hours": 1,
            "battery_power_kw": energy["battery_kw"], "solar_generation_kw": 300,
            "grid_supply_kw": 200, "available_supply_kwh": 700,
        }, db_path=self.path))

        requests = notifications.create_requests_for_shortage(
            event_id=event_id, shortage_kwh=300,
            households=db.fetch_households(db_path=self.path),
            appliances=db.fetch_appliances(db_path=self.path), participation_history=[],
            duration_hours=1, response_window_minutes=30, monthly_limit=2,
            now=self.now, db_path=self.path,
        )
        self.assertEqual(len(requests), 3)
        self.assertEqual({row["participation_mode"] for row in requests}, {"manual", "smart_plug_assisted"})

        h1_request = next(row for row in requests if row["household_id"] == "H1")
        h2_request = next(row for row in requests if row["household_id"] == "H2")
        h3_request = next(row for row in requests if row["household_id"] == "H3")
        notifications.accept_request(h1_request["request_id"], now=self.now, db_path=self.path)
        notifications.decline_request(h2_request["request_id"], now=self.now, db_path=self.path)
        notifications.complete_request(h1_request["request_id"], ["A1"],
                                       now=self.now, db_path=self.path)
        self.assertEqual(notifications.expire_overdue_requests(
            now=datetime(2026, 12, 4, 10, 31, tzinfo=timezone.utc), db_path=self.path), 1)

        # A reported action is only an estimate. No meter is connected, so it
        # does not reduce the unresolved 300 kWh shortage.
        saved_energy = db.fetch_energy_records(db_path=self.path)[0]
        self.assertEqual(saved_energy["estimated_smart_plug_reduction_kwh"], 100)
        self.assertEqual(saved_energy["smart_plug_reduction_kwh"], 0)
        self.assertEqual(saved_energy["remaining_shortage_kwh"], 300)
        statuses = {row["household_id"]: row["response_status"]
                    for row in db.fetch_demand_response_requests(event_id=event_id, db_path=self.path)}
        self.assertEqual(statuses, {"H1": "COMPLETED", "H2": "DECLINED", "H3": "NO_RESPONSE"})
        self.assertEqual(db.fetch_smart_plug_events(db_path=self.path), [])

        db.initialize_database(self.path)
        rows = db.fetch_participation_history(event_id=event_id, db_path=self.path)
        self.assertEqual(len(rows), 3)
        ranked = fairness_engine.rank_households_for_notifications(
            db.fetch_households(db_path=self.path), rows, monthly_limit=2,
            now=datetime(2026, 12, 4, 11, 0, tzinfo=timezone.utc),
        )
        self.assertNotIn("H1", [row["household_id"] for row in ranked[:1]])
        self.assertEqual(db.history_summary(db_path=self.path)["household_interruptions"], 1)


if __name__ == "__main__":
    unittest.main()
