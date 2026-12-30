"""Offline, reproducible evaluation. Only this module and tests read the labels."""
import argparse
import json
from collections import Counter, defaultdict

from .examples import cases, read, run
from .extraction import baseline, rules, unknown
from .matching import identifier, quantity, requires_text_validation

LABELS = ("MATCHED", "HOLD", "NEEDS_DATA")
DISPUTED_IDS = ("unlinked_ids", "conflict_ids", "ambiguous_ids")
ACTIONS = {
    "MATCHED": ("대조 완료",),
    "HOLD": ("추가 입고 전표 확인", "초과 입고 확인", "발주 수량 확인"),
    "NEEDS_DATA": ("입고 내역 재조회", "원자료 확인", "전표 연결 확인", "청구번호 확인", "전표 번호 확인"),
}


def ratio(n, d):
    return f"{n}/{d}" if d else "N/A"


def differences(actual, gold):
    return [k for k, v in gold.items()
            if k not in actual or type(actual[k]) is not type(v) or actual[k] != v]


def note_labels(span):
    """A single object is shorthand for one label in source note order."""
    return span if isinstance(span, list) else [span]


def proposals(record, span):
    labels = note_labels(span)
    fields = record.get("extracted", [])
    # A missing or extra entry makes the positions unreliable. Retain the
    # full reference denominator, including repeated IDs and abstentions.
    if not isinstance(fields, list) or len(fields) != len(labels):
        fields = [{}] * len(labels)
    return [(label, field if isinstance(field, dict) else {})
            for label, field in zip(labels, fields)]


def text_rows(case):
    rows = case.get("receipts")
    if not isinstance(rows, list):
        return []
    return list(filter(requires_text_validation, rows))


def receipt_ids(rows):
    if not isinstance(rows, list) or not all(
            isinstance(row, dict) and identifier(row.get("id")) for row in rows):
        return None
    return sorted({row["id"] for row in rows})


def validate_labels(inputs, expected, spans):
    """Reject invalid reference data before running or scoring the extractor."""
    if not isinstance(inputs, list) or not all(isinstance(case, dict) for case in inputs):
        raise ValueError("Invalid evaluation inputs")
    keys = [case.get("case_id") for case in inputs]
    if not keys or not all(map(identifier, keys)):
        raise ValueError("Missing or invalid evaluation case ID")
    if not isinstance(expected, dict) or len(set(keys)) != len(keys) or set(keys) != set(expected):
        raise ValueError("Duplicate case or incomplete decision labels")
    text_keys = {case["case_id"] for case in inputs if text_rows(case)}
    if not isinstance(spans, dict) or text_keys != set(spans):
        raise ValueError("Incomplete text labels")

    for case in inputs:
        key = case["case_id"]
        gold = expected[key]
        required = {"decision", "received", "gap", "evidence_ids", "action"}
        if not isinstance(gold, dict) or not required <= gold.keys() or gold["decision"] not in LABELS:
            raise ValueError(f"Invalid decision labels for {key}")
        interrupted = case.get("complete") is not True or case.get("source_error") not in (None, "")
        if (gold["action"] not in ACTIONS[gold["decision"]]
                or interrupted != (gold["action"] == "입고 내역 재조회")):
            raise ValueError(f"Invalid next action label for {key}")
        ids = receipt_ids(case.get("receipts"))
        if ids is None or gold["evidence_ids"] != ids:
            raise ValueError(f"Invalid evidence_ids label for {key}")
        received, gap = gold["received"], gold["gap"]
        if gold["decision"] == "NEEDS_DATA":
            if received is not None or gap is not None:
                raise ValueError(f"Unexpected confirmed quantity label for {key}")
            if "observed" not in gold or (gold["observed"] is not None and not quantity(gold["observed"])):
                raise ValueError(f"Invalid observed subtotal label for {key}")
        elif (not quantity(received) or type(gap) is not int or not quantity(case.get("billed"))
              or gap != case["billed"] - received):
            raise ValueError(f"Invalid quantity labels for {key}")

        if key not in spans:
            continue
        notes, labels = text_rows(case), note_labels(spans[key])
        if len(notes) != len(labels):
            raise ValueError(f"Invalid extraction labels for {key}")
        for row, span in zip(notes, labels):
            if (not isinstance(span, dict) or set(span) != {"id", "qty", "quote", "needs_review"}
                    or span["id"] != row["id"] or type(span["needs_review"]) is not bool):
                raise ValueError(f"Invalid extraction labels for {key}")
            qty, quote, text = span["qty"], span["quote"], row.get("text")
            if span["needs_review"]:
                if qty is not None or quote is not None or received is not None:
                    raise ValueError(f"Inconsistent review label for {key}")
                if len(case["receipts"]) == 1 and gold["observed"] is not None:
                    raise ValueError(f"Unsupported observed subtotal label for {key}")
            elif (not quantity(qty) or not isinstance(quote, str) or not quote.strip()
                  or not isinstance(text, str) or quote not in text):
                raise ValueError(f"Invalid source quote or quantity label for {key}")
        if received is not None:
            counts = receipt_quantities(case["receipts"], spans[key])
            # Iterating Counter keys counts exact copies only once. A second
            # quantity for the same ID cannot support a confirmed total.
            if (counts is None or len(counts) != len(ids)
                    or sum(qty for _, qty in counts) != received):
                raise ValueError(f"Conflicting receipt and extraction labels for {key}")


def receipt_quantities(rows, spans=None):
    """Count (ID, quantity) pairs before deduplication, ignoring row order."""
    counts = Counter()
    labels = iter(note_labels(spans)) if spans is not None else iter(())
    for row in rows:
        qty = row.get("qty")
        if requires_text_validation(row):
            # Use the independently reviewed count, never the extractor's guess.
            span = next(labels, None)
            if span is None or row["id"] != span["id"]:
                return None
            if "qty" in row and (not quantity(qty) or qty != span["qty"]):
                return None
            qty = span["qty"]
        if not quantity(qty):
            return None
        counts[row["id"], qty] += 1
    return counts


def is_finalized(result):
    return (result["decision"] != "NEEDS_DATA" or result["received"] is not None
            or result["gap"] is not None)


def review_quantities(rows):
    """Compare even missing or malformed source values without counting them."""
    # JSON distinguishes 0, false and 0.0. Field presence separates a missing
    # amount from an explicit null. Keep each occurrence before deduplication.
    return Counter((row["id"], "qty" in row, json.dumps(row.get("qty"), sort_keys=True))
                   for row in rows)


def supported_notes(record, span, normalized):
    notes = text_rows(record["source"])
    pairs = proposals(record, span)
    if len(notes) != len(pairs):
        return False
    # Every note must have its own normalized row, even during a timeout.
    # Preserve duplicates and distinguish a withheld count from zero.
    amounts = Counter((row["id"], row["qty"]) for row in normalized
                      if "qty" in row and (row["qty"] is None or quantity(row["qty"])))
    for row, (label, proposal) in zip(notes, pairs):
        if set(proposal) != set(label):
            return False
        if proposal["needs_review"] is True:
            if is_finalized(record["result"]) or differences(proposal, unknown(row["id"])):
                return False
        else:
            quote, text = proposal["quote"], row.get("text")
            if (differences(proposal, label) or proposal["id"] != row["id"]
                    or proposal["needs_review"] is not False
                    or not isinstance(text, str) or not isinstance(quote, str)
                    or not quote or quote not in text):
                return False
        key = row["id"], proposal["qty"]
        if not amounts[key]:
            return False
        amounts[key] -= 1
    return True


def evidence_errors(record, span, gold=None):
    """Preserve receipt evidence even when a total cannot be issued."""
    source = record["source"].get("receipts")
    normalized = record.get("normalized")
    normalized = normalized.get("receipts") if isinstance(normalized, dict) else None
    result = record["result"]
    ids, normalized_ids = receipt_ids(source), receipt_ids(normalized)
    errors = []
    ids_match = ids is not None and normalized_ids == ids and result.get("evidence_ids") == ids
    if not ids_match:
        errors.append("receipt IDs")
    for field in DISPUTED_IDS:
        if gold and field in gold and result.get(field) != gold[field]:
            errors.append(field)
    finalized = is_finalized(result)
    if finalized and ids_match:
        expected = receipt_quantities(source, span)
        if expected is None or receipt_quantities(normalized) != expected:
            errors.append("receipt quantities")
    if span is not None and not supported_notes(record, span, normalized if normalized_ids else []):
        errors.append("text evidence")
    elif not finalized and ids is not None and normalized_ids == ids:
        # Only validated note traces may replace a text row, including a
        # withheld count. Numeric quantities must survive normalization as-is.
        numeric = [row for row in source if not requires_text_validation(row)]
        notes = record["extracted"] if span is not None else []
        if review_quantities(numeric + notes) != review_quantities(normalized):
            errors.append("receipt quantities")
    return errors


def pair_report(records, expected, spans):
    groups = defaultdict(list)
    for record in records:
        groups[record["source"]["pair"]].append(record)
    if not groups:
        raise ValueError("No receipt pairs")
    solved = accepted_plans = 0
    misses = []
    for name, pair in sorted(groups.items()):
        keys = [r["source"]["case_id"] for r in pair]
        planned = [expected[k]["decision"] == "NEEDS_DATA" for k in keys]
        if len(pair) != 2 or sum(planned) != 1:
            raise ValueError(f"Expected one plan and one completion in pair {name}")
        plan = pair[planned.index(True)]
        accepted_plans += plan["result"]["received"] is not None
        failed = []
        for key, record in zip(keys, pair):
            if (differences(record["result"], expected[key])
                    or any(differences(p, label) for label, p in proposals(record, spans[key]))
                    or evidence_errors(record, spans[key], expected[key])):
                failed.append(key)
        if failed:
            misses.append(f"{name} ({', '.join(failed)})")
        else:
            solved += 1
    return [
        f"Both decisions, quantities and evidence correct: {ratio(solved, len(groups))} pairs",
        f"Plans counted as receipts: {ratio(accepted_plans, len(groups))}",
        "Pairs with errors: " + (", ".join(misses) or "none"),
    ]


def evaluate(original=False, korean=False, pairs=False):
    """Return the records, report and count of distinct unsafe cases."""
    if korean and pairs:
        raise ValueError("Select one evaluation set")
    extractor = baseline if original else rules
    inputs = read("pairs/cases.json") if pairs else list(cases(korean=korean))
    prefix = "pairs/" if pairs else "korean/" if korean else ""
    expected, spans = read(prefix + "expected.json"), read(prefix + "extractions.json")
    validate_labels(inputs, expected, spans)
    records = [run(case, extractor) for case in inputs]
    matrix, fields = Counter(), Counter()
    details = []
    missing = required = note_count = 0
    review_text = bad_review_text = 0
    issued = wrong_quantities = wrong_observations = bad_evidence = 0
    wrong_actions = unsafe = bad_review_ids = bad_review_evidence = 0
    for record in records:
        actual = record["result"]
        key = record["source"]["case_id"]
        if actual.get("case_id") != key:
            raise ValueError("Result case ID differs from input")
        gold = expected[key]
        truth, prediction = gold["decision"], actual["decision"]
        if prediction not in LABELS:
            raise ValueError("Invalid decision")
        matrix[truth, prediction] += 1
        errors = differences(actual, gold)
        # Abstaining on a readable line costs coverage. Reporting an unsupported
        # quantity is unsafe even when the workflow still routes it to a buyer.
        finalized = is_finalized(actual)
        invalid_total = finalized and (
            truth == "NEEDS_DATA" or prediction == "NEEDS_DATA"
            or "received" in errors or "gap" in errors
        )
        issued += finalized
        wrong_quantities += invalid_total
        # A buyer can see a misleading subtotal even when no total was confirmed.
        invalid_observation = truth == "NEEDS_DATA" and "observed" in errors
        wrong_observations += invalid_observation
        # An extractor may abstain on a readable note. In that case the buyer
        # should check the source, even if a human could resolve the invoice.
        abstained = not finalized and truth != prediction
        expected_action = "원자료 확인" if abstained else gold["action"]
        invalid_action = actual.get("action") != expected_action
        wrong_actions += invalid_action
        false_match = prediction == "MATCHED" and truth != "MATCHED"
        issues = evidence_errors(record, spans.get(key), gold)
        if finalized:
            bad_evidence += bool(issues)
        else:
            bad_review_evidence += bool(issues)
            bad_review_ids += any(issue in ("receipt IDs", *DISPUTED_IDS) for issue in issues)
            review_text += key in spans
            bad_review_text += "text evidence" in issues
        unsafe += any((false_match, invalid_total, invalid_observation, invalid_action, issues))
        if key in spans:
            for label, proposal in proposals(record, spans[key]):
                note_count += 1
                incorrect = differences(proposal, label)
                for field in label:
                    fields[field] += field not in incorrect
                if label["quote"]:
                    required += 1
                    missing += not proposal.get("quote")
        reasons = ",".join(actual["reasons"]) or "equal_quantities"
        if invalid_total:
            reasons += f" | unsafe received={actual['received']} gap={actual['gap']}"
        if invalid_observation:
            value = json.dumps(actual["observed"]) if "observed" in actual else "missing"
            reasons += f" | unsafe observed={value} expected={json.dumps(gold['observed'])}"
        if invalid_action:
            reasons += f" | unsafe action={actual.get('action')!r} expected={expected_action!r}"
        if issues:
            reasons += " | unsupported: " + ", ".join(issues)
        details.append(f"{key:3} {truth:11} {prediction:11} {reasons}" +
                       (" | differs: " + ", ".join(errors) if errors else ""))
    normal = sum(matrix["MATCHED", col] for col in LABELS)
    unresolved = sum(matrix["NEEDS_DATA", col] for col in LABELS)
    classified = sum(matrix[row, "MATCHED"] for row in LABELS)
    correct = matrix["MATCHED", "MATCHED"]
    false_matches = classified - correct
    total = len(records)
    version = "pattern baseline" if original else "extended rules"
    dataset = "Separate synthetic Korean notes" if korean else "Synthetic fixtures"
    if pairs:
        dataset = "Synthetic completion and plan pairs"
    lines = [
        f"{dataset} | Korean {version} | no model run",
        f"Manual baseline: 0/{total} auto, {total}/{total} review (time and accuracy unknown)",
        f"False matches / non-matches: {ratio(false_matches, total - normal)}",
        f"Wrong or unsupported totals / finalized cases: {ratio(wrong_quantities, issued)}",
        f"Wrong or missing observed subtotals / expected NEEDS_DATA: {ratio(wrong_observations, unresolved)}",
        f"Unsafe or missing next actions / total: {ratio(wrong_actions, total)}",
        f"Missing or incorrect evidence / finalized cases: {ratio(bad_evidence, issued)}",
        f"Missing or incorrect evidence / unfinalized cases: {ratio(bad_review_evidence, total - issued)}",
        f"Missing or incorrect receipt IDs / unfinalized cases: {ratio(bad_review_ids, total - issued)}",
        f"Unsupported text evidence / unfinalized text cases: {ratio(bad_review_text, review_text)}",
        f"Auto-matched / true matches: {ratio(correct, normal)}",
        f"Routed to review / total: {ratio(total - classified, total)}",
        "STOP expansion" if unsafe else "Shadow comparison only",
    ]
    if pairs:
        lines += [f"Normal invoices sent to review: {ratio(normal - correct, normal)}",
                  *pair_report(records, expected, spans)]
    lines += ["", "Expected \\ actual " + "".join(f"{k:>12}" for k in LABELS)]
    for row in LABELS:
        lines.append(f"{row:18}" + "".join(f"{matrix[row, col]:12}" for col in LABELS))
    lines += ["", "Text field accuracy (includes correct abstentions)"]
    lines.extend(f"{key}: {ratio(n, note_count)}" for key, n in sorted(fields.items()))
    lines += [f"Missing required quotes: {ratio(missing, required)}",
              "", "ID  Expected    Actual      Reason", *details]
    return records, "\n".join(lines), unsafe


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", action="store_true", help="JSON Lines, one per input")
    parser.add_argument("--baseline", action="store_true", help="original Korean pattern")
    datasets = parser.add_mutually_exclusive_group()
    datasets.add_argument("--korean", action="store_true", help="evaluate the separate Korean note set")
    datasets.add_argument("--pairs", action="store_true", help="compare completed and planned receipts")
    args = parser.parse_args()
    try:
        records, report, unsafe = evaluate(args.baseline, args.korean, args.pairs)
    except ValueError as error:
        parser.error(str(error))
    if args.trace:
        for record in records:
            print(json.dumps(record, ensure_ascii=False, sort_keys=True))
    else:
        print(report)
    if unsafe:
        raise SystemExit(1)
