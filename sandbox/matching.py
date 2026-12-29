"""Single-line three-way match. Never turn a partial observation into a total."""

def identifier(value):
    return isinstance(value, str) and bool(value) and value.isprintable() and value == value.strip()


def quantity(value):
    return type(value) is int and value >= 0


def valid_line(case):
    return (case.get("linked", True) is True and identifier(case.get("po"))
            and identifier(case.get("item")))


def connect(order, invoice, page):
    linked = all(identifier(order.get(key))
                 and order[key] == invoice.get(key) == page.get(key)
                 for key in ("po", "item"))
    case = dict(case_id=page.get("case_id"), po=order.get("po"),
                invoice=invoice.get("invoice"), item=order.get("item"),
                ordered=order.get("ordered"), billed=invoice.get("billed"),
                complete=page.get("complete"), receipts=page.get("receipts"),
                linked=linked and identifier(invoice.get("invoice")))
    for field in ("source_error", "snapshot_seq"):
        if field in page:
            case[field] = page[field]
    return case


def match(case):
    ordered, billed = case.get("ordered"), case.get("billed")
    errors = []
    if any(k in case for k in ("po", "item", "linked")) and not valid_line(case):
        errors.append("document_link")
    # Minimal quantity-only examples omit document metadata. A document
    # submission must identify its invoice before it can confirm a match.
    if any(k in case for k in ("invoice", "po", "item")) and not identifier(case.get("invoice")):
        errors.append("invalid_invoice")
    if not identifier(case.get("case_id")) or not all(map(quantity, (ordered, billed))):
        errors.append("invalid_header")
    # A reported query failure takes precedence over an optimistic completion flag.
    source_failed = case.get("source_error") not in (None, "")
    if case.get("complete") is not True or source_failed:
        errors.append("incomplete_query")
    if source_failed and case.get("complete") is True:
        errors.append("conflicting_query_status")

    rows = case.get("receipts")
    if not isinstance(rows, list):
        errors.append("missing_receipts")
        rows = []
    by_id, ids, duplicates = {}, set(), 0
    for row in rows:
        if not isinstance(row, dict) or not identifier(row.get("id")):
            errors.append("invalid_receipt")
            continue
        key, qty = row["id"], row.get("qty")
        ids.add(key)
        if not quantity(qty):
            errors.append("invalid_quantity")
            continue
        values = by_id.setdefault(key, set())
        if qty in values:
            duplicates += 1
        values.add(qty)
    if any(len(values) > 1 for values in by_id.values()):
        errors.append("conflict")
    # An unreadable receipt supplies no quantity. Keep an explicit zero, a
    # readable subtotal, or zero for a successful empty query.
    known = [next(iter(v)) for v in by_id.values() if len(v) == 1]
    observed = sum(known) if known or not errors else None
    received = None if errors else observed
    gap = None if errors else billed - received
    if errors:
        decision = "NEEDS_DATA"
        action = "입고 내역 재조회" if "incomplete_query" in errors else "원자료 확인"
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
    return dict(case_id=case.get("case_id"), ordered=ordered, billed=billed,
                decision=decision, observed=observed, received=received, gap=gap,
                evidence_ids=sorted(ids), duplicates=duplicates,
                reasons=sorted(set(errors)), action=action)
