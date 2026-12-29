"""Compare three spellings of the second receipt in a read-only drill."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sandbox.__main__ import describe
from sandbox.examples import run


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


if __name__ == "__main__":
    compare()
