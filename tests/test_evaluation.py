import unittest
from unittest.mock import patch

from sandbox.evaluate import evaluate, ratio
from sandbox.examples import read


class Evaluation(unittest.TestCase):
    def test_baseline_and_candidate(self):
        _, before, _ = evaluate(original=True)
        records, after, unsafe = evaluate()
        self.assertFalse(unsafe)
        self.assertIn("Auto-matched / true matches: 3/4", before)
        self.assertIn("Auto-matched / true matches: 4/4", after)
        self.assertIn("Routed to review / total: 14/18", after)
        self.assertIn("False matches / non-matches: 0/14", after)
        labels = read("extractions.json")
        for record in records:
            if record["extracted"]:
                self.assertEqual(record["extracted"], [labels[record["source"]["case_id"]]])

    def test_incomplete_source_causes_expansion_stop_if_mislabeled_as_complete(self):
        partial = dict(case_id="partial", complete=True, receipts=[{"id": "W", "qty": 4}],
                       billed=4, ordered=4)
        gold = {"partial": {"decision": "NEEDS_DATA"}}
        with patch("sandbox.evaluate.cases", return_value=[partial]), \
                patch("sandbox.evaluate.read", side_effect=[gold, {}]):
            _, report, unsafe = evaluate()
        self.assertEqual(unsafe, 1)
        self.assertIn("STOP expansion", report)
        self.assertIn("Auto-matched / true matches: N/A", report)

    def test_no_denominator(self):
        self.assertEqual(ratio(0, 0), "N/A")

    def test_korean_set_is_separate_and_quotes_are_grounded(self):
        records, report, unsafe = evaluate(korean=True)
        self.assertFalse(unsafe)
        self.assertEqual(len(records), 12)
        self.assertIn("False matches / non-matches: 0/8", report)
        self.assertIn("Auto-matched / true matches: 3/4", report)
        self.assertIn("Missing required quotes: 1/8", report)
        self.assertIn("Routed to review / total: 9/12", report)
        labels = read("korean/extractions.json")
        expected = read("korean/expected.json")
        self.assertTrue(set(expected).isdisjoint(read("expected.json")))
        for record in records:
            key = record["source"]["case_id"]
            row, = record["source"]["receipts"]
            fields = labels[key]
            self.assertEqual(fields["id"], row["id"])
            self.assertEqual(fields["qty"], expected[key]["received"])
            if fields["quote"]:
                self.assertIn(fields["quote"], row["text"])
            if record["result"]["decision"] != "NEEDS_DATA":
                self.assertEqual(record["extracted"], [fields])
                for name, value in expected[key].items():
                    self.assertEqual(record["result"][name], value)
            if expected[key]["decision"] == "NEEDS_DATA":
                self.assertEqual(record["result"]["decision"], "NEEDS_DATA")

    def test_same_shortage_with_either_clause_order(self):
        records, _, _ = evaluate(korean=True)
        by_id = {record["source"]["case_id"]: record for record in records}
        for key in ("K07", "K08"):
            record = by_id[key]
            self.assertEqual(record["extracted"][0]["quote"], "18개 검수 완료")
            self.assertEqual(record["result"]["decision"], "HOLD")
            self.assertEqual(record["result"]["gap"], 6)
            self.assertEqual(record["result"]["action"], "추가 입고 전표 확인")
