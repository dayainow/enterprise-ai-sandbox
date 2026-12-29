"""Conservative Korean baseline and a validation boundary for untrusted proposals."""
import re
from typing import Callable

from .matching import quantity

Extractor = Callable[[str, str], dict]

# Anchor the entire sentence. A substring may be followed by '취소' or '예정'.
COMPLETED = re.compile(
    r"(?P<quote>(?P<qty>[0-9]{1,9})개\s*(?:검수|입고)\s*완료)"
    r"(?:,\s*나머지 [0-9]{1,9}개는 [월화수목금토일]요일 예정)?[.]?"
)


def unknown(key):
    return dict(id=key, qty=None, quote=None, needs_review=True)


def baseline(key, text):
    found = COMPLETED.fullmatch(text.strip())
    if not found:
        return unknown(key)
    return dict(id=key, qty=int(found["qty"]), quote=found["quote"], needs_review=False)


def validate(key, text, proposed):
    # Validate the ID, literal span, quantity and surrounding context independently
    # of who supplied the proposal. Unsupported wording always goes to review.
    if (not isinstance(proposed, dict) or set(proposed) != set(unknown(key))
            or proposed["id"] != key or proposed["needs_review"] is not False
            or not quantity(proposed["qty"]) or not isinstance(proposed["quote"], str)
            or proposed["quote"] not in text):
        return unknown(key)
    if proposed != baseline(key, text):
        return unknown(key)
    return proposed


def normalize(case, extract: Extractor = baseline):
    rows = case.get("receipts")
    if not isinstance(rows, list):
        return case, []
    normalized, trace = [], []
    for row in rows:
        if not isinstance(row, dict) or "text" not in row:
            normalized.append(row)
            continue
        key, text = row.get("id"), row["text"]
        fields = unknown(key)
        if isinstance(text, str):
            try:
                fields = validate(key, text, extract(key, text))
            except (ValueError, TypeError, OSError):
                pass  # malformed response or unavailable extractor
        if "qty" in row and (not quantity(row["qty"]) or row["qty"] != fields["qty"]):
            fields = unknown(key)
        trace.append(fields)
        normalized.append(dict(id=key, qty=fields["qty"]))
    return dict(case, receipts=normalized), trace
