import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from database import db_manager as db
from modules import marketplace_engine


class MarketplaceEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "marketplace_test.db"
        db.initialize_database(self.path)
        db.register_marketplace_neighborhood("SELLER", "Solar North", 200, db_path=self.path)
        db.register_marketplace_neighborhood("BUYER", "South Block", 200, db_path=self.path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def offer(self, quantity=200, price=3, offer_id="O1", neighborhood="SELLER"):
        return db.create_marketplace_offer(neighborhood, quantity, price, offer_id=offer_id, db_path=self.path)

    def request(self, quantity=150, price=4, request_id="R1", neighborhood="BUYER"):
        return db.create_marketplace_request(neighborhood, quantity, price, request_id=request_id, db_path=self.path)

    def test_valid_neighborhood_offer_and_request_are_saved(self):
        self.offer()
        self.request()
        self.assertEqual(len(db.fetch_marketplace_offers(active_only=True, db_path=self.path)), 1)
        self.assertEqual(len(db.fetch_marketplace_requests(active_only=True, db_path=self.path)), 1)

    def test_missing_neighborhood_and_empty_neighborhood_name_are_rejected(self):
        with self.assertRaises(db.DatabaseValidationError):
            db.create_marketplace_offer("MISSING", 10, 1, db_path=self.path)
        with self.assertRaises(db.DatabaseValidationError):
            db.register_marketplace_neighborhood("", "", 0, db_path=self.path)

    def test_nonpositive_energy_and_negative_prices_are_rejected(self):
        with self.assertRaises(db.DatabaseValidationError):
            self.offer(quantity=0)
        with self.assertRaises(db.DatabaseValidationError):
            self.offer(price=-0.01)
        with self.assertRaises(db.DatabaseValidationError):
            self.request(quantity=0)
        with self.assertRaises(db.DatabaseValidationError):
            self.request(price=-0.01)

    def test_offer_cannot_exceed_declared_surplus_or_be_duplicated(self):
        self.offer(quantity=150)
        with self.assertRaises(db.DatabaseValidationError):
            self.offer(quantity=51, offer_id="O2")
        self.offer(quantity=50, offer_id="O2")

    def test_matches_eligible_offer_at_its_own_price(self):
        self.offer(quantity=200, price=3)
        self.request(quantity=150, price=3)
        matches = marketplace_engine.run_marketplace_matching(db_path=self.path)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["matched_energy_kwh"], 150)
        self.assertEqual(matches[0]["agreed_price_per_kwh"], 3)
        self.assertEqual(matches[0]["estimated_transaction_value"], 450)
        self.assertEqual(matches[0]["transaction_status"], "simulated")

    def test_offer_above_request_maximum_price_does_not_match(self):
        self.offer(quantity=100, price=5)
        self.request(quantity=100, price=4)
        self.assertEqual(marketplace_engine.run_marketplace_matching(db_path=self.path), [])
        self.assertEqual(db.fetch_marketplace_transactions(db_path=self.path), [])

    def test_partial_match_updates_remaining_offer_and_fulfills_request(self):
        self.offer(quantity=200, price=2)
        self.request(quantity=150, price=3)
        marketplace_engine.run_marketplace_matching(db_path=self.path)
        offer, = db.fetch_marketplace_offers(db_path=self.path)
        request, = db.fetch_marketplace_requests(db_path=self.path)
        self.assertEqual(offer["remaining_energy_kwh"], 50)
        self.assertEqual(offer["offer_status"], "active")
        self.assertEqual(request["remaining_energy_kwh"], 0)
        self.assertEqual(request["request_status"], "completed")

    def test_fully_matched_offer_is_completed(self):
        self.offer(quantity=100, price=2)
        self.request(quantity=100, price=3)
        marketplace_engine.run_marketplace_matching(db_path=self.path)
        self.assertEqual(db.fetch_marketplace_offers(db_path=self.path)[0]["offer_status"], "completed")

    def test_fully_matched_request_is_completed(self):
        self.offer(quantity=100, price=2)
        self.request(quantity=50, price=3)
        marketplace_engine.run_marketplace_matching(db_path=self.path)
        self.assertEqual(db.fetch_marketplace_requests(db_path=self.path)[0]["request_status"], "completed")

    def test_cancelled_offers_and_requests_are_never_matched(self):
        offer = self.offer(100, 2)
        request = self.request(100, 3)
        db.cancel_marketplace_offer(offer["offer_id"], db_path=self.path)
        self.assertEqual(marketplace_engine.run_marketplace_matching(db_path=self.path), [])
        offer2 = self.offer(100, 2, "O2")
        db.cancel_marketplace_request(request["request_id"], db_path=self.path)
        self.request(100, 3, "R2")
        matches = marketplace_engine.run_marketplace_matching(db_path=self.path)
        self.assertEqual([row["offer_id"] for row in matches], [offer2["offer_id"]])
        self.assertEqual([row["request_id"] for row in matches], ["R2"])

    def test_repeated_matching_does_not_duplicate_completed_pair(self):
        self.offer(50, 2)
        self.request(50, 3)
        first = marketplace_engine.run_marketplace_matching(db_path=self.path)
        second = marketplace_engine.run_marketplace_matching(db_path=self.path)
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(len(db.fetch_marketplace_transactions(db_path=self.path)), 1)

    def test_matched_surplus_remains_committed_after_partial_match_and_cancel(self):
        offer = self.offer(200, 2)
        self.request(150, 3)
        marketplace_engine.run_marketplace_matching(db_path=self.path)
        with self.assertRaises(db.DatabaseValidationError):
            self.offer(51, 2, "O2")
        db.cancel_marketplace_offer(offer["offer_id"], db_path=self.path)
        self.offer(50, 2, "O2")

    def test_lowest_price_offer_is_selected_first(self):
        self.offer(50, 3, "O1")
        self.offer(50, 1, "O2")
        self.request(50, 5)
        matches = marketplace_engine.run_marketplace_matching(db_path=self.path)
        self.assertEqual(matches[0]["offer_id"], "O2")
        self.assertEqual(matches[0]["agreed_price_per_kwh"], 1)

    def test_summary_uses_database_totals_and_simulated_transactions(self):
        self.offer(200, 2)
        self.request(150, 3)
        marketplace_engine.run_marketplace_matching(db_path=self.path)
        summary = marketplace_engine.get_marketplace_overview(db_path=self.path)
        self.assertEqual(summary["matched_energy_kwh"], 150)
        self.assertEqual(summary["estimated_transaction_value"], 300)
        self.assertEqual(summary["surplus_offered_kwh"], 50)
        self.assertEqual(summary["energy_requested_kwh"], 0)

    def test_marketplace_records_survive_database_reinitialization(self):
        self.offer(100, 2)
        self.request(80, 3)
        marketplace_engine.run_marketplace_matching(db_path=self.path)
        db.initialize_database(self.path)
        self.assertEqual(len(db.fetch_marketplace_transactions(db_path=self.path)), 1)

    def test_concurrent_matching_cannot_oversell_an_offer(self):
        self.offer(200, 2)
        for index in range(5):
            self.request(100, 3, request_id=f"R{index}")
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(
                lambda _: marketplace_engine.run_marketplace_matching(db_path=self.path), range(2),
            ))
        transactions = db.fetch_marketplace_transactions(db_path=self.path)
        matched = sum(row["matched_energy_kwh"] for row in transactions)
        self.assertEqual(matched, 200)
        self.assertLessEqual(matched, 200)
        self.assertEqual(sum(len(rows) for rows in results), len(transactions))

    def test_phase_seven_marketplace_scenario_matches_150_kwh_for_600(self):
        self.offer(200, 4)
        request = self.request(150, 5)
        matches = marketplace_engine.run_marketplace_matching(db_path=self.path)
        offer_row, = db.fetch_marketplace_offers(db_path=self.path)
        request_row = next(row for row in db.fetch_marketplace_requests(db_path=self.path)
                           if row["request_id"] == request["request_id"])
        self.assertEqual(matches[0]["matched_energy_kwh"], 150)
        self.assertEqual(offer_row["remaining_energy_kwh"], 50)
        self.assertEqual(request_row["remaining_energy_kwh"], 0)
        self.assertEqual(matches[0]["estimated_transaction_value"], 600)


if __name__ == "__main__":
    unittest.main()
