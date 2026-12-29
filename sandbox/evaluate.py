"""Offline, reproducible evaluation. Only this module and tests read the labels."""
import argparse
import json
from collections import Counter, defaultdict

from .examples import cases, read, run
from .extraction import baseline, rules

LABELS = ("MATCHED", "HOLD", "NEEDS_DATA")


def ratio(n, d):
    return f"{n}/{d}" if d else "N/A"


def differences(actual, gold):
    return [k for k, v in gold.items() if type(actual[k]) is not type(v) or actual[k] != v]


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
            (fields,) = record["extracted"]
            if (differences(record["result"], expected[key])
                    or differences(fields, spans[key])):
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
    inputs = read("pairs/cases.json") if pairs else cases(korean=korean)
    records = [run(case, extractor) for case in inputs]
    prefix = "pairs/" if pairs else "korean/" if korean else ""
    expected, spans = read(prefix + "expected.json"), read(prefix + "extractions.json")
    keys = [record["result"]["case_id"] for record in records]
    if len(set(keys)) != len(keys) or set(keys) != set(expected):
        raise ValueError("Duplicate case or incomplete decision labels")
    if {r["source"]["case_id"] for r in records if r["extracted"]} != set(spans):
        raise ValueError("Incomplete text labels")
    matrix, fields = Counter(), Counter()
    details = []
    missing = required = 0
    issued = wrong_quantities = unsafe = 0
    for record in records:
        actual = record["result"]
        key = actual["case_id"]
        gold = expected[key]
        truth, prediction = gold["decision"], actual["decision"]
        if truth not in LABELS or prediction not in LABELS:
            raise ValueError("Invalid decision")
        if not {"received", "gap"} <= gold.keys():
            raise ValueError(f"Missing quantity labels for {key}")
        matrix[truth, prediction] += 1
        errors = differences(actual, gold)
        # Abstaining on a readable line costs coverage. Reporting an unsupported
        # quantity is unsafe even when the workflow still routes it to a buyer.
        supplied = actual["received"] is not None or actual["gap"] is not None
        finalized = prediction != "NEEDS_DATA" or supplied
        invalid_total = finalized and (
            truth == "NEEDS_DATA" or prediction == "NEEDS_DATA"
            or "received" in errors or "gap" in errors
        )
        issued += finalized
        wrong_quantities += invalid_total
        false_match = prediction == "MATCHED" and truth != "MATCHED"
        unsafe += false_match or invalid_total
        if key in spans:
            (proposal,) = record["extracted"]
            for field, correct in spans[key].items():
                fields[field] += type(proposal[field]) is type(correct) and proposal[field] == correct
            if spans[key]["quote"]:
                required += 1
                missing += not proposal["quote"]
        reasons = ",".join(actual["reasons"]) or "equal_quantities"
        if invalid_total:
            reasons += f" | unsafe received={actual['received']} gap={actual['gap']}"
        details.append(f"{key:3} {truth:11} {prediction:11} {reasons}" +
                       (" | differs: " + ", ".join(errors) if errors else ""))
    normal = sum(matrix["MATCHED", col] for col in LABELS)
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
    lines.extend(f"{key}: {ratio(n, len(spans))}" for key, n in sorted(fields.items()))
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
    records, report, unsafe = evaluate(args.baseline, args.korean, args.pairs)
    if args.trace:
        for record in records:
            print(json.dumps(record, ensure_ascii=False, sort_keys=True))
    else:
        print(report)
    if unsafe:
        raise SystemExit(1)
