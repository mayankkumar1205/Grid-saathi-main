import unittest

import energy_manager
import smart_plug_manager as plugs


def home_record(consent=True, registered=True, household_plug=True, household_id="H1"):
    return {
        "household_id": household_id, "household_name": household_id,
        "registered": registered, "consent_active": consent,
        "smart_plug_available": household_plug, "created_at": "2026-01-01",
    }


def appliance_record(appliance_id="A1", household_id="H1", power=1.0, **overrides):
    record = {
        "appliance_id": appliance_id, "household_id": household_id,
        "appliance_name": appliance_id, "category": "geyser", "rated_power_kw": power,
        "permission_active": True, "critical_status": False,
        "smart_plug_available": True, "available_for_interrupt": True,
        "safety_approved": True, "operating_conditions_met": True,
        "manual_override": False, "device_status": "available",
    }
    record.update(overrides)
    return record


class SmartPlugManagerTests(unittest.TestCase):
    def test_registered_consenting_household_and_permitted_load_are_eligible(self):
        eligible, report = plugs.get_eligible_appliances([home_record()], [appliance_record()])
        self.assertEqual(len(eligible), 1)
        self.assertTrue(report[0]["eligible"])
        self.assertIn("all consent", report[0]["eligibility_reason"])

    def test_household_registration_consent_and_hardware_are_enforced(self):
        homes = [home_record(registered=False), home_record(consent=False, household_id="H2"),
                 home_record(household_plug=False, household_id="H3")]
        appliances = [appliance_record("A1"), appliance_record("A2", "H2"), appliance_record("A3", "H3")]
        eligible, report = plugs.get_eligible_appliances(homes, appliances)
        self.assertEqual(eligible, [])
        self.assertIn("not registered", report[0]["eligibility_reason"])
        self.assertIn("consent", report[1]["eligibility_reason"])
        self.assertIn("household smart plug", report[2]["eligibility_reason"].lower())

    def test_revoked_consent_immediately_removes_eligibility(self):
        homes, appliances = [home_record()], [appliance_record()]
        self.assertEqual(len(plugs.get_eligible_appliances(homes, appliances)[0]), 1)
        plugs.update_household(homes, "H1", consent_active=False)
        self.assertEqual(plugs.get_eligible_appliances(homes, appliances)[0], [])

    def test_critical_medical_permission_and_plug_rules_are_enforced(self):
        home = home_record()
        appliances = [
            appliance_record("critical", critical_status=True),
            appliance_record("medical", category="medical"),
            appliance_record("denied", permission_active=False),
            appliance_record("no-plug", smart_plug_available=False),
            appliance_record("override", manual_override=True, device_status="manually overridden"),
            appliance_record("unavailable", available_for_interrupt=False),
        ]
        eligible, report = plugs.get_eligible_appliances([home], appliances)
        self.assertEqual(eligible, [])
        self.assertEqual(len(report), 6)
        self.assertTrue(all(row["eligibility_reason"] != "Eligible: all consent, safety, permission, and device checks passed" for row in report))

    def test_water_pump_requires_approval_and_safe_conditions(self):
        pump = appliance_record(category="water pump", safety_approved=True, operating_conditions_met=False)
        eligible, report = plugs.get_eligible_appliances([home_record()], [pump])
        self.assertEqual(eligible, [])
        self.assertIn("safety approval", report[0]["eligibility_reason"])

    def test_registration_and_appliance_power_validation(self):
        homes, appliances = [], []
        plugs.register_household(homes, "H1", "Home", consent_active=True)
        with self.assertRaises(ValueError):
            plugs.register_household(homes, "h1", "Duplicate")
        with self.assertRaises(ValueError):
            plugs.add_appliance(appliances, homes, appliance_id="A1", household_id="H1",
                                appliance_name="Geyser", category="water heating", rated_power_kw=-1)
        with self.assertRaises(ValueError):
            plugs.update_appliance([appliance_record()], "A1", rated_power_kw=0)

    def test_appliance_add_and_update_store_owner_permission(self):
        homes, appliances = [home_record()], []
        created = plugs.add_appliance(
            appliances, homes, appliance_id="A9", household_id="H1", appliance_name="Geyser",
            category="water heating", rated_power_kw=1.5, permission_active=False,
            smart_plug_available=True,
        )
        self.assertFalse(created["permission_active"])
        plugs.update_appliance(appliances, "A9", permission_active=True, rated_power_kw=2.0)
        self.assertEqual(appliances[0]["rated_power_kw"], 2.0)
        self.assertEqual(len(plugs.get_eligible_appliances(homes, appliances)[0]), 1)

    def test_zero_shortage_does_not_activate_scheduler(self):
        result = plugs.schedule_smart_plugs(0, [appliance_record()], 1)
        self.assertFalse(result["activated"])
        self.assertEqual(result["commands"], [])

    def test_selects_whole_appliances_without_overshoot_and_calculates_energy(self):
        candidates = [appliance_record("geyser", power=2),
                      appliance_record("washer", household_id="H2", power=0.5),
                      appliance_record("pump", household_id="H3", power=1)]
        result = plugs.schedule_smart_plugs(3, candidates, 0.5)
        self.assertTrue(result["activated"])
        self.assertEqual(result["selected_load_kw"], 3)
        self.assertEqual(result["estimated_reduction_kwh"], 1.5)
        self.assertEqual(result["confirmed_reduction_kwh"], 1.5)
        self.assertEqual(result["final_shortage_kw"], 0)
        self.assertTrue(result["fully_addressed"])

    def test_failed_commands_are_not_counted_as_confirmed_reduction(self):
        result = plugs.schedule_smart_plugs(2, [appliance_record(power=2)], 0.5, success_rate=0, seed=4)
        self.assertEqual(result["estimated_reduction_kwh"], 1)
        self.assertEqual(result["confirmed_reduction_kwh"], 0)
        self.assertEqual(result["final_shortage_kw"], 2)
        self.assertEqual(result["commands"][0]["device_status"], "failed")

    def test_simulated_response_is_repeatable_for_fixed_seed(self):
        candidates = [appliance_record(power=1)]
        first = plugs.schedule_smart_plugs(1, candidates, 1, success_rate=0.5, seed=8)
        second = plugs.schedule_smart_plugs(1, candidates, 1, success_rate=0.5, seed=8)
        self.assertEqual([c["device_status"] for c in first["commands"]],
                         [c["device_status"] for c in second["commands"]])

    def test_reset_only_resets_device_states_and_preserves_overrides(self):
        paused = appliance_record("paused", device_status="paused", available_for_interrupt=False)
        overridden = appliance_record("override", device_status="manually overridden", manual_override=True)
        appliances = [paused, overridden]
        plugs.reset_device_states(appliances)
        self.assertEqual(paused["device_status"], "available")
        self.assertEqual(overridden["device_status"], "manually overridden")

    def test_insufficient_eligible_load_leaves_shortage_visible(self):
        result = plugs.schedule_smart_plugs(3, [appliance_record(power=2)], 1)
        self.assertEqual(result["confirmed_reduction_kw"], 2)
        self.assertEqual(result["final_shortage_kw"], 1)
        self.assertTrue(result["more_flexible_load_required"])

    def test_manual_override_excludes_device_and_resume_restores_availability(self):
        device = appliance_record(power=1)
        plugs.apply_manual_override(device)
        self.assertEqual(plugs.get_eligible_appliances([home_record()], [device])[0], [])
        plugs.clear_manual_override(device)
        result = plugs.schedule_smart_plugs(1, [device], 1)
        plugs.apply_command_result([device], result["commands"][0])
        resumed = plugs.simulate_resume_command([device])
        self.assertEqual(resumed[0]["device_status"], "resumed")
        self.assertTrue(device["available_for_interrupt"])

    def test_phase_one_shortage_is_passed_to_phase_two(self):
        phase_one = energy_manager.run_energy_management(
            demand_kw=10, battery_stations=[], solar_generation_kw=3,
            grid_supply_kw=2, duration_hours=1,
        )
        self.assertEqual(phase_one["shortage_before_response_kw"], 5)
        result = plugs.schedule_smart_plugs(
            phase_one["shortage_before_response_kw"],
            [appliance_record("A1", power=2), appliance_record("A2", "H2", power=3)], 1,
        )
        self.assertEqual(result["final_shortage_kw"], 0)
        self.assertEqual(result["confirmed_reduction_kwh"], 5)


if __name__ == "__main__":
    unittest.main()
