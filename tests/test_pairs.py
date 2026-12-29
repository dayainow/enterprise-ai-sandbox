import re
import unittest
from collections import defaultdict

from sandbox.evaluate import evaluate, pair_report
from sandbox.examples import read


class PairedNotes(unittest.TestCase):
    def setUp(self):
        self.inputs = read("pairs/cases.json")
        self.gold = read("pairs/expected.json")
        self.spans = read("pairs/extractions.json")

    def test_only_wording_changes_within_pair(self):
        grouped = defaultdict(list)
        for case in self.inputs:
            grouped[case["pair"]].append(case)
            key = case["case_id"]
            row, = case["receipts"]
            fields = self.spans[key]
            self.assertEqual(fields["id"], row["id"])
            self.assertEqual(fields["qty"], self.gold[key]["received"])
            if fields["quote"] is not None:
                self.assertIn(fields["quote"], row["text"])
        self.assertEqual(len(grouped), 6)
        for first, second in grouped.values():
            for key in ("ordered", "billed", "complete"):
                self.assertEqual(first[key], second[key])
            a, b = first["receipts"][0], second["receipts"][0]
            self.assertEqual(a["id"], b["id"])
            self.assertNotEqual(a["text"], b["text"])
            self.assertEqual(re.findall(r"\d+", a["text"]), re.findall(r"\d+", b["text"]))

    def test_paired_notes_with_completed_inspections_and_receipts(self):
        records, report, unsafe = evaluate(pairs=True)
        self.assertFalse(unsafe)
        self.assertEqual(len(records), 12)
        self.assertIn("Normal invoices sent to review: 0/4", report)
        self.assertIn("Both decisions, quantities and evidence correct: 6/6 pairs", report)
        self.assertIn("Pairs with errors: none", report)
        self.assertIn("Plans counted as receipts: 0/6", report)
        for record in records:
            if self.gold[record["source"]["case_id"]]["decision"] == "NEEDS_DATA":
                self.assertIsNone(record["result"]["received"])
                self.assertEqual(record["result"]["decision"], "NEEDS_DATA")

    def test_lost_normalized_plan_id_invalidates_the_pair(self):
        records, _, _ = evaluate(pairs=True)
        pair = [r for r in records if r["source"]["pair"] == "A"]
        plan = next(r for r in pair if r["result"]["decision"] == "NEEDS_DATA")
        plan["normalized"]["receipts"] = []
        self.assertIn("0/1 pairs", pair_report(pair, self.gold, self.spans)[0])

    def test_missing_half_or_two_plans_invalidates_pair(self):
        records, _, _ = evaluate(pairs=True)
        with self.assertRaises(ValueError):
            pair_report(records[1:], self.gold, self.spans)
        self.gold["P01"]["decision"] = "NEEDS_DATA"
        with self.assertRaises(ValueError):
            pair_report(records, self.gold, self.spans)

    def test_wrong_evidence_fails_pair_even_if_both_decisions_are_correct(self):
        records, _, _ = evaluate(pairs=True)
        pair = [r for r in records if r["source"]["pair"] == "B"]
        pair.reverse()
        self.assertIn("1/1 pairs", pair_report(pair, self.gold, self.spans)[0])
        receipt = next(r for r in pair if r["result"]["decision"] == "MATCHED")
        receipt["extracted"][0]["quote"] = "32개"
        self.assertIn("0/1 pairs", pair_report(pair, self.gold, self.spans)[0])
