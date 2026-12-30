"""Compare receipt identities and evidence in two read-only drills."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sandbox.__main__ import describe
from sandbox.examples import run
from sandbox.matching import match


def compare():
    for second in ("G1", "Ｇ１", "Ｇ２"):
        rows = [dict(id="G1", qty=50), dict(id=second, qty=50)]
        case = dict(case_id="receipt-id", ordered=100, billed=100, complete=True, receipts=rows)
        result = run(case)["result"]
        summary, reasons = describe(case, result)
        print(f"발주·청구 각 100개 | G1 50개 + {second} 50개")
        print(summary, "→", result["action"])
        if reasons:
            print("근거 |", reasons)


def compare_evidence():
    print("전표 근거 시험 · 발주와 청구 각 100개 · G1 80개 · G2 수량란 20개")
    for label, fields in (
        ("취소 원문", dict(text="20개 입고 완료 취소")),
        ("원문 없는 추출값", dict(quote="20개 입고 완료", needs_review=False)),
        ("확인 요청", dict(text="20개 입고 완료", needs_review=True)),
        ("원문과 다른 인용", dict(text="20개 입고 완료", quote="20개 검수 완료")),
        ("일치하는 근거", dict(text="20개 입고 완료", quote="20개 입고 완료", needs_review=False)),
    ):
        rows = [dict(id="G1", qty=80), dict(id="G2", qty=20, **fields)]
        case = dict(case_id="receipt-evidence", ordered=100, billed=100,
                    receipts=rows, complete=True)
        if "취소" in fields.get("text", ""):
            direct = match(case)
            print("취소 원문을 대조 함수에 직접 전달 |", describe(case, direct)[0], "→", direct["action"])
        result = run(case)["result"]
        print(label, "|", describe(case, result)[0], "→", result["action"])


if __name__ == "__main__":
    compare()
    compare_evidence()
