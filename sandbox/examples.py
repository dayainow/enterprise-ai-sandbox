import json
from pathlib import Path

from .extraction import normalize, rules
from .matching import connect, match

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def read(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf8"))


def cases(korean=False):
    if not korean:
        yield connect(*(read("s1/" + name + ".json") for name in ("order", "invoice", "receipts")))
    # Independent snapshots reuse document numbers, never the quantities.
    for case in read("korean/cases.json" if korean else "cases.json"):
        if not isinstance(case, dict):
            # Keep the row visible as an invalid ID, including in full evaluation.
            yield {}
            continue
        yield {"po": "PO-17", "invoice": "INV-17", "item": "A", **case}


def run(case, extract=rules):
    normalized, fields = normalize(case, extract)
    result = match(normalized)
    return dict(source=case, extracted=fields, normalized=normalized, result=result)
