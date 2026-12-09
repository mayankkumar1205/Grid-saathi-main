import unittest
from datetime import datetime, timezone

import fairness_engine
from smart_plug_manager import make_demo_data


NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def household(household_id, *, registered=True, consent=True, plug=True):
    return {
        "household_id": household_id, "household_name": household_id,
        "registered": registered, "consent_active": consent,
        "smart_plug_available": plug,
    }


def history(household_id, timestamp):
    return {"household_id": household_id, "timestamp": timestamp}


def appliance(appliance_id, household_id, power):
    return {
        "appliance_id": appliance_id, "household_id": household_id,
        "appliance_name": appliance_id, "rated_power_kw": power,
    }


class FairnessEngineTests(unittest.TestCase):
    def test_never_participated_ranks_first_then_fewer_interruptions(self):
        homes = [household("H3"), household("H2"), household("H1")]
        records = [history("H1", "2026-12-01T10:00:00+00:00"),
                   history("H2", "2026-12-02T10:00:00+00:00")]
        ranked = fairness_engine.rank_households_for_fairness(homes, records, now=NOW)
        self.assertEqual([row["household_id"] for row in ranked], ["H3", "H1", "H2"])

    def test_equal_counts_rank_older_timestamp_then_id(self):
        homes = [household("H2"), household("H1"), household("H3")]
        records = [history("H1", "2026-12-03T10:00:00+00:00"),
                   history("H2", "2026-12-01T10:00:00+00:00")]
        ranked = fairness_engine.rank_households_for_fairness(homes, records, now=NOW)
        self.assertEqual([row["household_id"] for row in ranked], ["H3", "H2", "H1"])

    def test_monthly_cap_excludes_household_but_history_is_calendar_month_based(self):
        homes = [household("H1"), household("H2")]
        records = [history("H1", "2026-12-01T10:00:00+00:00"),
                   history("H1", "2026-12-02T10:00:00+00:00"),
                   history("H2", "2026-11-30T23:00:00+00:00")]
        ranked = fairness_engine.rank_households_for_fairness(homes, records, monthly_limit=2, now=NOW)
        self.assertEqual([row["household_id"] for row in ranked], ["H2"])
        report = fairness_engine.household_fairness_report(homes, records, monthly_limit=2, now=NOW)
        h1 = next(row for row in report if row["household_id"] == "H1")
        h2 = next(row for row in report if row["household_id"] == "H2")
        self.assertEqual(h1["monthly_interruptions"], 2)
        self.assertEqual(h2["monthly_interruptions"], 0)

    def test_consent_registration_and_plug_rules_exclude_households(self):
        homes = [household("H1", registered=False), household("H2", consent=False),
                 household("H3", plug=False), household("H4")]
        ranked = fairness_engine.rank_households_for_fairness(homes, [], now=NOW)
        self.assertEqual([row["household_id"] for row in ranked], ["H4"])

    def test_appliance_selection_uses_fairness_order(self):
        homes = [household("H1"), household("H2")]
        appliances = [appliance("A1", "H1", 1), appliance("A2", "H2", 1)]
        records = [history("H1", "2026-12-02T10:00:00+00:00")]
        result = fairness_engine.select_fair_appliances(
            1, appliances, homes, records, 0.5, monthly_limit=2, now=NOW,
        )
        self.assertEqual(result["ranked_household_ids"], ["H2", "H1"])
        self.assertEqual(result["selected_household_ids"], ["H2"])
        self.assertEqual(result["commands"][0]["appliance_id"], "A2")

    def test_monthly_limit_is_enforced_during_selection(self):
        homes, appliances = [household("H1")], [appliance("A1", "H1", 1)]
        records = [history("H1", "2026-12-01T10:00:00+00:00"),
                   history("H1", "2026-12-02T10:00:00+00:00")]
        result = fairness_engine.select_fair_appliances(
            1, appliances, homes, records, 1, monthly_limit=2, now=NOW,
        )
        self.assertEqual(result["commands"], [])
        self.assertEqual(result["final_shortage_kw"], 1)

    def test_one_household_counts_once_for_multiple_paused_appliances(self):
        home = household("H1")
        appliances = [appliance("A1", "H1", 2), appliance("A2", "H1", 1), appliance("A3", "H1", 0.5)]
        result = fairness_engine.select_fair_appliances(3.5, appliances, [home], [], 0.5, now=NOW)
        self.assertEqual(len(result["commands"]), 3)
        self.assertEqual(result["household_interruption_count"], 1)
        self.assertEqual(len(result["participation_events"]), 1)
        self.assertEqual(len(result["participation_events"][0]["appliance_ids"]), 3)

    def test_failed_commands_do_not_create_participation_history(self):
        result = fairness_engine.select_fair_appliances(
            1, [appliance("A1", "H1", 1)], [household("H1")], [], 1,
            success_rate=0, now=NOW,
        )
        self.assertEqual(result["confirmed_reduction_kw"], 0)
        self.assertEqual(result["participation_events"], [])

    def test_monthly_limit_can_be_set_to_zero_and_rejects_bad_values(self):
        result = fairness_engine.select_fair_appliances(
            1, [appliance("A1", "H1", 1)], [household("H1")], [], 1,
            monthly_limit=0, now=NOW,
        )
        self.assertEqual(result["commands"], [])
        with self.assertRaises(ValueError):
            fairness_engine.rank_households_for_fairness([household("H1")], [], -1, now=NOW)

    def test_sample_registry_starts_without_history(self):
        homes, appliances = make_demo_data()
        report = fairness_engine.household_fairness_report(homes, [], now=NOW)
        self.assertTrue(all(row["total_interruptions"] == 0 for row in report))
        self.assertEqual(len(homes), 100)
        self.assertEqual(sum(home["smart_plug_available"] for home in homes), 60)
        self.assertEqual(sum(not home["smart_plug_available"] for home in homes), 40)
        self.assertEqual(len(appliances), 200)


if __name__ == "__main__":
    unittest.main()
