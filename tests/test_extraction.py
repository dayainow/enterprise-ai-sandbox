import unittest

from sandbox.examples import run
from sandbox.extraction import baseline


class Extraction(unittest.TestCase):
    def setUp(self):
        self.row = dict(id="A-22", text="8개 검수 완료, 나머지 2개는 수요일 예정")
        self.case = dict(case_id="new", ordered=10, billed=10, complete=True, receipts=[self.row])

    def test_future_quantity_is_excluded(self):
        record = run(self.case)
        self.assertEqual(record["extracted"][0]["quote"], "8개 검수 완료")
        self.assertEqual(record["result"]["gap"], 2)
        self.assertEqual(record["result"]["decision"], "HOLD")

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

    def test_unreadable_correction_shows_source_instead_of_zero(self):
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
