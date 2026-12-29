"""Replay one invoice with the CLI, then challenge the review API directly."""
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sandbox.examples import read
from sandbox.review import SnapshotError, review


def replay():
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".verify-") as tmp:
        work = Path(tmp)
        shutil.copytree(ROOT / "sandbox", work / "sandbox", ignore=shutil.ignore_patterns("__pycache__"))
        (work / "examples/s1").mkdir(parents=True)
        (work / "examples/cases.json").write_text("[]", encoding="utf8")
        (work / "examples/korean").mkdir()
        (work / "examples/korean/cases.json").write_text("[]", encoding="utf8")
        page = work / "examples/s1/receipts.json"
        invoice = work / "examples/s1/invoice.json"
        order = work / "examples/s1/order.json"
        purchase = read("s1/order.json")
        document = read("s1/invoice.json")
        unidentified = {k: v for k, v in document.items() if k != "invoice"}
        initial = read("s1/receipts.json")
        initial["case_id"] = "RETRY"
        partial = dict(initial, snapshot_seq=1, complete=False, source_error="page 2 timeout")
        full = dict(initial, receipts=initial["receipts"] + [{"id": "G2", "qty": 20}])
        conflicting = dict(full, snapshot_seq=4)
        attempts = [
            (partial, document, ["--note", "누락 페이지 재조회 요청"], None),
            (dict(initial, snapshot_seq=3), document, [], None),
            (dict(full, snapshot_seq=2), document, [], "오래된 결과"),
            (dict(full, snapshot_seq=4), unidentified, ["--note", "저장 금지"], "청구번호"),
            (dict(full, snapshot_seq=4, item="B"), dict(document, item="B"), [], "기존 청구"),
            (conflicting, document, [], "JSON 필드 중복"),
            (dict(full, snapshot_seq=4, invoice="INV-18"), document, [], "청구서와 다릅니다"),
            (dict(full, snapshot_seq=4, invoice=document["invoice"]), document, [], None),
        ]
        for snapshot, bill, options, rejection in attempts:
            payload = json.dumps(snapshot)
            if snapshot is conflicting:
                # A dict alone cannot represent both completion flags.
                payload = '{"complete":false,' + payload[1:]
                print("입고 100개 관측 · 조회 완료 표시 false와 true 동시 수신")
            page.write_text(payload, encoding="utf8")
            invoice.write_text(json.dumps(bill), encoding="utf8")
            order.write_text(json.dumps(dict(purchase, item=snapshot["item"])), encoding="utf8")
            seq = snapshot["snapshot_seq"]
            print(f"조회 순번 {seq} · 청구번호", bill.get("invoice", "누락"), "· 품목", snapshot["item"])
            if "invoice" in snapshot:
                print("입고 페이지 청구번호", snapshot["invoice"], "· 전표 합계",
                      sum(row["qty"] for row in snapshot["receipts"]))
            proc = subprocess.run([sys.executable, "-m", "sandbox", "RETRY", *options],
                                  cwd=work, capture_output=True, encoding="utf8")
            if rejection:
                if proc.returncode != 2 or proc.stdout or rejection not in proc.stderr:
                    raise RuntimeError("Expected the invalid submission to be rejected before display")
                print(proc.stderr.strip())
                with closing(sqlite3.connect(work / ".sandbox/review.db")) as db:
                    (row,) = db.execute("SELECT latest, notes FROM reviews").fetchall()
                latest, notes = map(json.loads, row)
                print("저장 유지 | 순번", latest["input"]["snapshot_seq"],
                      "·", latest["result"]["decision"], "· 부족", latest["result"]["gap"],
                      "· 메모", len(notes), "건")
            else:
                proc.check_returncode()
                print(proc.stdout, end="")
        check_mixed_retry(work / ".sandbox/review.db")


def stored_review(path):
    with closing(sqlite3.connect(path)) as db:
        (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        ((head,),) = db.execute("SELECT snapshot FROM snapshot_heads").fetchall()
    return tuple(map(json.loads, (*row, head)))


def check_mixed_retry(path):
    before = stored_review(path)
    first, latest, notes, head = before
    interrupted = dict(first["input"], snapshot_seq=5)
    print("저장 함수 시험 | 조회 5번 시간 초과 · 조회 4번 일치 판정 전달")
    try:
        review(path, interrupted, latest["result"])
    except SnapshotError as error:
        print("저장 거부 |", error)
    else:
        raise RuntimeError("An earlier result was accepted with a new input")
    if stored_review(path) != before:
        raise RuntimeError("A rejected result changed the stored evidence or sequence")
    print("저장 유지 | 순번", head["snapshot_seq"])
    print("저장 기록 | 검토 1건 · 최초", first["result"]["decision"],
          "· 최신", latest["result"]["decision"], "· 메모", len(notes), "건")


if __name__ == "__main__":
    try:
        replay()
    except ValueError as error:
        print(error, file=sys.stderr)
        sys.exit(2)
