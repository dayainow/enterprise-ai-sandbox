import json
from copy import deepcopy
from pathlib import Path

from .extraction import normalize, rules
from .matching import connect, match

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def read(name, *, recovery="원자료를 확인하세요."):
    def unique_fields(pairs):
        # Check each object before dict construction can hide a conflicting value.
        fields = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError(f"{name} | JSON 필드 중복 {json.dumps(key)}. 원자료를 확인하세요.")
            fields[key] = value
        return fields

    try:
        return json.loads((EXAMPLES / name).read_text(encoding="utf8"), object_pairs_hook=unique_fields)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError(f"{name} | 파일을 읽을 수 없습니다. {recovery}") from None


def cases(korean=False):
    if not korean:
        yield connect(read("s1/order.json"), read("s1/invoice.json"),
                      read("s1/receipts.json", recovery="입고 내역 재조회가 필요합니다."))
    # CLI rows represent documents. Preserve missing identifiers as unknown
    # even when all three are absent, so they cannot borrow another review.
    for case in read("korean/cases.json" if korean else "cases.json"):
        if not isinstance(case, dict):
            # Keep the row visible as an invalid ID, including in full evaluation.
            yield {}
            continue
        yield {"po": None, "invoice": None, "item": None, **case}


def run(case, extract=rules):
    # A faulty normalizer must not be able to rewrite its own source evidence.
    normalized, fields = normalize(deepcopy(case), extract)
    result = match(normalized)
    return dict(source=case, extracted=fields, normalized=normalized, result=result)
