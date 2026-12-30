"""Swap two normalized receipts on matched and interrupted queries."""
import runpy
from unittest.mock import patch

from sandbox.extraction import normalize
from sandbox.matching import match, quantity


def swap_quantities(case, extract):
    normalized, fields = normalize(case, extract)
    rows = normalized["receipts"]
    result = match(normalized)
    if (len(rows) == 2 and all(quantity(row.get("qty")) for row in rows)
            and (result["decision"] == "MATCHED" or "incomplete_query" in result["reasons"])):
        first, second = rows
        if __name__ == "__main__":
            print(f"{case['case_id']} | {first['id']} {first['qty']} -> {second['qty']}"
                  f" | {second['id']} {second['qty']} -> {first['qty']}"
                  f" | observed {result['observed']} | {result['decision']}")
        first["qty"], second["qty"] = second["qty"], first["qty"]
    return normalized, fields


def swap_interrupted(case, extract):
    if case.get("source_error") or case.get("complete") is False:
        return swap_quantities(case, extract)
    return normalize(case, extract)


if __name__ == "__main__":
    print("SIMULATION ONLY | swap two normalized receipt quantities, keep totals unchanged")
    with patch("sandbox.examples.normalize", swap_quantities):
        runpy.run_module("sandbox.evaluate", run_name="__main__")
