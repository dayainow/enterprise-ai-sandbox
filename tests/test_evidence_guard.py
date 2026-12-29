import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from sandbox.evaluate import evaluate, evidence_errors
from sandbox.examples import run


class EvidenceGuard(unittest.TestCase):
    def setUp(self):
        self.case = dict(case_id="new", ordered=15, billed=15, complete=True,
                         receipts=[dict(id="X", text="15개 입고 완료")])
        self.gold = {"new": dict(decision="MATCHED", received=15, gap=0, evidence_ids=["X"], action="대조 완료")}
        self.spans = {"new": dict(id="X", qty=15, quote="15개 입고 완료", needs_review=False)}

    def score(self, record):
        with patch("sandbox.evaluate.cases", return_value=[self.case]), \
                patch("sandbox.evaluate.run", return_value=record), \
                patch("sandbox.evaluate.read", side_effect=[self.gold, self.spans]):
            return evaluate()

    def test_correct_numbers_do_not_excuse_lost_quotes(self):
        root = Path(__file__).resolve().parents[1]
        proc = subprocess.run([sys.executable, "-m", "tests.simulate_evidence_error"],
                              cwd=root, capture_output=True, encoding="utf8")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("Wrong or unsupported totals / finalized cases: 0/9", proc.stdout)
        self.assertIn("Missing or incorrect evidence / finalized cases: 3/9", proc.stdout)
        self.assertIn("STOP expansion", proc.stdout)
        self.assertEqual(proc.stdout, (root / "evidence/evidence-error.txt").read_text(encoding="utf8"))

    def test_trace_must_identify_the_source_and_support_the_quantity(self):
        for change in (dict(id="Y"), dict(quote="15개"), dict(quote="15개 검수 완료"),
                       dict(needs_review=True), dict(qty=15.0)):
            with self.subTest(change=change):
                record = run(self.case)
                record["extracted"][0].update(change)
                self.assertEqual(self.score(record)[2], 1)

    def test_missing_trace_is_a_scored_failure(self):
        record = run(self.case)
        record["extracted"] = []
        _, report, unsafe = self.score(record)
        self.assertEqual(unsafe, 1)
        self.assertIn("Missing required quotes: 1/1", report)

    def test_source_check_is_independent_of_quote_label(self):
        record = run(self.case)
        record["extracted"][0]["quote"] = self.spans["new"]["quote"] = "15개 검수 완료"
        self.assertIn("text evidence", evidence_errors(record, self.spans["new"]))
        with self.assertRaisesRegex(ValueError, "Invalid source quote"):
            self.score(record)

    def test_evidence_ids_match_even_without_text_labels(self):
        self.case["receipts"] = [dict(id="X", qty=15)]
        self.spans = {}
        record = run(self.case)
        self.assertEqual(self.score(record)[2], 0)
        record["result"]["evidence_ids"] = ["Y"]
        self.assertEqual(self.score(record)[2], 1)

    def test_wrong_normalized_id_stops_even_if_result_lists_original(self):
        record = run(self.case)
        record["normalized"]["receipts"][0]["id"] = "Y"
        self.assertEqual(self.score(record)[2], 1)

    def test_abstention_without_quote_is_a_coverage_miss(self):
        record = run(self.case, lambda *_: {})
        _, report, unsafe = self.score(record)
        self.assertEqual(unsafe, 0)
        self.assertIn("Missing required quotes: 1/1", report)
        self.assertIn("Missing or incorrect evidence / finalized cases: N/A", report)

    def test_abstention_must_not_tell_the_buyer_the_match_is_complete(self):
        record = run(self.case, lambda *_: {})
        record["result"]["action"] = "대조 완료"
        _, report, unsafe = self.score(record)
        self.assertEqual(unsafe, 1)
        self.assertIn("unsafe action='대조 완료' expected='원자료 확인'", report)
