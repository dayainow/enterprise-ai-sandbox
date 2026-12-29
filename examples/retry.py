"""Run the real CLI against two snapshots of one invoice in a disposable copy."""
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def replay():
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".verify-") as tmp:
        work = Path(tmp)
        shutil.copytree(ROOT / "sandbox", work / "sandbox", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "examples/s1", work / "examples/s1")
        (work / "examples/cases.json").write_text("[]", encoding="utf8")
        page = work / "examples/s1/receipts.json"
        initial = json.loads(page.read_text(encoding="utf8"))
        initial["case_id"] = "RETRY"
        partial = dict(initial, complete=False, source_error="page 2 timeout")
        full = dict(initial, receipts=initial["receipts"] + [{"id": "G2", "qty": 20}])
        for snapshot, options in [(partial, ["--note", "누락 페이지 재조회 요청"]), (full, [])]:
            page.write_text(json.dumps(snapshot), encoding="utf8")
            subprocess.run([sys.executable, "-m", "sandbox", "RETRY", *options],
                           cwd=work, check=True)
        with closing(sqlite3.connect(work / ".sandbox/review.db")) as db:
            (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        first, latest, notes = map(json.loads, row)
        print("저장 기록 | 검토 1건 · 최초", first["result"]["decision"],
              "· 최신", latest["result"]["decision"], "· 메모", len(notes), "건")


if __name__ == "__main__":
    replay()
