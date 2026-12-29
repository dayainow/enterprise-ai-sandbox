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
