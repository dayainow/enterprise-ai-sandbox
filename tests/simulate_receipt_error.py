"""Swap two quantities in otherwise matching normalized receipts."""
import runpy
from unittest.mock import patch

from sandbox.extraction import normalize
from sandbox.matching import match


def swap_quantities(case, extract):
    normalized, fields = normalize(case, extract)
    rows = normalized["receipts"]
    if len(rows) == 2 and match(normalized)["decision"] == "MATCHED":
        first, second = rows
        if __name__ == "__main__":
            print(f"{case['case_id']} | {first['id']} {first['qty']} -> {second['qty']}"
                  f" | {second['id']} {second['qty']} -> {first['qty']}"
                  f" | total {first['qty'] + second['qty']}")
        first["qty"], second["qty"] = second["qty"], first["qty"]
    return normalized, fields


if __name__ == "__main__":
    print("SIMULATION ONLY | swap two normalized receipt quantities, keep totals unchanged")
    with patch("sandbox.examples.normalize", swap_quantities):
        runpy.run_module("sandbox.evaluate", run_name="__main__")
