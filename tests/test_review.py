import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sandbox.examples import cases, run
from sandbox.review import review


class Review(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.db"
        self.first = next(cases())

    def save(self, case, note=None):
        return review(self.db, case, run(case)["result"], note)

    def test_retry_same_invoice(self):
        memo = "추가 전표 요청"
        initial = self.save(self.first, memo)
        self.save(self.first, memo)
        self.assertEqual(self.save(self.first), initial)
        self.assertEqual(initial["notes"], [{"action": "추가 입고 전표 확인", "memo": memo}])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reviews").fetchone()[0], 1)

    def test_keep_original_after_update(self):
        initial = self.save(self.first, "문의")
        later = self.save(dict(self.first, complete=False), "재조회")
        self.assertEqual(later["first"], initial["first"])
        self.assertEqual(later["first"]["result"]["gap"], 20)
        self.assertEqual(len(later["notes"]), 2)

    def test_scenarios_are_isolated(self):
        self.save(self.first, "문의")
        for key in ("invoice", "case_id"):
            self.assertEqual(self.save(dict(self.first, **{key: "other"}))["notes"], [])

    def test_match_never_opens_a_review(self):
        full = dict(self.first, receipts=[dict(id="F", qty=100)])
        self.assertIsNone(self.save(full))
        self.assertFalse(self.db.exists())
        self.save(self.first, "문의")
        self.assertIsNone(self.save(dict(full, case_id="other")))
        self.assertIsNone(self.save(dict(full, invoice="other")))
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT latest FROM reviews").fetchall()
        self.assertEqual(json.loads(row[0])["result"]["decision"], "HOLD")

    def test_successful_retry_preserves_buyer_and_original_timeout(self):
        first = self.save(dict(self.first, complete=False, source_error="timeout"), "재조회 요청")
        full = dict(self.first, receipts=self.first["receipts"] + [dict(id="F", qty=20)])
        self.assertEqual(self.save(full), first)
        self.assertEqual(self.save(full), first)
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        original, latest, notes = map(json.loads, row)
        self.assertEqual(original["input"]["source_error"], "timeout")
        self.assertIsNone(original["result"]["received"])
        self.assertEqual(latest["result"]["decision"], "MATCHED")
        self.assertEqual(latest["result"]["received"], 100)
        self.assertEqual(latest["input"], full)
        self.assertEqual(notes, [{"action": "입고 내역 재조회", "memo": "재조회 요청"}])
        reopened = self.save(self.first)
        self.assertEqual(reopened, first)
        with closing(sqlite3.connect(self.db)) as db:
            latest, = db.execute("SELECT latest FROM reviews").fetchone()
        self.assertEqual(json.loads(latest)["result"]["decision"], "HOLD")

    def test_cli_retry_updates_existing_record(self):
        root = Path(__file__).resolve().parents[1]
        output = subprocess.check_output([sys.executable, "examples/retry.py"], cwd=root,
                                         encoding="utf8")
        self.assertIn("최초 NEEDS_DATA · 최신 MATCHED · 메모 1 건", output)
        self.assertEqual(output.count("누락 페이지 재조회 요청"), 2)
        self.assertEqual(output.count("page 2 timeout"), 2)
        self.assertEqual(output, (root / "evidence/retry.txt").read_text(encoding="utf8"))
