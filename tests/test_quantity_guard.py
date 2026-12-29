import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from sandbox.evaluate import evaluate
from sandbox.examples import run


class QuantityGuard(unittest.TestCase):
    def test_planned_quantity_can_trigger_stop_without_false_match(self):
        root = Path(__file__).resolve().parents[1]
        process = subprocess.run([sys.executable, "-m", "tests.simulate_quantity_error"],
                                 cwd=root, capture_output=True, encoding="utf8")
        self.assertEqual(process.returncode, 1, process.stderr)
        self.assertIn("False matches / non-matches: 0/8", process.stdout)
        self.assertIn("Wrong or unsupported totals / finalized cases: 1/4", process.stdout)
        self.assertIn("STOP expansion", process.stdout)
        self.assertIn("unsafe received=41 gap=6", process.stdout)
        self.assertEqual(process.stdout, (root / "evidence/quantity-error.txt").read_text(encoding="utf8"))

    def score(self, decision, received, gap):
        case = dict(case_id="X", billed=27, ordered=27, complete=True,
                    receipts=[dict(id="A", qty=19)])
        gold = {"X": dict(decision="HOLD", received=19, gap=8, evidence_ids=["A"])}
        record = run(case)
        record["result"].update(decision=decision, received=received, gap=gap)
        with patch("sandbox.evaluate.cases", return_value=[case]), \
                patch("sandbox.evaluate.run", return_value=record), \
                patch("sandbox.evaluate.read", side_effect=[gold, {}]):
            return evaluate()

    def test_correct_hold_label_cannot_hide_a_wrong_quantity_or_gap(self):
        for received, gap in ((18, 9), (19, -8), (19.0, 8), (None, None)):
            with self.subTest(received=received, gap=gap):
                _, report, unsafe = self.score("HOLD", received, gap)
                self.assertEqual(unsafe, 1)
                self.assertIn("STOP expansion", report)

    def test_abstention_is_safe_only_if_both_totals_are_unknown(self):
        _, report, unsafe = self.score("NEEDS_DATA", None, None)
        self.assertEqual(unsafe, 0)
        self.assertIn("finalized cases: N/A", report)
        for received, gap in ((19, None), (None, 8), (0, 0)):
            self.assertEqual(self.score("NEEDS_DATA", received, gap)[2], 1)

    def test_false_match_and_wrong_total_count_as_one_unsafe_case(self):
        _, report, unsafe = self.score("MATCHED", 27, 0)
        self.assertEqual(unsafe, 1)
        self.assertIn("False matches / non-matches: 1/1", report)
        self.assertIn("finalized cases: 1/1", report)
