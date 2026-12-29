"""Reproduce a misleading subtotal without changing any final decision."""
import runpy
from unittest.mock import patch

from sandbox.matching import match


def include_disputed_quantity(case):
    result = match(case)
    rows = case["receipts"]
    unresolved = {row["id"] for row in rows if row.get("qty") is None}
    disputed = {row["id"]: row["qty"] for row in rows
                if row["id"] in unresolved and row.get("qty") is not None}
    if disputed:
        result["observed"] = (result["observed"] or 0) + sum(disputed.values())
    return result


if __name__ == "__main__":
    print("SIMULATION ONLY | add disputed quantities back to the observed subtotal")
    with patch("sandbox.examples.match", include_disputed_quantity):
        runpy.run_module("sandbox.evaluate", run_name="__main__")
