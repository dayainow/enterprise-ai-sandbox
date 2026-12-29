import argparse
import json
from pathlib import Path

from .matching import connect, match
from .review import review

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def s1():
    return connect(*(json.loads((EXAMPLES / "s1" / (name + ".json")).read_text(encoding="utf8"))
                     for name in ("order", "invoice", "receipts")))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--note", help="추가 입고 전표 확인을 선택하고 메모 기록")
    parser.add_argument("--db", default=".sandbox/review.db")
    args = parser.parse_args()
    case = s1()
    result = match(case)
    state = review(args.db, case, result, args.note)
    print("S1 | {po} · {invoice} · {item} | 발주 {ordered} · 청구 {billed}".format(**case))
    print("G1 | 입고 {received} · {gap}개 부족 | {decision} → {action}".format(**result))
    print("검토함 |", state["status"], state["notes"])


if __name__ == "__main__":
    main()
