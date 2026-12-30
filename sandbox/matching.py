"""Single-line three-way match. Never turn a partial observation into a total."""
import unicodedata
from collections import defaultdict

RECEIPT_LINK_FIELDS = ("po", "item", "invoice")
INVOICE_REFERENCES = ("order_invoice", "page_invoice")


def identifier(value):
    return isinstance(value, str) and bool(value) and value.isprintable() and value == value.strip()


def quantity(value):
    return type(value) is int and value >= 0


def requires_text_validation(row):
    """Raw notes and extractor proposals are not verified numeric receipts."""
    return isinstance(row, dict) and any(k in row for k in ("text", "quote", "needs_review"))


def ambiguous_receipt_ids(ids):
    """Use compatibility equivalence to flag uncertainty, never to merge receipts."""
    spellings = defaultdict(set)
    for key in ids:
        spellings[unicodedata.normalize("NFKC", key)].add(key)
    return {key for group in spellings.values() if len(group) > 1 for key in group}


def invoice_references_match(case):
    """Check each explicit invoice reference against the bill being reviewed."""
    return all(identifier(case[key]) and case[key] == case.get("invoice")
               for key in INVOICE_REFERENCES if key in case)


def valid_line(case):
    return (case.get("linked", True) is True and identifier(case.get("po"))
            and identifier(case.get("item")) and invoice_references_match(case))


def connect(order, invoice, page):
    if not isinstance(page, dict) or not page:
        raise ValueError("입고 페이지가 비어 있거나 형식이 잘못됐습니다. 입고 내역 재조회가 필요합니다.")
    if not isinstance(order, dict) or not isinstance(invoice, dict):
        raise ValueError("발주서와 청구서의 형식을 확인하세요.")
    linked = all(identifier(order.get(key))
                 and order[key] == invoice.get(key) == page.get(key)
                 for key in ("po", "item"))
    case = dict(case_id=page.get("case_id"), po=order.get("po"),
                invoice=invoice.get("invoice"), item=order.get("item"),
                ordered=order.get("ordered"), billed=invoice.get("billed"),
                complete=page.get("complete"), receipts=page.get("receipts"))
    for document, key in ((order, "order_invoice"), (page, "page_invoice")):
        if "invoice" in document:
            case[key] = document["invoice"]
    case["linked"] = linked and identifier(case["invoice"]) and invoice_references_match(case)
    for field in ("source_error", "snapshot_seq"):
        if field in page:
            case[field] = page[field]
    return case


def match(case):
    """Match normalized quantities. Use sandbox.examples.run for text input."""
    ordered, billed = case.get("ordered"), case.get("billed")
    errors = []
    # Only bare quantity exercises omit all document identity fields.
    document = any(k in case for k in (*RECEIPT_LINK_FIELDS, "linked", *INVOICE_REFERENCES))
    if document and not valid_line(case):
        errors.append("document_link")
        if not invoice_references_match(case):
            errors.append("invoice_reference")
    if document and not identifier(case.get("invoice")):
        errors.append("invalid_invoice")
    if not identifier(case.get("case_id")) or not all(map(quantity, (ordered, billed))):
        errors.append("invalid_header")
    # A completed empty list establishes zero. An absent list supplies no count.
    rows = case.get("receipts")
    missing_rows = not isinstance(rows, list)
    source_failed = case.get("source_error") not in (None, "")
    if case.get("complete") is not True or source_failed or missing_rows:
        errors.append("incomplete_query")
    if (source_failed or missing_rows) and case.get("complete") is True:
        errors.append("conflicting_query_status")
    if missing_rows:
        errors.append("missing_receipts")
        rows = []
    by_id, ids, duplicates = {}, set(), 0
    unlinked = set()
    unreadable = set()
    for row in rows:
        if not isinstance(row, dict) or not identifier(row.get("id")):
            errors.append("invalid_receipt")
            continue
        key, qty = row["id"], row.get("qty")
        ids.add(key)
        if any(field in row and (not identifier(row[field]) or row[field] != case.get(field))
               for field in RECEIPT_LINK_FIELDS):
            unlinked.add(key)
            errors.append("receipt_link")
            continue
        if requires_text_validation(row):
            unreadable.add(key)
            errors.append("unverified_text")
            continue
        if not quantity(qty):
            unreadable.add(key)
            errors.append("invalid_quantity")
            continue
        values = by_id.setdefault(key, set())
        if qty in values:
            duplicates += 1
        values.add(qty)
    # An unresolved copy may cancel or correct the readable one. Do not pick
    # a winner by row order, or assume that the disputed receipt is zero.
    conflicts = {key for key, values in by_id.items() if len(values) > 1 or key in unreadable}
    if conflicts:
        errors.append("conflict")
    ambiguous = ambiguous_receipt_ids(ids)
    if ambiguous:
        errors.append("ambiguous_receipt_id")
    excluded = conflicts | unlinked | ambiguous
    known = [next(iter(v)) for key, v in by_id.items() if key not in excluded]
    observed = sum(known) if known or not errors else None
    if "document_link" in errors or "invalid_invoice" in errors:
        # An unlinked page supplies evidence IDs but no subtotal for this invoice.
        observed = None
    received = None if errors else observed
    gap = None if errors else billed - received
    if errors:
        decision = "NEEDS_DATA"
        action = "전표 연결 확인" if unlinked else "원자료 확인"
        if ambiguous:
            action = "전표 번호 확인"
        if "invoice_reference" in errors:
            action = "청구번호 확인"
        if "incomplete_query" in errors:
            action = "입고 내역 재조회"
    elif received == ordered == billed:
        decision, action = "MATCHED", "대조 완료"
    else:
        decision = "HOLD"
        if gap > 0:
            action = "추가 입고 전표 확인"
            errors.append("shortfall")
        elif gap < 0:
            action = "초과 입고 확인"
            errors.append("excess")
        else:
            action = "발주 수량 확인"
        if ordered != billed:
            errors.append("order_mismatch")
    result = dict(case_id=case.get("case_id"), ordered=ordered, billed=billed,
                  decision=decision, observed=observed, received=received, gap=gap,
                  evidence_ids=sorted(ids), duplicates=duplicates,
                  reasons=sorted(set(errors)), action=action)
    if unlinked:
        result["unlinked_ids"] = sorted(unlinked)
    if conflicts:
        result["conflict_ids"] = sorted(conflicts)
    if ambiguous:
        result["ambiguous_ids"] = sorted(ambiguous)
    return result
