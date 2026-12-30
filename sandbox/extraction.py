"""Conservative Korean baseline and a validation boundary for untrusted proposals."""
import re
from typing import Callable

from .matching import RECEIPT_LINK_FIELDS, quantity, requires_text_validation

Extractor = Callable[[str, str], dict]

# Anchor the entire sentence. A substring may be followed by '취소' or '예정'.
COMPLETED_CLAUSE = r"(?P<quote>(?P<qty>[0-9]{1,9})개\s*(?:검수|입고)\s*완료)"
COMPLETED = re.compile(
    COMPLETED_CLAUSE +
    r"(?:,\s*나머지 (?P<planned>[0-9]{1,9})개는 [월화수목금토일]요일 예정)?[.]?"
)
PLANNED_FIRST = re.compile(
    r"(?P<planned>[0-9]{1,9})개는 (?:내일|다음 주|[월화수목금토일]요일) 예정이고 오늘 "
    + COMPLETED_CLAUSE + r"[.]?"
)
DELIVERED = re.compile(
    r"창고에서 (?P<quote>(?P<qty>[0-9]{1,9})개를 모두 받았습니다)[.]?"
)
TIMED_DELIVERY = re.compile(
    r"오늘 (?:오전|오후)에 (?P<quote>(?P<qty>[0-9]{1,9})개 전부 입고(?:됐|되었)습니다)[.]?"
)
INSPECTED = re.compile(
    r"발주한 (?P<ordered>[0-9]{1,9})개 중 "
    r"(?P<quote>(?P<qty>[0-9]{1,9})개를 검수(?:했|하였)습니다)[.]?"
)
# A past plan only counts when the note explicitly confirms full delivery.
PLAN_FULFILLED = re.compile(
    r"예정이었던 (?P<quote>(?P<qty>[0-9]{1,9})개가 오늘 전량 입고(?:됐|되었)습니다)[.]?"
)
RECEIVED_AS_PLANNED = re.compile(
    r"입고 예정이(?:었)?던 (?P<quote>(?P<qty>[0-9]{1,9})개를 오늘 모두 받았습니다)[.]?"
)
# Bind both clauses to the same operation. The negated amount is never evidence.
REPLACEMENT = re.compile(
    r"(?P<old>[0-9]{1,9})개 (?P<operation>입고|검수) 완료가 아니라 "
    r"(?P<quote>(?P<qty>[0-9]{1,9})개 (?P=operation) 완료)입니다[.]?"
)
CONFIRMED = re.compile(
    r"정정합니다[.] (?P<quote>실제 입고는 (?P<qty>[0-9]{1,9})개로 확정됐습니다)[.]?"
)
FINAL_COUNT = re.compile(
    r"수량 정정 후 (?P<quote>최종 (?P<qty>[0-9]{1,9})개 (?:검수|입고) 완료)[.]?"
)


def unknown(key):
    return dict(id=key, qty=None, quote=None, needs_review=True)


def parse(key, found):
    if not found:
        return unknown(key)
    return dict(id=key, qty=int(found["qty"]), quote=found["quote"], needs_review=False)


def baseline(key, text):
    return parse(key, COMPLETED.fullmatch(text.strip()))


def rules(key, text):
    sentence = text.strip()
    for pattern in (COMPLETED, DELIVERED, TIMED_DELIVERY, INSPECTED, PLANNED_FIRST,
                    PLAN_FULFILLED, RECEIVED_AS_PLANNED, REPLACEMENT, CONFIRMED, FINAL_COUNT):
        found = pattern.fullmatch(sentence)
        if found:
            if pattern is REPLACEMENT and int(found["old"]) == int(found["qty"]):
                return unknown(key)
            if pattern is INSPECTED and int(found["qty"]) > int(found["ordered"]):
                return unknown(key)
            return parse(key, found)
    return unknown(key)


def conflicting_plan(text, ordered):
    """Return completed and planned counts if one note alone exceeds the order."""
    if not quantity(ordered) or not isinstance(text, str) or "예정" not in text:
        return None
    sentence = text.strip()
    split = COMPLETED.fullmatch(sentence) or PLANNED_FIRST.fullmatch(sentence)
    if not split:
        return None
    completed, planned = int(split["qty"]), int(split["planned"] or 0)
    # Other receipts may precede the note or fulfill its plan. Never add them
    # to this check, or count the planned units as deliveries.
    if planned > 0 and completed + planned > ordered:
        return completed, planned
    return None


def validate(key, text, proposed, *, ordered=None):
    # Validate the ID, literal span, quantity and surrounding context independently
    # of who supplied the proposal. Unsupported wording always goes to review.
    if (not isinstance(proposed, dict) or set(proposed) != set(unknown(key))
            or proposed["id"] != key or proposed["needs_review"] is not False
            or not quantity(proposed["qty"]) or not isinstance(proposed["quote"], str)
            or proposed["quote"] not in text):
        return unknown(key)
    if proposed != rules(key, text):
        return unknown(key)
    # The extractor only sees the receipt. Check its order reference here.
    inspection = INSPECTED.fullmatch(text.strip())
    if inspection and (not quantity(ordered) or int(inspection["ordered"]) != ordered):
        return unknown(key)
    if conflicting_plan(text, ordered):
        return unknown(key)
    return proposed


def normalize(case, extract: Extractor = rules):
    rows = case.get("receipts")
    if not isinstance(rows, list):
        return case, []
    normalized, trace = [], []
    for row in rows:
        if not requires_text_validation(row):
            normalized.append(row)
            continue
        key, text = row.get("id"), row.get("text")
        fields = unknown(key)
        if isinstance(text, str):
            try:
                fields = validate(key, text, extract(key, text), ordered=case.get("ordered"))
            except (ValueError, TypeError, OSError):
                pass  # malformed response or unavailable extractor
        # Metadata supplied with the source cannot clear a review or replace
        # the literal span obtained by validating the complete sentence.
        if (row.get("needs_review", False) is not False
                or ("quote" in row and row["quote"] != fields["quote"])
                or ("qty" in row and (not quantity(row["qty"]) or row["qty"] != fields["qty"]))):
            fields = unknown(key)
        trace.append(fields)
        links = {field: row[field] for field in RECEIPT_LINK_FIELDS if field in row}
        normalized.append(dict(id=key, qty=fields["qty"], **links))
    return dict(case, receipts=normalized), trace
