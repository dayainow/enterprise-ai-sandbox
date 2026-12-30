"""Replay one invoice with the CLI, then challenge the review API directly."""
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from functools import partial
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sandbox.__main__ import describe
from sandbox.examples import read, run
from sandbox.extraction import baseline
from sandbox.matching import connect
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
        check_same_input(work, purchase, document, initial)
        check_repeated_note(work, initial)
        check_repeated_note(work, initial, numbered=False)
        check_missing_line(work)
        check_missing_page(work, initial)


def check_missing_page(work, initial):
    print("\n입고 조회 시험 | 청구 100개")
    page = work / "examples/s1/receipts.json"
    source = dict(initial, case_id="PAGE")
    del source["receipts"]
    for label, data in (("페이지 없음", None), ("목록 누락", source),
                        ("빈 목록 · 시간 초과", dict(source, receipts=[], source_error="timeout")),
                        ("빈 목록 · 조회 완료", dict(source, receipts=[])),
                        ("0개 전표 · 조회 완료", dict(source, receipts=[dict(id="G1", qty=0)]))):
        if data is None:
            page.unlink()
        else:
            page.write_text(json.dumps(data), encoding="utf8")
        proc = subprocess.run([sys.executable, "-m", "sandbox", "PAGE", "--json"],
                              cwd=work, capture_output=True, encoding="utf8")
        if data is None:
            if proc.returncode != 2 or proc.stdout or "입고 내역 재조회" not in proc.stderr:
                raise RuntimeError("Missing page did not stop the query cleanly")
            print(label, "| 종료", proc.returncode, "·", proc.stderr.strip())
        else:
            proc.check_returncode()
            result = json.loads(proc.stdout)["result"]
            summary, _ = describe(data, result)
            print(label, "|", summary, "→", result["action"])


def check_missing_line(work):
    print("\n거래 연결 시험 | 조회 1번은 20개 부족 · 조회 2번은 발주번호와 품목 누락")
    path = work / "line.db"
    catalog = work / "examples/cases.json"
    command = [sys.executable, "-m", "sandbox", "LINE", "--db", path.name]
    case = dict(case_id="LINE", invoice="INV-17", ordered=100, billed=100, complete=True)
    line = dict(po="PO-17", item="A")
    initial = dict(case, **line, snapshot_seq=1, receipts=[dict(id="G1", qty=80)])
    catalog.write_text(json.dumps([initial]), encoding="utf8")
    memo = "창고에 20개 확인 요청"
    subprocess.check_output([*command, "--note", memo], cwd=work)
    partial = dict(case, snapshot_seq=2, receipts=[dict(id="G1", qty=100)])
    catalog.write_text(json.dumps([partial]), encoding="utf8")
    trace = json.loads(subprocess.check_output([*command, "--json"], cwd=work))
    print("청구 INV-17 · 전표 100개 | 판정", trace["result"]["decision"],
          "· 발주번호", trace["source"].get("po") or "미상", "· 품목", trace["source"].get("item") or "미상")
    proc = subprocess.run(command, cwd=work, capture_output=True, encoding="utf8")
    _, latest, notes, head = stored_review(path)
    print("저장 명령 종료", proc.returncode, "· 기존 메모 표시", "예" if memo in proc.stdout else "아니요")
    print("저장 기록 | 순번", head["snapshot_seq"], "·", latest["result"]["decision"], "· 메모", len(notes), "건")
    catalog.write_text(json.dumps([dict(partial, **line)]), encoding="utf8")
    restored = json.loads(subprocess.check_output([*command, "--json"], cwd=work))
    print("발주번호와 품목 복구 후 읽기 전용 판정 |", restored["result"]["decision"])


def check_repeated_note(work, initial, *, numbered=True):
    if numbered:
        print("\n같은 메모 재전송 | 시간 초과 두 번 뒤 조회 완료")
    else:
        print("\n순번 없는 조회 | 자료를 먼저 열고 같은 재조회 요청을 두 번씩 저장")
    key = "NOTES" if numbered else "NOSEQ"
    path = work / f"{key}.db"
    page = work / "examples/s1/receipts.json"
    command = [sys.executable, "-m", "sandbox", key, "--db", path.name]
    source = dict(initial, case_id=key)
    for seq, qty in ((0, 80), (1, 90)):
        partial_page = dict(source, complete=False, source_error="timeout",
                            receipts=[dict(id="G1", qty=qty)])
        if numbered:
            partial_page["snapshot_seq"] = seq
        page.write_text(json.dumps(partial_page), encoding="utf8")
        if not numbered:
            subprocess.check_output(command, cwd=work)
        counts = []
        for _ in range(2):
            subprocess.check_output([*command, "--note", "누락 페이지 확인 요청"], cwd=work)
            _, latest, notes, _ = stored_review(path)
            counts.append(len(notes))
        print("조회", seq if numbered else "순번 없음", "· 관측", latest["result"]["observed"],
              "· 저장 직후 메모", counts[0], "건 · 재전송 후", counts[1], "건")
    completed = dict(source, receipts=[dict(id="G1", qty=90)])
    if numbered:
        completed["snapshot_seq"] = 2
        # The middle observation must still be visible after a later receipt.
        completed["receipts"].append(dict(id="G2", qty=5))
    page.write_text(json.dumps(completed), encoding="utf8")
    print(subprocess.check_output(command, cwd=work, encoding="utf8"), end="")


def check_same_input(work, purchase, bill, initial):
    print("\n별도 모의 시험 | 같은 입고 자료에 기준선과 현행 규칙을 순서대로 적용")
    path = work / "comparison.db"
    page = dict(initial, case_id="SAME", snapshot_seq=1, complete=False, source_error="timeout")
    interrupted = connect(purchase, bill, page)
    review(path, interrupted, run(interrupted)["result"], "두 번째 페이지 확인")
    page = dict(initial, case_id="SAME", snapshot_seq=2,
                receipts=initial["receipts"] + [dict(id="G2", text="오늘 오전에 20개 전부 입고됐습니다.")])
    case = connect(purchase, bill, page)
    # Simulate the earlier reader inside this disposable review only.
    earlier = partial(run, extract=baseline)
    with patch("sandbox.review.run", earlier):
        review(path, case, earlier(case)["result"], "G2 원문 확인 요청")
    first, old, notes, head = stored_review(path)
    (work / "examples/s1/receipts.json").write_text(json.dumps(page), encoding="utf8")
    command = [sys.executable, "-m", "sandbox", "SAME", "--db", path.name]
    output = subprocess.check_output(command, cwd=work, encoding="utf8")
    print(output, end="")
    if subprocess.check_output(command, cwd=work, encoding="utf8") != output:
        raise RuntimeError("Reopening changed the comparison")
    original, latest, saved, current = stored_review(path)
    if ((first, notes, head) != (original, saved, current)
            or latest.get("snapshot_first_result") != old["result"]
            or latest["result"]["decision"] != "MATCHED"):
        raise RuntimeError("The original decision, prior reading or notes did not survive")
    print("다시 열기 | 조회 순번", current["snapshot_seq"], "유지 · 최초 판정과 메모", len(saved), "건 보존")


def stored_review(path):
    with closing(sqlite3.connect(path)) as db:
        (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        heads = db.execute("SELECT snapshot FROM snapshot_heads").fetchall()
    if len(heads) > 1:
        raise RuntimeError("Expected at most one snapshot for the review")
    return (*map(json.loads, row), json.loads(heads[0][0]) if heads else None)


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
