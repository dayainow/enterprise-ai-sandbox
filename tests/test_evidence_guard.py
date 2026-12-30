import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from sandbox.evaluate import evaluate, evidence_errors, validate_labels
from sandbox.examples import run
from sandbox.extraction import unknown
from tests.simulate_evidence_error import lose_partial_ids
from tests.simulate_quote_error import drill, fixtures, swap_quotes
from tests.simulate_receipt_error import swap_interrupted, swap_quantities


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
        self.assertIn("Missing or incorrect receipt IDs / unfinalized cases: 1/11", proc.stdout)
        self.assertIn("incomplete_query | unsupported: receipt IDs", proc.stdout)
        self.assertIn("STOP expansion", proc.stdout)
        self.assertEqual(proc.stdout, (root / "evidence/evidence-error.txt").read_text(encoding="utf8"))

    def test_loss_of_one_timeout_id_alone_stops_expansion(self):
        with patch("sandbox.examples.match", lose_partial_ids):
            _, report, unsafe = evaluate()
        self.assertEqual(unsafe, 1)
        self.assertIn("STOP expansion", report)
        self.assertIn("Missing or incorrect evidence / finalized cases: 0/9", report)
        self.assertIn("Missing or incorrect receipt IDs / unfinalized cases: 1/11", report)
        self.assertIn("Wrong or missing observed subtotals / expected NEEDS_DATA: 0/11", report)

    def test_timeout_must_retain_ids_even_with_correct_observation_and_action(self):
        self.case.update(complete=False, receipts=[dict(id="X", qty=7)])
        self.spans = {}
        self.gold["new"].update(decision="NEEDS_DATA", observed=7, received=None, gap=None,
                                action="입고 내역 재조회")
        for ids in (None, [], ["Y"], ["X", "X"]):
            with self.subTest(ids=ids):
                record = run(self.case)
                if ids is None:
                    del record["result"]["evidence_ids"]
                else:
                    record["result"]["evidence_ids"] = ids
                _, report, unsafe = self.score(record)
                self.assertEqual(unsafe, 1)
                self.assertIn("STOP expansion", report)
                self.assertIn("Missing or incorrect receipt IDs / unfinalized cases: 1/1", report)
                self.assertIn("Wrong or missing observed subtotals / expected NEEDS_DATA: 0/1", report)
                self.assertIn("Missing or incorrect evidence / finalized cases: N/A", report)

    def test_review_keeps_the_disputed_receipt_even_when_all_ids_are_listed(self):
        self.case.update(receipts=[dict(id="X", qty=7), dict(id="X", qty=8)])
        self.spans = {}
        self.gold["new"].update(decision="NEEDS_DATA", observed=None, received=None, gap=None,
                                action="원자료 확인", conflict_ids=["X"])
        record = run(self.case)
        self.assertEqual(self.score(record)[2], 0)
        del record["result"]["conflict_ids"]
        self.assertEqual(self.score(record)[2], 1)

    def test_abstention_does_not_excuse_changed_normalized_id(self):
        record = run(self.case, lambda *_: {})
        record["normalized"]["receipts"][0]["id"] = "Y"
        self.assertEqual(self.score(record)[2], 1)

    def test_quote_without_source_cannot_be_labeled_as_a_confirmed_receipt(self):
        self.case["receipts"] = [dict(self.spans["new"])]
        record = run(self.case)
        with self.assertRaisesRegex(ValueError, "Invalid source quote"):
            self.score(record)
        self.spans["new"].update(needs_review=True, quote=None, qty=None)
        self.gold["new"].update(decision="NEEDS_DATA", observed=None, received=None,
                                gap=None, action="원자료 확인")
        self.assertEqual(self.score(record)[2], 0)

    def test_swap_preserves_the_total_but_must_not_rewrite_the_source(self):
        self.case["receipts"] = [dict(id="X", qty=4), dict(id="Y", qty=11)]
        self.spans = {}
        self.gold["new"]["evidence_ids"] = ["X", "Y"]
        with patch("sandbox.examples.normalize", swap_quantities):
            record = run(self.case)
        self.assertEqual(record["result"]["decision"], "MATCHED")
        self.assertEqual(record["result"]["received"], 15)
        self.assertEqual(record["normalized"]["receipts"][0]["qty"], 11)
        self.assertEqual(record["source"]["receipts"][0]["qty"], 4)
        _, report, unsafe = self.score(record)
        self.assertEqual(unsafe, 1)
        self.assertIn("unsupported: receipt quantities", report)
        self.assertIn("STOP expansion", report)

    def test_timeout_swap_alone_stops_expansion_without_a_subtotal_error(self):
        controls, _, _ = evaluate()
        with patch("sandbox.examples.normalize", swap_interrupted):
            records, report, unsafe = evaluate()
        self.assertEqual([r["result"] for r in records], [r["result"] for r in controls])
        self.assertEqual(unsafe, 1)
        self.assertIn("Missing or incorrect evidence / finalized cases: 0/9", report)
        self.assertIn("Missing or incorrect evidence / unfinalized cases: 1/11", report)
        self.assertIn("Missing or incorrect receipt IDs / unfinalized cases: 0/11", report)
        self.assertIn("Wrong or missing observed subtotals / expected NEEDS_DATA: 0/11", report)
        self.assertIn("conflicting_query_status,incomplete_query | unsupported: receipt quantities", report)
        self.assertIn("STOP expansion", report)

    def test_timeout_preserves_repetitions_and_quantity_types_before_deduplication(self):
        self.case.update(complete=False, receipts=[dict(id="X", qty=1), dict(id="X", qty=1),
                                                   dict(id="Y", qty=0)])
        self.spans = {}
        self.gold["new"].update(decision="NEEDS_DATA", observed=1, received=None, gap=None,
                                evidence_ids=["X", "Y"], action="입고 내역 재조회")
        record = run(self.case)
        rows = record["normalized"]["receipts"]
        rows.reverse()
        self.assertEqual(self.score(record)[2], 0)
        for value in (False, None, 0.0, [], "0"):
            with self.subTest(qty=value):
                rows[0]["qty"] = value
                self.assertEqual(self.score(record)[2], 1)
        rows[0]["qty"] = 0
        rows.pop()
        self.assertEqual(self.score(record)[2], 1)

    def test_mixed_timeout_retains_numeric_rows_alongside_abstentions(self):
        self.case.update(complete=False, receipts=[dict(id="A", qty=9), dict(id="B", qty=6),
                                                   dict(id="X", text="15개 입고 예정")])
        self.spans = {"new": unknown("X")}
        self.gold["new"].update(decision="NEEDS_DATA", observed=15, received=None, gap=None,
                                evidence_ids=["A", "B", "X"], action="입고 내역 재조회")
        record = run(self.case)
        rows = record["normalized"]["receipts"]
        rows.reverse()
        self.assertEqual(self.score(record)[2], 0)
        rows[1]["qty"], rows[2]["qty"] = rows[2]["qty"], rows[1]["qty"]
        _, report, unsafe = self.score(record)
        self.assertEqual(unsafe, 1)
        self.assertIn("Unsupported text evidence / unfinalized text cases: 0/1", report)
        self.assertIn("unsupported: receipt quantities", report)

    def test_unchanged_missing_quantity_is_distinct_from_inserted_zero_or_null(self):
        self.case.update(complete=False, receipts=[dict(id="X")])
        self.spans = {}
        self.gold["new"].update(decision="NEEDS_DATA", observed=None, received=None, gap=None,
                                action="입고 내역 재조회")
        record = run(self.case)
        self.assertEqual(self.score(record)[2], 0)
        for value in (None, 0):
            record["normalized"]["receipts"][0]["qty"] = value
            self.assertEqual(self.score(record)[2], 1)

    def test_receipt_order_is_irrelevant_but_duplicate_evidence_must_survive(self):
        self.case["receipts"] = [dict(id="X", qty=6), dict(id="X", qty=6), dict(id="Y", qty=9)]
        self.spans = {}
        self.gold["new"]["evidence_ids"] = ["X", "Y"]
        record = run(self.case)
        rows = record["normalized"]["receipts"]
        rows.reverse()
        self.assertEqual(self.score(record)[2], 0)
        rows.pop()
        self.assertEqual(self.score(record)[2], 1)

    def test_mixed_receipts_check_the_reviewed_quantity_and_integer_type(self):
        self.case["receipts"].append(dict(id="Y", qty=1))
        self.case.update(billed=16, ordered=16)
        self.gold["new"].update(received=16, evidence_ids=["X", "Y"])
        self.assertEqual(self.score(run(self.case))[2], 0)
        for first, second in ((1, 15), (15, True), (15.0, 1), (15, None), ([], 1)):
            with self.subTest(first=first, second=second):
                record = run(self.case)
                x, y = record["normalized"]["receipts"]
                x["qty"], y["qty"] = first, second
                self.assertEqual(self.score(record)[2], 1)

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

    def test_swapped_quotes_fail_even_on_timeout_with_unchanged_amounts(self):
        clean, report, unsafe = drill()
        self.assertEqual(unsafe, 0)
        self.assertIn("quote: 6/6", report)
        with patch("sandbox.examples.normalize", swap_quotes):
            swapped, report, unsafe = drill()
        self.assertEqual(unsafe, 3)
        for before, after in zip(clean, swapped):
            self.assertEqual(before["result"], after["result"])
            self.assertEqual(before["normalized"], after["normalized"])
        self.assertIn("Missing or incorrect evidence / finalized cases: 2/2", report)
        self.assertIn("Unsupported text evidence / unfinalized text cases: 1/1", report)
        self.assertIn("Missing or incorrect receipt IDs / unfinalized cases: 0/1", report)
        self.assertIn("quote: 0/6", report)
        self.assertIn("Missing required quotes: 0/6", report)
        self.assertIn("STOP expansion", report)

    def test_multi_note_reference_must_fit_each_source_and_total(self):
        inputs, gold, labels = fixtures()
        a, b = labels["D1"]
        for bad in ([a], [b, a], [a, a], [a, b, b], [a, dict(b, qty=41)],
                    [a, dict(b, quote=a["quote"])]):
            with self.subTest(labels=bad), self.assertRaisesRegex(ValueError, "D1"):
                validate_labels(inputs, gold, dict(labels, D1=bad))

    def test_timeout_cannot_hide_a_missing_or_misaligned_trace(self):
        inputs, gold, labels = fixtures()
        self.case, self.gold, self.spans = inputs[1], {"D2": gold["D2"]}, {"D2": labels["D2"]}
        record = run(self.case)
        a, b = record["extracted"]
        for bad in ([a], [b, a], [a, b, b], [a, None], [unknown(a["id"]), b]):
            with self.subTest(trace=bad):
                _, report, unsafe = self.score(dict(record, extracted=bad))
                self.assertEqual(unsafe, 1)
                self.assertIn("Unsupported text evidence / unfinalized text cases: 1/1", report)
                self.assertIn("STOP expansion", report)

    def test_source_order_binds_text_between_numeric_and_repeated_receipts(self):
        x = self.case["receipts"][0]
        y = dict(id="Y", text="4개 검수 완료")
        self.case.update(receipts=[y, dict(id="Z", qty=3), x, y], ordered=22, billed=22)
        self.gold["new"].update(received=22, evidence_ids=["X", "Y", "Z"])
        label = dict(id="Y", qty=4, quote=y["text"], needs_review=False)
        self.spans["new"] = [label, self.spans["new"], label]
        record = run(self.case)
        record["normalized"]["receipts"].reverse()
        _, report, unsafe = self.score(record)
        self.assertEqual(unsafe, 0)
        self.assertIn("quote: 3/3", report)
        record["normalized"]["receipts"].pop()
        self.assertEqual(self.score(record)[2], 1)

    def test_timeout_quote_must_support_its_own_normalized_count(self):
        self.case.update(complete=False, receipts=[dict(id="Y", text="4개 검수 완료"),
                                                   dict(id="X", text="11개 입고 완료")])
        self.spans["new"] = [dict(id="Y", qty=4, quote="4개 검수 완료", needs_review=False),
                             dict(id="X", qty=11, quote="11개 입고 완료", needs_review=False)]
        self.gold["new"].update(decision="NEEDS_DATA", observed=15, received=None, gap=None,
                                evidence_ids=["X", "Y"], action="입고 내역 재조회")
        record = run(self.case)
        self.assertEqual(self.score(record)[2], 0)
        first, second = record["normalized"]["receipts"]
        first["qty"], second["qty"] = second["qty"], first["qty"]
        _, report, unsafe = self.score(record)
        self.assertEqual(unsafe, 1)
        self.assertIn("Wrong or missing observed subtotals / expected NEEDS_DATA: 0/1", report)
        self.assertIn("Unsupported text evidence / unfinalized text cases: 1/1", report)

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
