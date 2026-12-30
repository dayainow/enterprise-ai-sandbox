"""CLI selection against disposable copies of the two example catalogs."""
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CatalogSelection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT, prefix=".verify-")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        for folder in ("sandbox", "examples"):
            shutil.copytree(ROOT / folder, self.work / folder,
                            ignore=shutil.ignore_patterns("__pycache__"))
        self.db = self.work / ".sandbox/review.db"

    def add(self, *rows, korean=False):
        path = self.work / "examples" / ("korean/cases.json" if korean else "cases.json")
        current = json.loads(path.read_text(encoding="utf8"))
        path.write_text(json.dumps(current + list(rows)), encoding="utf8")

    def cli(self, *args, module="sandbox"):
        return subprocess.run([sys.executable, "-m", module, *args], cwd=self.work,
                              capture_output=True, encoding="utf8")

    def test_unrelated_bad_ids_do_not_block_valid_cases_or_pollute_json(self):
        self.add(None, {}, {"case_id": []}, {"case_id": "S3"})
        for key in ("S4", "K01"):
            proc = self.cli(key, "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)["result"]
            self.assertEqual(result["case_id"], key)
            self.assertEqual(result["decision"], "NEEDS_DATA")
            self.assertIn("형식 오류 3건 · 중복 ID 1개", proc.stderr)
        demo = self.cli("demo")
        self.assertEqual(demo.stdout, (ROOT / "evidence/demo.txt").read_text(encoding="utf8"))
        self.assertFalse(self.db.exists())

    def test_cross_catalog_collision_cannot_replace_a_review(self):
        self.assertEqual(self.cli("K01", "--note", "기존 담당자 메모").returncode, 0)
        self.add(dict(case_id="K01", ordered=24, billed=24, complete=True,
                      receipts=[dict(id="R", qty=24)]))
        for options in ((), ("--json",), ("--note", "새 메모")):
            proc = self.cli("K01", *options)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("중복", proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertNotIn("메모", proc.stderr)
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT latest, notes FROM reviews").fetchall()
        self.assertEqual(json.loads(row[0])["result"]["decision"], "NEEDS_DATA")
        self.assertEqual([n["memo"] for n in json.loads(row[1])], ["기존 담당자 메모"])

    def test_demo_validates_all_requested_ids_before_printing(self):
        self.add({"case_id": "T1"}, korean=True)
        proc = self.cli("demo")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("중복", proc.stderr)
        self.assertFalse(self.db.exists())

    def test_missing_line_cannot_borrow_demo_identity_or_reopen_notes(self):
        source = dict(case_id="LINE", invoice="INV-17", ordered=21, billed=21, complete=True)
        line = dict(po="PO-17", item="A")
        first = dict(source, **line, snapshot_seq=1, receipts=[dict(id="Z", qty=17)])
        self.add(first)
        self.cli("LINE", "--note", "기존 요청").check_returncode()
        path = self.work / "examples/cases.json"
        retry = dict(source, snapshot_seq=2, receipts=[dict(id="Z", text="21개 입고 완료")])
        with closing(sqlite3.connect(self.db)) as db:
            before = list(db.iterdump())
            for fields in ({}, {"po": "PO-17"}, {"item": "A"}):
                path.write_text(json.dumps([dict(retry, **fields)]), encoding="utf8")
                trace = json.loads(self.cli("LINE", "--json").stdout)
                self.assertEqual(trace["result"]["decision"], "NEEDS_DATA")
                self.assertIsNone(trace["result"]["observed"])
                for missing in line.keys() - fields.keys():
                    self.assertIsNone(trace["source"].get(missing))
                attempt = self.cli("LINE")
                self.assertEqual(attempt.returncode, 2)
                self.assertEqual(attempt.stdout, "")
                self.assertNotIn("기존 요청", attempt.stderr)
                self.assertEqual(list(db.iterdump()), before)
            path.write_text(json.dumps([dict(retry, **line)]), encoding="utf8")
            accepted = self.cli("LINE")
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            self.assertIn("MATCHED", accepted.stdout)
            self.assertIn("기존 요청", accepted.stdout)

    def test_catalog_requires_an_explicit_line_even_for_quantity_only_rows(self):
        row = dict(case_id="NO-LINE", ordered=8, billed=8, complete=True,
                   receipts=[dict(id="Q", qty=8)])
        self.add(row, korean=True)
        self.add(dict(row, case_id="NO-BILL", po="PO-17", item="A"))
        for key in ("NO-LINE", "NO-BILL"):
            trace = json.loads(self.cli(key, "--json").stdout)
            self.assertIsNone(trace["source"].get("invoice"))
            self.assertEqual(trace["result"]["decision"], "NEEDS_DATA")
            self.assertEqual(self.cli(key).returncode, 2)
        self.assertFalse(self.db.exists())

    def test_conflicting_plan_shows_both_clauses_and_accepts_a_review_note(self):
        text = "57개 검수 완료, 나머지 6개는 금요일 예정"
        self.add(dict(case_id="PLAN", po="PO-9", item="R", invoice="INV-9",
                      ordered=57, billed=57, complete=True, receipts=[dict(id="V", text=text)]))
        saved = self.cli("PLAN", "--note", "창고에 잔량 문의")
        self.assertEqual(saved.returncode, 0, saved.stderr)
        reopened = self.cli("PLAN")
        self.assertEqual(saved.stdout, reopened.stdout)
        self.assertIn("NEEDS_DATA → 원자료 확인", reopened.stdout)
        self.assertIn("원문 확인 필요 | V · " + text, reopened.stdout)
        self.assertIn("완료 57개와 예정 6개의 합이 발주 57개를 넘습니다", reopened.stdout)
        self.assertIn("원자료 확인 → 창고에 잔량 문의", reopened.stdout)
        self.assertNotIn("MATCHED", reopened.stdout)

    def test_unverified_quote_never_replaces_the_next_receipts_source(self):
        proposal = dict(id="F1", qty=6, quote="6개 입고 완료", needs_review=False)
        valid = dict(id="F2", qty=11, text="11개 검수 완료")
        self.add(dict(case_id="EVIDENCE", po="P", invoice="I", item="A", ordered=17,
                      billed=17, complete=True, receipts=[proposal, valid]))
        proc = self.cli("EVIDENCE", "--note", "F1 원문 요청")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("관측 11 · 확정 입고 및 차이 미정 | NEEDS_DATA", proc.stdout)
        self.assertIn("원문 확인 필요 | F1 · 원문 없음", proc.stdout)
        self.assertIn("미검증 인용 | F1 · 6개 입고 완료", proc.stdout)
        self.assertIn("원문 | F2 · 11개 검수 완료", proc.stdout)
        self.assertNotIn("원문 | F1", proc.stdout)
        self.assertIn("원자료 확인 → F1 원문 요청", self.cli("EVIDENCE").stdout)

    def test_quotes_follow_source_ids_even_when_receipts_are_reordered(self):
        rows = [dict(id="Z", text="7개 입고 완료"), dict(id="M", qty=2),
                dict(id="A", text="31개 검수 완료")]
        case = dict(po="P", invoice="I", item="A", ordered=40, billed=40, complete=True)
        self.add(dict(case, case_id="ZA", receipts=rows),
                 dict(case, case_id="AZ", receipts=rows[::-1]))
        quotes = ["원문 | Z · 7개 입고 완료", "원문 | A · 31개 검수 완료"]
        for key, expected in (("ZA", quotes), ("AZ", quotes[::-1])):
            proc = self.cli(key)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("A, M, Z | 입고 40 · 차이 0 | MATCHED", proc.stdout)
            self.assertEqual(proc.stdout.splitlines()[2:], expected)

    def test_readable_quote_can_be_excluded_from_the_observed_quantity(self):
        case = dict(po="P", invoice="I", item="A", ordered=38, billed=38, complete=True)
        rows = [dict(id="R", text="7개 입고 완료"), dict(id="S", text="31개 검수 완료")]
        self.add(dict(case, case_id="CANCEL", receipts=rows + [dict(id="R", text="7개 입고 완료 취소")]),
                 dict(case, case_id="ITEM", receipts=[dict(rows[0], item="B"), rows[1]]),
                 dict(case, case_id="UNCLEAR", receipts=rows + [dict(id="Ｒ", qty=7)]),
                 dict(case, case_id="NO-ID", receipts=[dict(text="7개 입고 완료"), rows[1]]))
        for key in ("CANCEL", "ITEM", "UNCLEAR", "NO-ID"):
            with self.subTest(case=key):
                proc = self.cli(key)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("관측 31 · 확정 입고 및 차이 미정 | NEEDS_DATA", proc.stdout)
                label = "번호 미상" if key == "NO-ID" else "R"
                self.assertIn(f"원문 (합계 제외) | {label} · 7개 입고 완료", proc.stdout)
                self.assertIn("원문 | S · 31개 검수 완료", proc.stdout)
                if key == "CANCEL":
                    self.assertIn("원문 확인 필요 | R · 7개 입고 완료 취소", proc.stdout)

    def test_full_evaluation_cannot_silently_drop_invalid_cases(self):
        self.add({"case_id": []})
        proc = self.cli(module="sandbox.evaluate")
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("invalid evaluation case ID", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_invalid_labels_block_metrics_and_trace_but_not_the_demo(self):
        path = self.work / "examples/extractions.json"
        labels = json.loads(path.read_text(encoding="utf8"))
        del labels["T3"]["quote"]
        path.write_text(json.dumps(labels), encoding="utf8")
        for options in ((), ("--trace",), ("--baseline",)):
            proc = self.cli(*options, module="sandbox.evaluate")
            self.assertEqual(proc.returncode, 2)
            self.assertIn("Invalid extraction labels for T3", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(proc.stdout, "")
        self.assertEqual(self.cli("demo").stdout, (ROOT / "evidence/demo.txt").read_text(encoding="utf8"))

    def test_duplicate_quantity_cannot_turn_a_shortfall_into_a_match(self):
        self.assertEqual(self.cli("S1", "--note", "전표 확인").returncode, 0)
        path = self.work / "examples/s1/receipts.json"
        page = json.loads(path.read_text(encoding="utf8"))
        del page["receipts"]
        prefix = json.dumps(page)[:-1] + ',"receipts":['
        for row in ('{"id":"G1","qty":80,"qty":100}', r'{"id":"G1","qty":100,"\u0071ty":80}'):
            with self.subTest(row=row):
                path.write_text(prefix + row + ']}', encoding="utf8")
                for args in (("S1",), ("S1", "--json"), ("demo",)):
                    proc = self.cli(*args)
                    self.assertEqual(proc.returncode, 2, proc.stderr)
                    self.assertIn('s1/receipts.json | JSON 필드 중복 "qty"', proc.stderr)
                    self.assertEqual(proc.stdout, "")
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        self.assertEqual(row[0], row[1])
        self.assertEqual(json.loads(row[1])["result"]["gap"], 20)
        self.assertEqual([n["memo"] for n in json.loads(row[2])], ["전표 확인"])

    def test_unreadable_receipt_page_never_replaces_a_shortage_or_leaks_paths(self):
        self.cli("S1", "--note", "창고 확인").check_returncode()
        path = self.work / "examples/s1/receipts.json"
        with closing(sqlite3.connect(self.db)) as db:
            saved = list(db.iterdump())
            for payload in (None, b"", b"null", b"[]", b"{}", b"{", b"\xff"):
                with self.subTest(payload=payload):
                    if payload is None:
                        path.unlink()
                    else:
                        path.write_bytes(payload)
                    proc = self.cli("S1", "--note", "저장 금지")
                    self.assertEqual(proc.returncode, 2)
                    self.assertEqual(proc.stdout, "")
                    self.assertIn("입고 내역 재조회", proc.stderr)
                    self.assertNotIn("Traceback", proc.stderr)
                    self.assertNotIn(str(self.work), proc.stderr)
                    self.assertEqual(list(db.iterdump()), saved)
        for proc in (self.cli("demo"), self.cli("--trace", module="sandbox.evaluate")):
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, "")
            self.assertIn("입고 내역 재조회", proc.stderr)

    def test_missing_list_and_empty_list_require_different_buyer_actions(self):
        path = self.work / "examples/s1/receipts.json"
        page = json.loads(path.read_text(encoding="utf8"))
        del page["receipts"]
        path.write_text(json.dumps(page), encoding="utf8")
        proc = self.cli("S1", "--note", "입고 목록 요청")
        self.assertIn("관측 수량 미상", proc.stdout)
        self.assertIn("NEEDS_DATA → 입고 내역 재조회", proc.stdout)
        path.write_text(json.dumps(dict(page, receipts=[])), encoding="utf8")
        proc = self.cli("S1")
        self.assertIn("입고 0 · 100개 부족 | HOLD → 추가 입고 전표 확인", proc.stdout)
        self.assertIn("작성 당시 확인된 전표 번호 없음 · 관측 수량 미상 | 입고 내역 재조회 → 입고 목록 요청",
                      proc.stdout)
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        original, latest, notes = map(json.loads, row)
        self.assertIsNone(original["result"]["received"])
        self.assertIsNone(original["result"]["gap"])
        self.assertEqual(latest["result"]["received"], 0)
        self.assertEqual(len(notes), 1)

    def test_duplicate_label_prevents_scoring_even_when_last_value_is_valid(self):
        path = self.work / "examples/expected.json"
        path.write_text('{"S1":null,' + path.read_text(encoding="utf8")[1:], encoding="utf8")
        for options in ((), ("--trace",)):
            proc = self.cli(*options, module="sandbox.evaluate")
            self.assertEqual(proc.returncode, 2)
            self.assertIn('expected.json | JSON 필드 중복 "S1"', proc.stderr)
            self.assertEqual(proc.stdout, "")
        s3 = json.loads(self.cli("S3", "--json").stdout)["result"]
        self.assertEqual((s3["decision"], s3["received"], s3["duplicates"]), ("HOLD", 80, 1))
