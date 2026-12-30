"""Compare independent receipts against one synthetic 100-unit order."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sandbox.__main__ import describe
from sandbox.examples import run


def show_case(label, text, complete, extra_qty=None):
    rows = [dict(id="G1", text=text)]
    if extra_qty is not None:
        rows.append(dict(id="G2", qty=extra_qty))
    case = dict(case_id=label, po="PO-17", invoice="INV-17", item="A",
                ordered=100, billed=100, complete=complete, receipts=rows)
    result = run(case)["result"]
    summary, _ = describe(case, result)
    print(label, "|", text if extra_qty is None else "G1 " + text)
    print(summary, "→", result["action"])


def compare():
    partial = "80개 검수 완료, 나머지 20개는 금요일 예정"
    conflict = "100개 검수 완료, 나머지 20개는 금요일 예정"
    print("독립 사례 · 발주와 청구 각 100개")
    for label, text, complete in (
        ("부분 입고", partial, True),
        ("조회 중단", partial, False),
        ("전량 입고", "100개 검수 완료", True),
        ("잔량 모순", conflict, True),
        ("예정 먼저", "20개는 금요일 예정이고 오늘 100개 검수 완료", True),
        ("모순과 조회 중단", conflict, False),
    ):
        show_case(label, text, complete)


def compare_split():
    print("분할 입고 · 발주와 청구 각 100개 · 별도 전표 G2에 20개 입고")
    conflict = "80개 검수 완료, 나머지 30개는 금요일 예정"
    for label, text, complete in (
        ("정상 분할", "80개 검수 완료, 나머지 20개는 금요일 예정", True),
        ("잔량 초과", conflict, True),
        ("예정 먼저", "30개는 금요일 예정이고 오늘 80개 검수 완료", True),
        ("잔량 초과와 조회 중단", conflict, False),
    ):
        show_case(label, text, complete, extra_qty=20)


if __name__ == "__main__":
    compare()
    compare_split()
