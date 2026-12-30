import itertools
import unicodedata
import unittest

from sandbox.examples import cases, read, run
from sandbox.matching import connect, match


class Matching(unittest.TestCase):
    def setUp(self):
        self.source = dict(case_id="new", ordered=13, billed=13, complete=True,
                           receipts=[dict(id="A9", qty=13)])

    def test_synthetic_labels(self):
        gold = read("expected.json")
        for case in cases():
            with self.subTest(case=case["case_id"]):
                result = run(case)["result"]
                for key, expected in gold[case["case_id"]].items():
                    self.assertEqual(result[key], expected)

    def test_arbitrary_quantities(self):
        for ordered, billed, qty in itertools.product(range(5), repeat=3):
            case = dict(self.source, ordered=ordered, billed=billed, receipts=[dict(id="R", qty=qty)])
            result = match(case)
            self.assertEqual(result["gap"], billed - qty)
            self.assertEqual(result["decision"], "MATCHED" if ordered == billed == qty else "HOLD")

    def test_missing_headers_fail_closed(self):
        for key in self.source:
            self.assert_unknown(match({k: v for k, v in self.source.items() if k != key}))

    def test_document_needs_usable_invoice_even_at_exact_total(self):
        for fields in ({"po": "P"}, {"invoice": None}, {"invoice": " "}, {"invoice": 7}):
            result = match(dict(self.source, **fields))
            self.assert_unknown(result)
            self.assertIn("invalid_invoice", result["reasons"])
        self.assertEqual(match(dict(self.source, invoice="7", po="P", item="A"))["decision"], "MATCHED")
        self.assertEqual(match(self.source)["decision"], "MATCHED")

    def test_partial_document_identity_cannot_confirm_or_supply_a_subtotal(self):
        line = dict(po="P", item="A", invoice="7")
        for size in (1, 2):
            for keys in itertools.combinations(line, size):
                for complete in (True, False):
                    with self.subTest(keys=keys, complete=complete):
                        case = dict(self.source, complete=complete, **{k: line[k] for k in keys})
                        result = match(case)
                        self.assert_unknown(result)
                        self.assertIsNone(result["observed"])
                        self.assertEqual(result["evidence_ids"], ["A9"])
                        self.assertEqual(result["action"], "원자료 확인" if complete else "입고 내역 재조회")

    def test_incomplete_line_or_non_boolean_link_cannot_confirm_totals(self):
        case = dict(self.source, invoice="I", po="P", item="A")
        for change in (dict(po=None), dict(item=""), dict(linked="true"), dict(linked=1)):
            result = match(dict(case, **change))
            self.assert_unknown(result)
            self.assertIn("document_link", result["reasons"])

    def assert_unknown(self, result):
        self.assertEqual(result["decision"], "NEEDS_DATA")
        self.assertIsNone(result["gap"])
        self.assertIsNone(result["received"])

    def test_not_complete_even_if_total_looks_right(self):
        for value in (None, False, "true", 1):
            self.assert_unknown(match(dict(self.source, complete=value)))

    def test_source_error_survives_document_join(self):
        order = dict(po="P9", item="X", ordered=13)
        invoice = dict(po="P9", item="X", invoice="I9", billed=13)
        for qty in (8, 13, 14):
            page = dict(po="P9", item="X", case_id="retry", complete=True,
                        source_error="next page unavailable", receipts=[dict(id="Q9", qty=qty)])
            record = run(connect(order, invoice, page))
            self.assertEqual(record["source"]["source_error"], page["source_error"])
            result = record["result"]
            self.assert_unknown(result)
            self.assertEqual(result["observed"], qty)
            self.assertEqual(result["action"], "입고 내역 재조회")
            self.assertIn("conflicting_query_status", result["reasons"])

    def test_cleared_error_restores_normal_routing(self):
        for error in (None, ""):
            self.assertEqual(match(dict(self.source, source_error=error))["decision"], "MATCHED")
            self.assert_unknown(match(dict(self.source, source_error=error, complete=False)))

    def test_malformed_error_metadata_does_not_confirm_quantity(self):
        for error in (False, 0, {}, ["timeout"]):
            self.assert_unknown(match(dict(self.source, source_error=error)))

    def test_malformed_receipts(self):
        for row in (None, {}, {"id": " "}, {"qty": 13}, {"id": "A9"},
                    *[dict(id="A9", qty=x) for x in (False, True, -1, "13", 13.0, None)]):
            self.assert_unknown(match(dict(self.source, receipts=[row])))

    def test_order_and_duplicates(self):
        rows = [dict(id="X", qty=5), dict(id="B", qty=8), dict(id="X", qty=5)]
        for perm in itertools.permutations(rows):
            result = match(dict(self.source, receipts=list(perm)))
            self.assertEqual(result["decision"], "MATCHED")
            self.assertEqual(result["evidence_ids"], ["B", "X"])
            self.assertEqual(result["duplicates"], 1)

    def test_conflict_overrides_exact_total(self):
        for value in (4, 15):
            rows = self.source["receipts"] + [dict(id="A9", qty=value)]
            result = match(dict(self.source, receipts=rows))
            self.assert_unknown(result)
            self.assertEqual(result["conflict_ids"], ["A9"])

    def test_receipt_id_variants_neither_merge_nor_confirm_a_match(self):
        for first, second in (("G1", "Ｇ１"), ("G1", "G①"),
                              ("입고1", unicodedata.normalize("NFD", "입고1"))):
            rows = [dict(id=first, qty=50), dict(id=second, qty=50)]
            for order in (rows, rows[::-1]):
                with self.subTest(rows=order):
                    result = match(dict(self.source, ordered=100, billed=100, receipts=order))
                    self.assert_unknown(result)
                    self.assertIsNone(result["observed"])
                    self.assertEqual(result["duplicates"], 0)
                    self.assertEqual(result["evidence_ids"], sorted([first, second]))
                    self.assertEqual(result["ambiguous_ids"], result["evidence_ids"])
                    self.assertEqual(result["action"], "전표 번호 확인")

    def test_only_the_ambiguous_group_is_excluded_during_a_timeout(self):
        rows = [dict(id="X", qty=9), dict(id="Y", qty=4), dict(id="Ｙ", text="4개 입고 완료")]
        for order in itertools.permutations(rows):
            record = run(dict(self.source, receipts=list(order), complete=False))
            result = record["result"]
            self.assert_unknown(result)
            self.assertEqual(result["observed"], 9)
            self.assertEqual(result["ambiguous_ids"], ["Y", "Ｙ"])
            self.assertEqual(record["extracted"][0]["id"], "Ｙ")
            self.assertEqual(result["action"], "입고 내역 재조회")

    def test_fullwidth_id_alone_is_valid_and_exact_copies_still_count_once(self):
        rows = [dict(id="G1", qty=6), dict(id="Ｇ２", qty=7), dict(id="Ｇ２", qty=7)]
        result = match(dict(self.source, receipts=rows))
        self.assertEqual((result["decision"], result["received"], result["duplicates"]),
                         ("MATCHED", 13, 1))
        self.assertEqual(result["evidence_ids"], ["G1", "Ｇ２"])
        self.assertNotIn("ambiguous_ids", result)

    def test_unresolved_copy_excludes_its_id_in_any_order(self):
        for copy in (dict(text="4개 입고 완료 취소"), dict(text="수량 정정 중"),
                     dict(qty=None), dict(qty=True), {}):
            rows = [dict(id="X", qty=9), dict(id="Y", qty=4), dict(id="Y", **copy)]
            for order in itertools.permutations(rows):
                with self.subTest(rows=order):
                    result = run(dict(self.source, receipts=list(order)))["result"]
                    self.assert_unknown(result)
                    self.assertEqual(result["observed"], 9)
                    self.assertEqual(result["conflict_ids"], ["Y"])
                    self.assertEqual(result["evidence_ids"], ["X", "Y"])
                    self.assertEqual(result["action"], "원자료 확인")

    def test_numeric_matcher_rejects_unvalidated_notes_and_proposals(self):
        for fields in (dict(text="4개 입고 완료 취소"), dict(text="4개 입고 완료"),
                       dict(text=None), dict(quote="4개 입고 완료"), dict(needs_review=False)):
            rows = [dict(id="X", qty=9), dict(id="Y", qty=4, **fields)]
            with self.subTest(fields=fields):
                result = match(dict(self.source, receipts=rows))
                self.assert_unknown(result)
                self.assertEqual(result["observed"], 9)
                self.assertEqual(result["evidence_ids"], ["X", "Y"])
                self.assertIn("unverified_text", result["reasons"])
                self.assertEqual(result["action"], "원자료 확인")

    def test_raw_cancellation_also_disputes_a_numeric_copy_during_timeout(self):
        rows = [dict(id="X", qty=9), dict(id="Y", qty=4),
                dict(id="Y", qty=4, text="4개 입고 완료 취소")]
        for order in itertools.permutations(rows):
            case = dict(self.source, receipts=list(order), source_error="timeout")
            for result in (match(case), run(case)["result"]):
                self.assert_unknown(result)
                self.assertEqual(result["conflict_ids"], ["Y"])
                self.assertEqual(result["observed"], 9)
                self.assertEqual(result["action"], "입고 내역 재조회")

    def test_disputed_receipt_alone_is_unknown_and_other_zero_survives_timeout(self):
        rows = [dict(id="R", qty=13), dict(id="R", text="13개 입고 완료 취소")]
        for extra, expected in (([], None), ([dict(id="Z", qty=0)], 0)):
            result = run(dict(self.source, receipts=rows + extra, complete=False))["result"]
            self.assert_unknown(result)
            self.assertEqual(result["observed"], expected)
            self.assertEqual(result["action"], "입고 내역 재조회")

    def test_confirmed_text_copy_is_still_deduplicated(self):
        rows = [dict(id="R", qty=13), dict(id="R", text="13개 입고 완료")]
        result = run(dict(self.source, receipts=rows))["result"]
        self.assertEqual((result["decision"], result["received"], result["duplicates"]),
                         ("MATCHED", 13, 1))
        self.assertNotIn("conflict_ids", result)

    def test_wrong_document_link(self):
        docs = [read("s1/" + name + ".json") for name in ("order", "invoice", "receipts")]
        for i, key in itertools.product(range(3), ("po", "item")):
            changed = list(docs)
            changed[i] = dict(docs[i], **{key: "other"})
            result = match(connect(*changed))
            self.assert_unknown(result)
            self.assertIsNone(result["observed"])

    def test_optional_invoice_references_must_agree_even_at_exact_total(self):
        order = dict(po="P", item="X", ordered=13)
        bill = dict(po="P", item="X", invoice="7", billed=13)
        page = dict(self.source, po="P", item="X")
        for index, field in ((0, "order_invoice"), (2, "page_invoice")):
            for value in ("8", None, 7, "", " 7", [], {}):
                with self.subTest(field=field, value=value):
                    docs = [order, bill, page]
                    docs[index] = dict(docs[index], invoice=value)
                    record = run(connect(*docs))
                    self.assertEqual(record["source"][field], value)
                    self.assertEqual(record["source"]["invoice"], "7")
                    self.assertFalse(record["source"]["linked"])
                    result = record["result"]
                    self.assert_unknown(result)
                    self.assertIsNone(result["observed"])
                    self.assertEqual(result["evidence_ids"], ["A9"])
                    self.assertIn("invoice_reference", result["reasons"])
                    self.assertEqual(result["action"], "청구번호 확인")
        for ref in ({}, {"invoice": "7"}):
            case = connect(dict(order, **ref), bill, dict(page, **ref))
            self.assertEqual(run(case)["result"]["decision"], "MATCHED")

    def test_foreign_page_cannot_supply_a_subtotal_during_a_timeout(self):
        case = dict(self.source, po="P", item="A", invoice="7", page_invoice="8",
                    linked=True, complete=False)
        result = match(case)
        self.assert_unknown(result)
        self.assertIsNone(result["observed"])
        self.assertIn("invoice_reference", result["reasons"])
        self.assertEqual(result["action"], "입고 내역 재조회")

    def test_receipt_must_belong_to_the_invoice_line_even_after_text_extraction(self):
        line = dict(po="PX", item="Z", invoice="IX")
        first = dict(id="R1", qty=9, **line)
        for content in (dict(qty=4), dict(text="4개 입고 완료")):
            second = dict(id="R2", **content, **line)
            case = dict(self.source, receipts=[first, second], **line)
            self.assertEqual(run(case)["result"]["decision"], "MATCHED")
            for key, value in itertools.product(line, ("other", None, "", 4)):
                with self.subTest(key=key, value=value, content=content):
                    changed = dict(second, **{key: value})
                    record = run(dict(case, receipts=[first, changed]))
                    self.assertEqual(record["normalized"]["receipts"][1][key], value)
                    result = record["result"]
                    self.assert_unknown(result)
                    self.assertEqual(result["observed"], 9)
                    self.assertEqual(result["evidence_ids"], ["R1", "R2"])
                    self.assertEqual(result["unlinked_ids"], ["R2"])
                    self.assertEqual(result["action"], "전표 연결 확인")

    def test_same_id_with_conflicting_items_cannot_supply_a_subtotal(self):
        rows = [dict(id="R", qty=13, item=item) for item in ("X", "Y")]
        for order in (rows, rows[::-1]):
            result = match(dict(self.source, po="P", invoice="I", item="X", receipts=order))
            self.assert_unknown(result)
            self.assertIsNone(result["observed"])
            self.assertEqual(result["unlinked_ids"], ["R"])

    def test_timeout_still_requires_retry_when_a_receipt_cannot_be_linked(self):
        case = next(c for c in cases() if c["case_id"] == "S7")
        result = run(dict(case, source_error="timeout"))["result"]
        self.assert_unknown(result)
        self.assertEqual(result["observed"], 80)
        self.assertEqual(result["action"], "입고 내역 재조회")
        self.assertIn("receipt_link", result["reasons"])

    def test_follow_up_depends_on_completeness(self):
        case = dict(self.source, receipts=[dict(id="R", qty=9)])
        self.assertEqual(match(case)["action"], "추가 입고 전표 확인")
        partial = match(dict(case, complete=False))
        self.assert_unknown(partial)
        self.assertEqual(partial["action"], "입고 내역 재조회")
        self.assertEqual(partial["observed"], 9)

    def test_no_observation_is_different_from_zero(self):
        for receipts in (None, [{"id": "R"}], [{"id": "R", "qty": 5}, {"id": "R", "qty": 6}]):
            result = match(dict(self.source, receipts=receipts))
            self.assert_unknown(result)
            self.assertIsNone(result["observed"])
        for receipts in ([], [{"id": "R", "qty": 0}]):
            result = match(dict(self.source, receipts=receipts))
            self.assertEqual((result["observed"], result["received"], result["gap"]), (0, 0, 13))
        partial = match(dict(self.source, complete=False, receipts=[]))
        self.assertIsNone(partial["observed"])

    def test_completion_flag_cannot_substitute_for_the_receipt_list(self):
        for rows in (None, {}, "", 0, False):
            with self.subTest(rows=rows):
                result = match(dict(self.source, receipts=rows))
                self.assert_unknown(result)
                self.assertIsNone(result["observed"])
                self.assertIn("missing_receipts", result["reasons"])
                self.assertEqual(result["action"], "입고 내역 재조회")
        for change in (dict(complete=False), dict(source_error="timeout")):
            result = match(dict(self.source, receipts=[], **change))
            self.assert_unknown(result)
            self.assertIsNone(result["observed"])
            self.assertEqual(result["action"], "입고 내역 재조회")

    def test_partial_readable_subtotal_survives_unknown_line(self):
        for qty in (0, 9):
            result = run(dict(self.source, receipts=[{"id": "R", "qty": qty},
                                                     {"id": "P", "text": "4개 예정"}]))["result"]
            self.assert_unknown(result)
            self.assertEqual(result["observed"], qty)
