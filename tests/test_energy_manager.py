import unittest

from energy_manager import run_energy_management


def battery(energy=200, reserve=0, max_kw=200, available=True, status="operational"):
    return {
        "station_id": "B1", "capacity_kwh": 300, "available_energy_kwh": energy,
        "reserve_energy_kwh": reserve, "max_output_kw": max_kw,
        "available": available, "operating_status": status,
    }


def home(household_id="H1", power=100, **overrides):
    record = {
        "household_id": household_id, "registered": True, "consent_active": True,
        "monthly_interruptions": 0, "last_interruption_at": None,
        "appliances": [{
            "appliance_id": f"{household_id}-A1", "power_kw": power,
            "permission_active": True, "critical": False,
            "smart_plug_available": True, "available": True,
        }],
    }
    record.update(overrides)
    return record


class EnergyManagerTests(unittest.TestCase):
    def test_blueprint_example_has_exact_energy_balance(self):
        result = run_energy_management(
            demand_kw=1000, battery_stations=[battery()], solar_generation_kw=300,
            grid_supply_kw=200, duration_hours=1,
            households=[home("H1", 100), home("H2", 100), home("H3", 100)],
        )
        self.assertEqual(result["battery_kwh"], 200)
        self.assertEqual(result["remaining_after_battery_kw"], 800)
        self.assertEqual(result["solar_contribution_kwh"], 300)
        self.assertEqual(result["remaining_after_solar_kw"], 500)
        self.assertEqual(result["grid_contribution_kwh"], 200)
        self.assertEqual(result["shortage_before_response_kwh"], 300)
        self.assertEqual(result["household_reduction_kwh"], 300)
        self.assertEqual(result["final_shortage_kwh"], 0)
        self.assertEqual(result["adjusted_demand_kw"], 700)

    def test_battery_reserve_and_maximum_output_are_respected(self):
        result = run_energy_management(200, [battery(energy=180, reserve=80, max_kw=40)], 0, 0, 2)
        self.assertEqual(result["battery_kw"], 40)
        self.assertEqual(result["battery_kwh"], 80)
        self.assertEqual(result["updated_battery_stations"][0]["remaining_energy_kwh"], 100)

    def test_battery_can_cover_demand_and_skip_response(self):
        result = run_energy_management(100, [battery(energy=200)], 50, 50, 1, [home()])
        self.assertEqual(result["battery_kw"], 100)
        self.assertFalse(result["smart_plug_required"])
        self.assertEqual(result["selected_appliances"], [])

    def test_unavailable_battery_and_zero_solar_leave_grid_shortage(self):
        result = run_energy_management(300, [battery(available=False)], 0, 100, 1)
        self.assertEqual(result["battery_kw"], 0)
        self.assertEqual(result["solar_contribution_kw"], 0)
        self.assertEqual(result["grid_contribution_kw"], 100)
        self.assertEqual(result["final_shortage_kw"], 200)

    def test_ineligible_or_unsafe_appliances_are_excluded(self):
        homes = [
            home("no-consent", 100, consent_active=False),
            home("not-registered", 100, registered=False),
            home("capped", 100, monthly_interruptions=2),
            home("critical", 100),
            home("denied", 100),
            home("no-plug", 100),
            home("good", 100),
        ]
        homes[3]["appliances"][0]["critical"] = True
        homes[4]["appliances"][0]["permission_active"] = False
        homes[5]["appliances"][0]["smart_plug_available"] = False
        result = run_energy_management(1000, [], 0, 0, 1, homes)
        self.assertEqual([item["household_id"] for item in result["selected_appliances"]], ["good"])
        self.assertEqual(result["final_shortage_kw"], 900)

    def test_insufficient_load_is_reported_honestly(self):
        result = run_energy_management(500, [], 0, 0, 2, [home(power=100)])
        self.assertEqual(result["household_reduction_kwh"], 200)
        self.assertEqual(result["final_shortage_kwh"], 800)

    def test_duration_converts_power_to_energy_and_rejects_invalid_input(self):
        result = run_energy_management(100, [battery(energy=100)], 0, 0, 2)
        self.assertEqual(result["battery_kw"], 50)
        self.assertEqual(result["battery_kwh"], 100)
        with self.assertRaises(ValueError):
            run_energy_management(100, [], 0, 0, 0)
        with self.assertRaises(ValueError):
            run_energy_management(100, [], 0, 0, 1, monthly_limit=True)


if __name__ == "__main__":
    unittest.main()
