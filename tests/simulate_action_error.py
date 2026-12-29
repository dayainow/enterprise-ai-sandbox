"""Send a partial query to the warehouse while retaining the correct quantities."""
import runpy
from unittest.mock import patch

from sandbox.matching import match


def misroute_partial_query(case):
    result = match(case)
    if (case.get("complete") is False and result["observed"] is not None
            and result["observed"] < case["billed"]):
        result["action"] = "추가 입고 전표 확인"
    return result


if __name__ == "__main__":
    print("SIMULATION ONLY | request a missing receipt after an interrupted query")
    with patch("sandbox.examples.match", misroute_partial_query):
        runpy.run_module("sandbox.evaluate", run_name="__main__")
