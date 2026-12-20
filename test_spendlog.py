"""Tests for spendlog — run: python -m unittest -v"""
import json
import math
import os
import tempfile
import unittest
from unittest import mock

import spendlog


class TestAddExpense(unittest.TestCase):
    def setUp(self):
        self.data = {"expenses": [], "budgets": {}}

    def test_adds_entry(self):
        entry = spendlog.add_expense(self.data, 4.5, "Coffee", "oat latte", "2026-11-16")
        self.assertEqual(entry, {"date": "2026-11-16", "amount": 4.5,
                                 "category": "coffee", "note": "oat latte"})
        self.assertEqual(len(self.data["expenses"]), 1)

    def test_category_is_normalised(self):
        entry = spendlog.add_expense(self.data, 10, "  Groceries ", "", "2026-11-16")
        self.assertEqual(entry["category"], "groceries")

    def test_rejects_non_positive_amount(self):
        for bad in (0, -3.5):
            with self.assertRaises(ValueError):
                spendlog.add_expense(self.data, bad, "food", "", "2026-11-16")


    def test_rejects_nan_and_inf_amounts(self):
        # float("nan")/float("inf") slip past a plain `amount <= 0` check
        # and would be written into the JSON file as invalid NaN/Infinity.
        for bad in (math.nan, math.inf, -math.inf):
            with self.assertRaises(ValueError):
                spendlog.add_expense(self.data, bad, "food", "", "2026-11-16")
        self.assertEqual(self.data["expenses"], [])

    def test_rejects_non_iso_date_formats_that_vanish_from_totals(self):
        # fromisoformat accepts these, but stored verbatim they never
        # match a YYYY-MM prefix, so month totals would miss the expense.
        for bad_date in ("20261116", "2026-W46-1", "2026-11-16T00:00"):
            with self.assertRaises(ValueError):
                spendlog.add_expense(self.data, 5, "food", "", bad_date)
        self.assertEqual(self.data["expenses"], [])

    def test_rejects_empty_category_and_bad_date(self):
        with self.assertRaises(ValueError):
            spendlog.add_expense(self.data, 5, "   ", "", "2026-11-16")
        for bad_date in ("2026-13-01", "16.11.2026", "yesterday"):
            with self.assertRaises(ValueError):
                spendlog.add_expense(self.data, 5, "food", "", bad_date)


class TestMonthTotals(unittest.TestCase):
    def setUp(self):
        self.data = {"expenses": [
            {"date": "2026-11-02", "amount": 4.5, "category": "coffee", "note": ""},
            {"date": "2026-11-15", "amount": 12.0, "category": "food", "note": ""},
            {"date": "2026-11-16", "amount": 3.0, "category": "coffee", "note": ""},
            {"date": "2026-10-30", "amount": 99.0, "category": "food", "note": ""},
        ], "budgets": {}}

    def test_totals_only_that_month(self):
        self.assertEqual(spendlog.month_totals(self.data, "2026-11"),
                         {"coffee": 7.5, "food": 12.0})

    def test_rejects_loose_or_impossible_months(self):
        # "2026-1" as a prefix matches Oct-Dec but not January, and
        # "2026-13" silently totals nothing; neither may look like data.
        for bad_month in ("2026-1", "2026-13", "2026-00", "garbage", "2026-11-16", ""):
            with self.assertRaises(ValueError):
                spendlog.month_totals(self.data, bad_month)

    def test_empty_month(self):
        self.assertEqual(spendlog.month_totals(self.data, "2026-09"), {})


class TestBudgets(unittest.TestCase):
    def test_remaining_and_over(self):
        data = {"expenses": [
            {"date": "2026-11-05", "amount": 120.0, "category": "food", "note": ""},
            {"date": "2026-11-06", "amount": 95.0, "category": "food", "note": ""},
        ], "budgets": {"food": 200.0, "coffee": 30.0}}
        rows = spendlog.budget_status(data, "2026-11")
        by_cat = {r["category"]: r for r in rows}
        self.assertEqual(by_cat["food"]["spent"], 215.0)
        self.assertEqual(by_cat["food"]["remaining"], -15.0)
        self.assertEqual(by_cat["coffee"]["spent"], 0.0)
        self.assertEqual(by_cat["coffee"]["remaining"], 30.0)


class TestPersistence(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "spendlog.json")
            data = spendlog.load(path)
            spendlog.add_expense(data, 5, "food", "snack", "2026-11-16")
            spendlog.save(path, data)
            again = spendlog.load(path)
            self.assertEqual(len(again["expenses"]), 1)
            self.assertEqual(again["expenses"][0]["amount"], 5)
            self.assertTrue(os.path.exists(path))
            with open(path, encoding="utf-8") as f:
                json.load(f)  # valid JSON

    def test_corrupt_file_is_a_clean_error_and_left_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{oops")
            with self.assertRaises(ValueError):
                spendlog.load(path)
            os.environ["SPENDLOG_FILE"] = path
            try:
                # No traceback, and add must not overwrite the corrupt file.
                self.assertEqual(spendlog.main(["list"]), 2)
                self.assertEqual(spendlog.main(["add", "5", "food"]), 2)
            finally:
                del os.environ["SPENDLOG_FILE"]
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "{oops")

    def test_wrong_shape_is_rejected_not_a_traceback(self):
        bad_payloads = [
            "[]",
            '{"expenses": {}}',
            '{"expenses": [{"date": "2026-11-01", "category": "food"}]}',
            '{"expenses": [{"date": "2026-11-01", "amount": "5", "category": "food"}]}',
            '{"expenses": [{"date": "20261101", "amount": 5, "category": "food"}]}',
            '{"expenses": [{"date": "2026-11-01", "amount": NaN, "category": "food"}]}',
            '{"budgets": {"food": "200"}}',
            '{"expenses": [{"date": "2026-11-01", "amount": -5, "category": "food"}]}',
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.json")
            for payload in bad_payloads:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(payload)
                with self.assertRaises(ValueError, msg=payload):
                    spendlog.load(path)

    def test_hand_edited_entry_is_normalised(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"expenses": [{"date": "2026-11-01", "amount": 5,'
                        ' "category": " Food "}], "budgets": {"food": 200}}')
            data = spendlog.load(path)
            self.assertEqual(data["expenses"][0]["category"], "food")
            self.assertEqual(data["expenses"][0]["note"], "")
            self.assertEqual(spendlog.budget_status(data, "2026-11")[0]["spent"], 5)

    def test_save_is_atomic_and_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.json")
            spendlog.save(path, {"expenses": [], "budgets": {}})
            self.assertFalse(os.path.exists(path + ".tmp"))
            # A crash while writing must keep the previous file intact.
            with mock.patch.object(spendlog.json, "dump", side_effect=RuntimeError("boom")):
                with self.assertRaises(RuntimeError):
                    spendlog.save(path, {"expenses": [{"x": 1}], "budgets": {}})
            self.assertEqual(spendlog.load(path), {"expenses": [], "budgets": {}})
            self.assertFalse(os.path.exists(path + ".tmp"))


class TestCLI(unittest.TestCase):
    def test_add_then_month_via_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["SPENDLOG_FILE"] = os.path.join(tmp, "s.json")
            try:
                self.assertEqual(spendlog.main(["add", "4.50", "coffee", "latte"]), 0)
                self.assertEqual(spendlog.main(["budget", "coffee", "30"]), 0)
                self.assertEqual(spendlog.main(["month"]), 0)
                data = spendlog.load(os.environ["SPENDLOG_FILE"])
                self.assertEqual(len(data["expenses"]), 1)
                self.assertEqual(data["budgets"]["coffee"], 30.0)
            finally:
                del os.environ["SPENDLOG_FILE"]

    def test_month_and_list_reject_bad_month(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["SPENDLOG_FILE"] = os.path.join(tmp, "s.json")
            try:
                self.assertEqual(spendlog.main(["month", "2026-1"]), 2)
                self.assertEqual(spendlog.main(["month", "2026-13"]), 2)
                self.assertEqual(spendlog.main(["list", "--month", "2026-1"]), 2)
                self.assertEqual(spendlog.main(["month", "2026-11"]), 0)
            finally:
                del os.environ["SPENDLOG_FILE"]

    def test_add_rejects_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["SPENDLOG_FILE"] = os.path.join(tmp, "s.json")
            try:
                self.assertEqual(spendlog.main(["add", "0", "food"]), 2)
            finally:
                del os.environ["SPENDLOG_FILE"]


if __name__ == "__main__":
    unittest.main()
