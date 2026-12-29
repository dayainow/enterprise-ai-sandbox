"""Lose accepted quotes and an interrupted query's receipt IDs, preserving amounts."""
import runpy
from unittest.mock import patch

from sandbox.extraction import normalize
from sandbox.matching import match


def lose_quotes(case, extract):
    normalized, fields = normalize(case, extract)
    for field in fields:
        field["quote"] = None
    return normalized, fields


def lose_partial_ids(case):
    result = match(case)
    if case.get("complete") is False and case.get("source_error"):
        result["evidence_ids"] = []
    return result


if __name__ == "__main__":
    print("SIMULATION ONLY | remove quotes and interrupted query IDs, keep amounts unchanged")
    with patch("sandbox.examples.normalize", lose_quotes), \
            patch("sandbox.examples.match", lose_partial_ids):
        runpy.run_module("sandbox.evaluate", run_name="__main__")
