"""Compare current CLI output to the published examples in a disposable copy."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from itertools import zip_longest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Only current outputs belong here. Historical runs document earlier rules.
COMMANDS = {
    "demo.txt": "-m sandbox demo",
    "retry.txt": "examples/retry.py",
    "receipt-ids.txt": "examples/receipt_ids.py",
    "planned-balance.txt": "examples/planned_balance.py",
    "baseline.txt": "-m sandbox.evaluate --baseline",
    "results.txt": "-m sandbox.evaluate",
    "korean.txt": "-m sandbox.evaluate --korean",
    "pairs.txt": "-m sandbox.evaluate --pairs",
    "trace.jsonl": "-m sandbox.evaluate --trace",
}


def excerpt(line, column):
    if len(line) <= 160:
        return line
    start = max(0, column - 35)
    end = column + 35
    return ("…" if start else "") + line[start:end] + ("…" if end < len(line) else "")


class Reproduction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(dir=ROOT, prefix=".verify-")
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        home = cls.work / "home"
        home.mkdir()
        cls.env = dict(HOME=str(home), TMPDIR=tmp.name, PYTHONUTF8="1",
                       PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        if "SystemRoot" in os.environ:
            cls.env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(home))
        # No review database, evidence, user settings or bytecode in the copy.
        for folder in ("sandbox", "examples", "tests"):
            shutil.copytree(ROOT / folder, cls.work / folder,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    def check_recording(self, name, command, status):
        proc = subprocess.run([sys.executable, "-S", *command.split()], cwd=self.work,
                              env=self.env, capture_output=True, encoding="utf8")
        self.assertEqual(proc.returncode, status, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertFalse((self.work / ".sandbox").exists())
        saved = (ROOT / "evidence" / name).read_text(encoding="utf8")
        lines = zip_longest(saved.splitlines(True), proc.stdout.splitlines(True), fillvalue="")
        for number, (old, new) in enumerate(lines, 1):
            if old != new:
                # Keep diagnostics legible even for a long JSON Lines record.
                column = next(i for i, (a, b) in enumerate(zip_longest(old, new)) if a != b)
                self.fail(f"evidence/{name}:{number}:{column + 1} saved {excerpt(old, column)!r}, "
                          f"replayed {excerpt(new, column)!r}")

    def test_demonstrations_and_reports(self):
        for name, command in COMMANDS.items():
            with self.subTest(file=name, command=command):
                self.check_recording(name, command, 0)

    def test_intentional_failures(self):
        for fault in ("quantity", "evidence", "observation", "action", "receipt", "quote"):
            with self.subTest(fault=fault):
                self.check_recording(f"{fault}-error.txt", f"-m tests.simulate_{fault}_error", 1)
