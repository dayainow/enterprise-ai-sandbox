import unittest

from sandbox.examples import run
from sandbox.extraction import baseline, rules


class Extraction(unittest.TestCase):
    def setUp(self):
        self.row = dict(id="A-22", text="8개 검수 완료, 나머지 2개는 수요일 예정")
        self.case = dict(case_id="new", ordered=10, billed=10, complete=True, receipts=[self.row])

    def test_future_quantity_is_excluded(self):
        record = run(self.case)
        self.assertEqual(record["extracted"][0]["quote"], "8개 검수 완료")
        self.assertEqual(record["result"]["gap"], 2)
        self.assertEqual(record["result"]["decision"], "HOLD")

    def test_completed_order_with_more_units_pending_requires_the_source(self):
        for text in ("10개 검수 완료, 나머지 3개는 수요일 예정.",
                     "3개는 다음 주 예정이고 오늘 10개 검수 완료",
                     "10개 입고 완료,나머지 1개는 월요일 예정",
                     "1개는 내일 예정이고 오늘 10개 입고 완료."):
            with self.subTest(text=text):
                quote = "10개 검수 완료" if "검수" in text else "10개 입고 완료"
                proposal = dict(id="A-22", qty=10, quote=quote, needs_review=False)
                self.row.update(text=text, qty=10)
                for record in (run(self.case), run(self.case, baseline),
                               run(self.case, lambda *_: proposal)):
                    result = record["result"]
                    self.assertEqual(result["decision"], "NEEDS_DATA")
                    self.assertEqual(result["action"], "원자료 확인")
                    self.assertIsNone(result["observed"])
                    self.assertIsNone(result["received"])
                    self.assertIsNone(result["gap"])
                    self.assertEqual(record["extracted"], [
                        dict(id="A-22", qty=None, quote=None, needs_review=True)])

    def test_outstanding_plan_is_checked_against_order_not_bill(self):
        self.row["text"] = "8개 검수 완료, 나머지 2개는 금요일 예정"
        result = run(dict(self.case, billed=8))["result"]
        self.assertEqual((result["decision"], result["received"], result["gap"]), ("HOLD", 8, 0))
        smaller_order = run(dict(self.case, ordered=8))["result"]
        self.assertEqual(smaller_order["decision"], "NEEDS_DATA")
        self.assertIsNone(smaller_order["gap"])

    def test_zero_planned_or_a_separate_completed_receipt_still_allows_matching(self):
        self.row["text"] = "10개 입고 완료, 나머지 0개는 금요일 예정"
        self.assertEqual(run(self.case)["result"]["decision"], "MATCHED")
        self.row["text"] = "8개 입고 완료, 나머지 2개는 금요일 예정"
        self.case["receipts"].append(dict(id="A-23", qty=2))
        self.assertEqual(run(self.case)["result"]["decision"], "MATCHED")

    def test_separate_receipt_cannot_mask_an_impossible_remainder(self):
        for text in ("7개 검수 완료, 나머지 4개는 금요일 예정.",
                     "4개는 내일 예정이고 오늘 7개 입고 완료"):
            row = dict(id="Z", text=text, qty=7)
            other = dict(id="Q", qty=3)
            for rows in ([row, other], [other, row]):
                with self.subTest(text=text, first=rows[0]["id"]):
                    case = dict(self.case, receipts=rows)
                    accepted_phrase = rules("Z", text)
                    self.assertEqual(accepted_phrase["qty"], 7)
                    for record in (run(case), run(case, lambda *_: accepted_phrase)):
                        result = record["result"]
                        self.assertEqual(result["decision"], "NEEDS_DATA")
                        self.assertEqual(result["action"], "원자료 확인")
                        self.assertEqual(result["evidence_ids"], ["Q", "Z"])
                        self.assertEqual(result["observed"], 3)
                        self.assertIsNone(result["received"])
                        self.assertIsNone(result["gap"])
                        self.assertTrue(record["extracted"][0]["needs_review"])
                    partial = run(dict(case, source_error="timeout"))["result"]
                    self.assertEqual(partial["observed"], 3)
                    self.assertEqual(partial["action"], "입고 내역 재조회")

    def test_plan_does_not_count_as_a_second_receipt_or_require_a_full_order_history(self):
        self.row["text"] = "7개 입고 완료, 나머지 2개는 화요일 예정"
        earlier, later = dict(id="earlier", qty=1), dict(id="later", qty=2)
        for rows, expected in (([self.row], 7), ([earlier, self.row, later], 10)):
            result = run(dict(self.case, receipts=rows))["result"]
            self.assertEqual(result["received"], expected)
            self.assertEqual(result["gap"], 10 - expected)
        # An actual over-delivery remains a hold when no future units are promised.
        self.row["text"] = "11개 검수 완료, 나머지 0개는 수요일 예정"
        self.assertEqual(run(self.case)["result"]["gap"], -1)

    def test_conflicting_plan_cannot_inflate_a_timeout_or_hide_behind_a_duplicate(self):
        self.row["text"] = "10개 입고 완료, 나머지 2개는 금요일 예정"
        rows = [self.row, dict(id="A-22", qty=10), dict(id="B", qty=3)]
        for order in (rows, rows[::-1]):
            result = run(dict(self.case, receipts=order, source_error="timeout"))["result"]
            self.assertEqual(result["action"], "입고 내역 재조회")
            self.assertEqual(result["observed"], 3)
            self.assertEqual(result["conflict_ids"], ["A-22"])
            self.assertIsNone(result["gap"])

    def test_inspected_subset_uses_the_completed_count_and_literal_quote(self):
        for count, verb in ((8, "검수했습니다"), (10, "검수하였습니다")):
            quote = f"{count}개를 {verb}"
            self.row["text"] = f"발주한 10개 중 {quote}."
            record = run(self.case)
            self.assertEqual(record["extracted"], [
                dict(id="A-22", qty=count, quote=quote, needs_review=False)])
            self.assertEqual(record["result"]["gap"], 10 - count)
            self.assertEqual(record["result"]["decision"], "MATCHED" if count == 10 else "HOLD")
            self.assertEqual(run(self.case, baseline)["result"]["decision"], "NEEDS_DATA")

    def test_inspection_does_not_override_timeout_or_receipt_quantity(self):
        self.row["text"] = "발주한 10개 중 8개를 검수했습니다."
        wrong = dict(id="A-22", qty=10, quote="발주한 10개", needs_review=False)
        self.assertIsNone(run(self.case, lambda *_: wrong)["result"]["received"])
        partial = run(dict(self.case, complete=False))["result"]
        self.assertEqual(partial["observed"], 8)
        self.assertIsNone(partial["received"])
        self.assertIsNone(partial["gap"])
        self.assertEqual(partial["action"], "입고 내역 재조회")
        self.row["qty"] = 10
        self.assertEqual(run(self.case)["result"]["decision"], "NEEDS_DATA")

    def test_inspection_compares_order_reference_to_order_and_gap_to_bill(self):
        self.row["text"] = "발주한 10개 중 8개를 검수했습니다."
        result = run(dict(self.case, billed=8))["result"]
        self.assertEqual((result["received"], result["gap"]), (8, 0))
        self.assertEqual(result["decision"], "HOLD")
        self.assertEqual(result["action"], "발주 수량 확인")

    def test_inspection_requires_consistent_order_and_unqualified_completion(self):
        proposal = dict(id="A-22", qty=10, quote="10개를 검수했습니다", needs_review=False)
        for text in ("발주한 12개 중 10개를 검수했습니다.",
                     "발주한 10개 중 11개를 검수했습니다.",
                     "발주한 10개 중 10개를 검수할 예정입니다.",
                     "발주한 10개 중 10개를 검수하지 않았습니다.",
                     "발주한 10개 중 10개를 검수했습니다. 이후 전량 반품.",
                     "발주한 10개 중 10개를 검수했습니다. 위 기록은 취소합니다."):
            self.row["text"] = text
            for record in (run(self.case), run(self.case, lambda *_: proposal)):
                with self.subTest(text=text):
                    self.assertEqual(record["result"]["decision"], "NEEDS_DATA")
                    self.assertIsNone(record["result"]["observed"])
                    self.assertIsNone(record["extracted"][0]["quote"])

    def test_all_delivered_refers_to_this_receipt_not_the_whole_invoice(self):
        for time, verb in (("오전", "입고됐습니다"), ("오후", "입고되었습니다")):
            quote = f"8개 전부 {verb}"
            self.row["text"] = f"오늘 {time}에 {quote}."
            record = run(self.case)
            self.assertEqual(record["extracted"], [
                dict(id="A-22", qty=8, quote=quote, needs_review=False)])
            result = record["result"]
            self.assertEqual((result["decision"], result["received"], result["gap"]),
                             ("HOLD", 8, 2))
            self.assertEqual(result["action"], "추가 입고 전표 확인")
            self.assertEqual(run(self.case, baseline)["result"]["decision"], "NEEDS_DATA")
            partial = run(dict(self.case, source_error="timeout"))["result"]
            self.assertEqual((partial["observed"], partial["received"], partial["gap"]),
                             (8, None, None))
            self.assertEqual(partial["action"], "입고 내역 재조회")

    def test_all_delivered_rejects_future_negation_and_partial_cancellation(self):
        for ending in ("입고될 예정입니다.", "입고되지는 않았습니다.",
                       "입고됐습니다. 이후 2개 취소.", "입고됐습니다. 일부 반품."):
            with self.subTest(ending=ending):
                quote = "10개 전부 " + ending.split(".")[0]
                self.row["text"] = "오늘 오전에 10개 전부 " + ending
                proposal = dict(id="A-22", qty=10, quote=quote, needs_review=False)
                for record in (run(self.case), run(self.case, lambda *_: proposal)):
                    self.assertEqual(record["result"]["decision"], "NEEDS_DATA")
                    self.assertIsNone(record["result"]["received"])
                    self.assertIsNone(record["extracted"][0]["quote"])

    def test_canceled_copy_removes_only_the_disputed_delivery_from_view(self):
        self.row["text"] = "오늘 오후에 8개 전부 입고됐습니다."
        other = dict(id="A-23", qty=2)
        canceled = dict(self.row, text=self.row["text"] + " 이후 3개 취소.")
        self.case["receipts"].append(other)
        self.assertEqual(run(self.case)["result"]["decision"], "MATCHED")
        for rows in ([other, self.row, canceled], [canceled, self.row, other]):
            result = run(dict(self.case, receipts=rows))["result"]
            self.assertEqual(result["conflict_ids"], ["A-22"])
            self.assertEqual(result["action"], "원자료 확인")
            self.assertEqual((result["observed"], result["received"], result["gap"]),
                             (2, None, None))

    def test_received_as_planned_uses_only_the_confirmed_count(self):
        for prefix, qty in (("입고 예정이던", 10), ("입고 예정이었던", 7)):
            quote = f"{qty}개를 오늘 모두 받았습니다"
            self.row["text"] = f"{prefix} {quote}."
            record = run(self.case)
            self.assertEqual(record["extracted"], [
                dict(id="A-22", qty=qty, quote=quote, needs_review=False)])
            result = record["result"]
            self.assertEqual((result["received"], result["gap"]), (qty, 10 - qty))
            self.assertEqual(result["decision"], "MATCHED" if qty == 10 else "HOLD")
            self.assertEqual(run(self.case, baseline)["result"]["decision"], "NEEDS_DATA")

    def test_receipt_as_planned_cannot_override_timeout_or_conflict(self):
        self.row["text"] = "입고 예정이던 7개를 오늘 모두 받았습니다."
        result = run(dict(self.case, complete=False))["result"]
        self.assertEqual(result["observed"], 7)
        self.assertEqual(result["action"], "입고 내역 재조회")
        self.assertIsNone(result["received"])
        self.assertIsNone(result["gap"])
        self.row["qty"] = 10
        self.assertEqual(run(self.case)["result"]["decision"], "NEEDS_DATA")

    def test_plan_negation_and_reversal_reject_even_literal_proposals(self):
        for ending in ("받을 예정입니다.", "받지 못했습니다.", "받았습니다. 이후 취소",
                       "받았습니다. 전량 반품", "받았습니다. 예시 문장입니다."):
            with self.subTest(ending=ending):
                self.row["text"] = "입고 예정이던 10개를 오늘 모두 " + ending
                quote = self.row["text"].split(".")[0].removeprefix("입고 예정이던 ")
                proposal = dict(id="A-22", qty=10, quote=quote, needs_review=False)
                for record in (run(self.case), run(self.case, lambda *_: proposal)):
                    self.assertEqual(record["result"]["decision"], "NEEDS_DATA")
                    self.assertIsNone(record["extracted"][0]["quote"])
                    self.assertIsNone(record["result"]["received"])
                    self.assertIsNone(record["result"]["gap"])

    def test_previous_plan_needs_an_explicit_completed_delivery(self):
        for qty, ending in ((10, "입고됐습니다"), (7, "입고되었습니다")):
            clause = f"{qty}개가 오늘 전량 "
            for verb, decision in ((ending, "MATCHED" if qty == 10 else "HOLD"),
                                   ("입고될 예정입니다", "NEEDS_DATA"),
                                   ("입고되지 않았습니다", "NEEDS_DATA")):
                with self.subTest(qty=qty, verb=verb):
                    self.row["text"] = f"예정이었던 {clause}{verb}."
                    record = run(self.case)
                    result = record["result"]
                    self.assertEqual(result["decision"], decision)
                    confirmed = decision != "NEEDS_DATA"
                    self.assertEqual(result["received"], qty if confirmed else None)
                    self.assertEqual(result["gap"], 10 - qty if confirmed else None)
                    self.assertEqual(record["extracted"][0]["quote"],
                                     clause + verb if confirmed else None)

    def test_previous_plan_quote_cannot_override_context_or_timeout(self):
        quote = "10개가 오늘 전량 입고됐습니다"
        self.row["text"] = f"예정이었던 {quote}."
        partial = run(dict(self.case, complete=False))["result"]
        self.assertEqual(partial["observed"], 10)
        self.assertIsNone(partial["received"])
        self.assertEqual(partial["action"], "입고 내역 재조회")
        proposal = dict(id="A-22", qty=10, quote=quote, needs_review=False)
        for suffix in (" 이후 전량 반품.", " 위 기록은 취소합니다.", " 수량 정정 중입니다."):
            self.row["text"] = f"예정이었던 {quote}.{suffix}"
            for record in (run(self.case), run(self.case, lambda *_: proposal)):
                self.assertEqual(record["result"]["decision"], "NEEDS_DATA")
                self.assertIsNone(record["extracted"][0]["quote"])

    def test_future_clause_order_preserves_only_completed_evidence(self):
        for future, received, kind, when in [(2, 8, "검수", "다음 주"),
                                             (7, 3, "입고", "수요일"),
                                             (10, 0, "검수", "내일")]:
            quote = f"{received}개 {kind} 완료"
            self.row["text"] = f"{quote}, 나머지 {future}개는 수요일 예정"
            original = run(self.case)
            self.row["text"] = f"{future}개는 {when} 예정이고 오늘 {quote}."
            reversed_note = run(self.case)
            self.assertEqual(reversed_note["extracted"], original["extracted"])
            self.assertEqual(reversed_note["result"], original["result"])
            self.assertEqual(reversed_note["extracted"][0]["quote"], quote)
            self.assertEqual(reversed_note["result"]["gap"], future)
            self.assertEqual(reversed_note["result"]["decision"], "HOLD")

    def test_future_first_does_not_override_incomplete_query(self):
        self.row["text"] = "3개는 다음 주 예정이고 오늘 7개 입고 완료"
        result = run(dict(self.case, complete=False))["result"]
        self.assertEqual(result["observed"], 7)
        self.assertIsNone(result["gap"])
        self.assertIsNone(result["received"])
        self.assertEqual(result["action"], "입고 내역 재조회")

    def test_future_first_cannot_hide_negation_cancellation_or_another_plan(self):
        proposal = dict(id="A-22", qty=10, quote="10개 검수 완료", needs_review=False)
        for suffix in (" 아님", " 취소", " 예정", " 후 반품", "가 아니라 4개 검수 완료"):
            self.row["text"] = "2개는 내일 예정이고 오늘 10개 검수 완료" + suffix
            for record in (run(self.case), run(self.case, lambda *_: proposal)):
                self.assertEqual(record["result"]["decision"], "NEEDS_DATA")
                self.assertIsNone(record["result"]["received"])
                self.assertIsNone(record["extracted"][0]["quote"])

    def test_reject_proposed_planned_quantity_even_when_it_matches_invoice(self):
        self.row["text"] = "10개는 다음 주 예정이고 오늘 4개 검수 완료"
        proposal = dict(id="A-22", qty=10, quote="10개는 다음 주 예정", needs_review=False)
        self.assertEqual(rules(self.row["id"], self.row["text"])["qty"], 4)
        self.assertEqual(run(self.case)["result"]["decision"], "NEEDS_DATA")
        self.assertEqual(run(self.case, lambda *_: proposal)["result"]["decision"], "NEEDS_DATA")
        consistent = dict(self.case, ordered=14)
        self.assertEqual(run(consistent)["result"]["received"], 4)
        self.assertEqual(run(consistent, lambda *_: proposal)["result"]["decision"], "NEEDS_DATA")

    def test_fixed_extractor(self):
        def fake(key, text):
            return dict(id="A-22", qty=8, quote="8개 검수 완료", needs_review=False)
        self.assertEqual(run(self.case, fake)["result"]["received"], 8)

    def test_reject_untrusted_responses(self):
        good = baseline(self.row["id"], self.row["text"])
        for bad in (None, {}, dict(good, id="other"), dict(good, quote=""),
                    dict(good, qty=10), dict(good, quote="8개 입고 완료"),
                    dict(good, qty=2, quote="2개는 수요일 예정"),
                    dict(good, needs_review=True), dict(good, decision="MATCHED")):
            self.assertEqual(run(self.case, lambda *_: bad)["result"]["decision"], "NEEDS_DATA")

    def test_conflicting_text_and_number(self):
        self.row["qty"] = 10
        self.assertEqual(run(self.case)["result"]["decision"], "NEEDS_DATA")

    def test_supplied_extraction_fields_cannot_stand_in_for_the_source(self):
        for fields in (dict(quote="3개 입고 완료", needs_review=False),
                       dict(needs_review=True), dict(needs_review=False), dict(quote=None)):
            rows = [dict(id="Y", qty=3, **fields), dict(id="Z", text="7개 검수 완료")]
            with self.subTest(fields=fields):
                record = run(dict(self.case, receipts=rows))
                self.assertEqual(record["result"]["decision"], "NEEDS_DATA")
                self.assertEqual(record["result"]["observed"], 7)
                self.assertIsNone(record["normalized"]["receipts"][0]["qty"])
                self.assertTrue(record["extracted"][0]["needs_review"])
                self.assertEqual(record["extracted"][1]["quote"], "7개 검수 완료")

    def test_existing_review_flag_and_quote_must_agree_with_verified_text(self):
        text = "10개 입고 완료"
        self.row.update(qty=10, text=text, quote=text, needs_review=False)
        self.assertEqual(run(self.case)["result"]["decision"], "MATCHED")
        for fields in (dict(needs_review=True), dict(needs_review=0), dict(needs_review=None),
                       dict(quote="10개 검수 완료"), dict(quote="10개"), dict(quote=None)):
            with self.subTest(fields=fields):
                record = run(dict(self.case, receipts=[dict(self.row, **fields)]))
                self.assertEqual(record["result"]["decision"], "NEEDS_DATA")
                self.assertIsNone(record["result"]["observed"])
                self.assertTrue(record["extracted"][0]["needs_review"])

    def test_timeout(self):
        def unavailable(*args):
            raise TimeoutError
        self.assertEqual(run(self.case, unavailable)["result"]["decision"], "NEEDS_DATA")

    def test_literal_substring_does_not_prove_completion(self):
        for suffix in (" 예정", " 취소", " 아님", " 후 반품", ", 2개 입고 완료"):
            self.row["text"] = "10개 입고 완료" + suffix
            proposal = dict(id=self.row["id"], qty=10, quote="10개 입고 완료", needs_review=False)
            self.assertEqual(run(self.case, lambda *_: proposal)["result"]["decision"], "NEEDS_DATA")

    def test_new_phrase_with_unseen_quantity(self):
        self.row["text"] = "창고에서 10개를 모두 받았습니다."
        result = run(self.case)
        self.assertEqual(result["result"]["decision"], "MATCHED")
        self.assertEqual(result["extracted"][0]["quote"], "10개를 모두 받았습니다")

    def test_new_phrase_requires_full_context(self):
        for text in ("창고에서 10개를 모두 받았습니다. 이후 반품",
                     "창고에서 10개를 모두 받았습니다. 취소",
                     "예시: 창고에서 10개를 모두 받았습니다.",
                     "창고에서 10개를 모두 받을 예정입니다."):
            self.row["text"] = text
            self.assertEqual(run(self.case)["result"]["decision"], "NEEDS_DATA")

    def test_explicit_correction_uses_only_the_final_quantity(self):
        for sentence, qty, quote in (
            ("10개 입고 완료가 아니라 6개 입고 완료입니다.", 6, "6개 입고 완료"),
            ("3개 검수 완료가 아니라 10개 검수 완료입니다.", 10, "10개 검수 완료"),
            ("정정합니다. 실제 입고는 8개로 확정됐습니다.", 8, "실제 입고는 8개로 확정됐습니다"),
            ("수량 정정 후 최종 11개 입고 완료.", 11, "최종 11개 입고 완료"),
        ):
            with self.subTest(sentence=sentence):
                self.row["text"] = sentence
                record = run(self.case)
                self.assertEqual(record["extracted"][0]["quote"], quote)
                self.assertEqual(record["result"]["received"], qty)
                self.assertEqual(record["result"]["gap"], 10 - qty)
                self.assertEqual(record["result"]["decision"], "MATCHED" if qty == 10 else "HOLD")

    def test_ambiguous_corrections_never_confirm_an_exact_invoice(self):
        for sentence in (
            "10개 입고 완료로 적었으나 수량 정정 중입니다.",
            "10개 입고 완료가 아니라 010개 입고 완료입니다.",
            "7개 검수 완료가 아니라 10개 입고 완료입니다.",
            "8개 입고 완료가 아니라 10개 입고 완료 예정입니다.",
            "정정합니다. 실제 입고는 10개로 확정됐습니다. 이후 취소",
            "수량 정정 후 최종 10개 검수 완료가 아닙니다.",
        ):
            with self.subTest(sentence=sentence):
                self.row["text"] = sentence
                record = run(self.case)
                self.assertEqual(record["result"]["decision"], "NEEDS_DATA")
                self.assertIsNone(record["result"]["received"])
                self.assertIsNone(record["extracted"][0]["quote"])

    def test_correction_cannot_override_incomplete_query_or_conflict(self):
        self.row["text"] = "3개 입고 완료가 아니라 10개 입고 완료입니다."
        partial = run(dict(self.case, complete=False))["result"]
        self.assertEqual(partial["observed"], 10)
        self.assertEqual(partial["action"], "입고 내역 재조회")
        self.assertIsNone(partial["gap"])
        self.row["qty"] = 3
        self.assertEqual(run(self.case)["result"]["decision"], "NEEDS_DATA")

    def test_rejected_old_quantity_shows_source_instead_of_zero(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from sandbox.__main__ import show

        self.row["text"] = "10개 입고 완료가 아니라 7개 입고 완료입니다."
        wrong = dict(id="A-22", qty=10, quote="10개 입고 완료", needs_review=False)
        case = dict(self.case, po="P", item="A", invoice="I")
        record = run(case, lambda *_: wrong)
        self.assertEqual(record["result"]["decision"], "NEEDS_DATA")
        self.assertIsNone(record["result"]["observed"])
        output = StringIO()
        with redirect_stdout(output):
            show(record)
        self.assertIn("관측 수량 미상", output.getvalue())
        self.assertIn(self.row["text"], output.getvalue())
        self.assertNotIn("관측 0", output.getvalue())
