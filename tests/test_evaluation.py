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
