"""Inject a bad normalized receipt in memory to test the evaluation stop condition."""
import re
import runpy
import sys
from unittest.mock import patch

from sandbox.extraction import normalize


def count_plan_as_delivery(case, extract):
    normalized, fields = normalize(case, extract)
    # Deliberately emulate a faulty parser after validation. Only read the note.
    for index, row in enumerate(case["receipts"]):
        match = re.fullmatch(r"([0-9]+)개 검수 예정", row["text"])
        if match:
            qty = int(match[1])
            fields[index].update(qty=qty, quote=row["text"], needs_review=False)
            normalized["receipts"][index]["qty"] = qty
    return normalized, fields


if __name__ == "__main__":
    print("SIMULATION ONLY | deliberately count a planned inspection as a receipt")
    with patch("sandbox.examples.normalize", count_plan_as_delivery), \
            patch.object(sys, "argv", ["sandbox.evaluate", "--pairs"]):
        runpy.run_module("sandbox.evaluate", run_name="__main__")
