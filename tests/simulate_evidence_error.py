"""Drop accepted quotes after extraction, without changing normalized amounts."""
import runpy
from unittest.mock import patch

from sandbox.extraction import normalize


def lose_quotes(case, extract):
    normalized, fields = normalize(case, extract)
    for field in fields:
        field["quote"] = None
    return normalized, fields


if __name__ == "__main__":
    print("SIMULATION ONLY | remove quotes after extraction, keep amounts unchanged")
    with patch("sandbox.examples.normalize", lose_quotes):
        runpy.run_module("sandbox.evaluate", run_name="__main__")
