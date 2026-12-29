import sqlite3
import tempfile
import unittest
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
