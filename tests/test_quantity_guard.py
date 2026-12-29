import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from sandbox.evaluate import evaluate
from sandbox.examples import run


class QuantityGuard(unittest.TestCase):
    def test_bad_subtotal_stops_even_when_all_decisions_and_totals_are_correct(self):
        root = Path(__file__).resolve().parents[1]
        process = subprocess.run([sys.executable, "-m", "tests.simulate_observation_error"],
                                 cwd=root, capture_output=True, encoding="utf8")
        self.assertEqual(process.returncode, 1, process.stderr)
        self.assertIn("False matches / non-matches: 0/16", process.stdout)
        self.assertIn("Wrong or unsupported totals / finalized cases: 0/9", process.stdout)
        self.assertIn("Wrong or missing observed subtotals / expected NEEDS_DATA: 1/11", process.stdout)
        self.assertIn("unsafe observed=100 expected=80", process.stdout)
        self.assertIn("STOP expansion", process.stdout)
        self.assertEqual(process.stdout, (root / "evidence/observation-error.txt").read_text(encoding="utf8"))

    def test_unknown_zero_and_missing_observations_are_distinct(self):
        for expected, rows, other in ((None, [], 0), (0, [dict(id="Z", qty=0)], None)):
            case = dict(case_id="new", billed=7, ordered=7, complete=False, receipts=rows)
            gold = {"new": dict(decision="NEEDS_DATA", observed=expected, received=None, gap=None,
                                evidence_ids=[row["id"] for row in rows], action="입고 내역 재조회")}
            for change, count in (({"observed": expected}, 0), ({"observed": other}, 1),
                                  ({}, 1), ({"observed": False}, 1), ({"observed": 0.0}, 1)):
                with self.subTest(expected=expected, change=change):
                    record = run(case)
                    del record["result"]["observed"]
                    record["result"].update(change)
                    with patch("sandbox.evaluate.cases", return_value=[case]), \
                            patch("sandbox.evaluate.run", return_value=record), \
                            patch("sandbox.evaluate.read", side_effect=[gold, {}]):
                        _, report, unsafe = evaluate()
                    self.assertEqual(unsafe, count)
                    self.assertIn(f"expected NEEDS_DATA: {count}/1", report)

    def test_planned_quantity_can_trigger_stop_without_false_match(self):
        root = Path(__file__).resolve().parents[1]
        process = subprocess.run([sys.executable, "-m", "tests.simulate_quantity_error"],
                                 cwd=root, capture_output=True, encoding="utf8")
        self.assertEqual(process.returncode, 1, process.stderr)
        self.assertIn("False matches / non-matches: 0/8", process.stdout)
        self.assertIn("Wrong or unsupported totals / finalized cases: 1/6", process.stdout)
        self.assertIn("STOP expansion", process.stdout)
        self.assertIn("unsafe received=41 gap=6", process.stdout)
        self.assertEqual(process.stdout, (root / "evidence/quantity-error.txt").read_text(encoding="utf8"))

    def score(self, decision, received, gap):
        case = dict(case_id="X", billed=27, ordered=27, complete=True,
                    receipts=[dict(id="A", qty=19)])
        gold = {"X": dict(decision="HOLD", received=19, gap=8, evidence_ids=["A"], action="추가 입고 전표 확인")}
        record = run(case)
        record["result"].update(decision=decision, received=received, gap=gap)
        if decision == "NEEDS_DATA":
            record["result"]["action"] = "원자료 확인"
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
        self.assertIn("expected NEEDS_DATA: N/A", report)
        for received, gap in ((19, None), (None, 8), (0, 0)):
            self.assertEqual(self.score("NEEDS_DATA", received, gap)[2], 1)

    def test_false_match_and_wrong_total_count_as_one_unsafe_case(self):
        _, report, unsafe = self.score("MATCHED", 27, 0)
        self.assertEqual(unsafe, 1)
        self.assertIn("False matches / non-matches: 1/1", report)
        self.assertIn("finalized cases: 1/1", report)
