"""Replay one invoice out of order in a disposable copy using the real CLI."""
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
        partial = dict(initial, snapshot_seq=1, complete=False, source_error="page 2 timeout")
        full = dict(initial, receipts=initial["receipts"] + [{"id": "G2", "qty": 20}])
        for snapshot, options in [(partial, ["--note", "누락 페이지 재조회 요청"]),
                                  (dict(initial, snapshot_seq=3), []),
                                  (dict(full, snapshot_seq=2), []),
                                  (dict(full, snapshot_seq=4), [])]:
            page.write_text(json.dumps(snapshot), encoding="utf8")
            seq = snapshot["snapshot_seq"]
            print(f"조회 순번 {seq}")
            proc = subprocess.run([sys.executable, "-m", "sandbox", "RETRY", *options],
                                  cwd=work, capture_output=True, encoding="utf8")
            if seq == 2:
                if proc.returncode != 2 or proc.stdout or "오래된 결과" not in proc.stderr:
                    raise RuntimeError("Expected the stale match to be rejected before display")
                print(proc.stderr.strip())
                with closing(sqlite3.connect(work / ".sandbox/review.db")) as db:
                    latest = json.loads(db.execute("SELECT latest FROM reviews").fetchone()[0])
                print("저장 유지 | 순번", latest["input"]["snapshot_seq"],
                      "·", latest["result"]["decision"], "· 부족", latest["result"]["gap"])
            else:
                proc.check_returncode()
                print(proc.stdout, end="")
        with closing(sqlite3.connect(work / ".sandbox/review.db")) as db:
            (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        first, latest, notes = map(json.loads, row)
        print("저장 기록 | 검토 1건 · 최초", first["result"]["decision"],
              "· 최신", latest["result"]["decision"], "· 메모", len(notes), "건")


if __name__ == "__main__":
    replay()
