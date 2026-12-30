import argparse
import json
import sys
from itertools import chain

from .examples import cases, run
from .extraction import conflicting_plan
from .matching import identifier, requires_text_validation
from .review import SnapshotError, review


def describe(case, result):
    ids = ", ".join(result["evidence_ids"]) or "—"
    gap = result["gap"]
    if gap is None:
        observed = result["observed"]
        detail = "관측 수량 미상" if observed is None else f"관측 {observed}"
        detail += " · 확정 입고 및 차이 미정"
    else:
        difference = "차이 0" if gap == 0 else f"{abs(gap)}개 " + ("부족" if gap > 0 else "초과")
        detail = f"입고 {result['received']} · {difference}"
    details = list(result["reasons"])
    if result.get("unlinked_ids"):
        details.append("연결 미확인 전표 " + ", ".join(result["unlinked_ids"]))
    if result.get("conflict_ids"):
        details.append("수량 확인 필요 전표 " + ", ".join(result["conflict_ids"]))
    if result.get("ambiguous_ids"):
        details.append("같은 번호일 수 있는 전표 " + ", ".join(result["ambiguous_ids"]))
    if isinstance(case.get("source_error"), str) and case["source_error"]:
        details.append(case["source_error"])
    if result["duplicates"]:
        details.append(f"중복 제외 {result['duplicates']}건")
    return f"{ids} | {detail} | {result['decision']}", " · ".join(details)


def show(record):
    case, result = record["source"], record["result"]
    line = {key: case.get(key) or "미상" for key in ("po", "invoice", "item")}
    print("{case_id} | {po} · {invoice} · {item} | 발주 {ordered} · 청구 {billed}".format(
        **{"ordered": None, "billed": None, **case, **line}))
    summary, reasons = describe(case, result)
    print(summary, "→", result["action"])
    if reasons:
        print("근거 |", reasons)
    if record["extracted"]:
        notes = filter(requires_text_validation, case["receipts"])
        # A quote can be accurate even when its receipt is disputed.
        excluded = {key for field in ("conflict_ids", "unlinked_ids", "ambiguous_ids")
                    for key in result.get(field, ())}
        for row, fields in zip(notes, record["extracted"]):
            key = fields["id"] if identifier(fields["id"]) else None
            label = key or "번호 미상"
            if fields["needs_review"]:
                text = row.get("text")
                source = text if isinstance(text, str) and text.strip() else "원문 없음"
                print("원문 확인 필요 |", label, "·", source)
                if row.get("needs_review") is True:
                    print("확인 사유 | 원자료에 검토 요청이 남아 있습니다.")
                elif row.get("needs_review", False) is not False:
                    print("확인 사유 | 검토 상태 값이 올바르지 않습니다.")
                if "quote" in row:
                    print("미검증 인용 |", label, "·", row["quote"])
                conflict = conflicting_plan(text, case.get("ordered"))
                if conflict:
                    done, planned = conflict
                    print(f"확인할 점 | 완료 {done}개와 예정 {planned}개의 합이 발주 {case['ordered']}개를 넘습니다.")
            else:
                omitted = result["observed"] is None or key is None or key in excluded
                print("원문 (합계 제외) |" if omitted else "원문 |", label, "·", fields["quote"])


def catalog_for(inputs, requested):
    """Resolve all requested IDs before any output or review write."""
    catalog = {}
    duplicates = set()
    malformed = 0
    for case in inputs:
        key = case.get("case_id")
        if not identifier(key):
            malformed += 1
        elif key in catalog:
            duplicates.add(key)
        else:
            catalog[key] = case
    if duplicates.intersection(requested):
        raise SnapshotError("요청한 사례 ID가 중복되어 대상을 선택할 수 없습니다.")
    if any(not identifier(key) or key not in catalog for key in requested):
        raise SnapshotError("요청한 사례 ID를 확인하세요.")
    if malformed or duplicates:
        print(f"선택 대상 외 자료 오류 | ID 누락·형식 오류 {malformed}건 · 중복 ID {len(duplicates)}개",
              file=sys.stderr)
    return {key: catalog[key] for key in requested}


def main():
    parser = argparse.ArgumentParser(description="합성 발주·입고·청구 대조")
    parser.add_argument("scenario", nargs="?", default="S1", help="사례 ID 또는 demo")
    parser.add_argument("--note", help="표시된 다음 행동을 선택하고 메모 기록")
    parser.add_argument("--db", default=".sandbox/review.db")
    parser.add_argument("--json", action="store_true", help="저장 없이 근거 확인")
    args = parser.parse_args()
    if args.note is not None and (args.json or args.scenario == "demo" or not args.note.strip()):
        parser.error("개별 검토 건에만 빈칸이 아닌 메모를 남길 수 있습니다.")
    demo = args.scenario == "demo"
    sequence = ["S1", "S4", "S2", "T1"] if demo else [args.scenario]
    try:
        catalog = catalog_for(chain(cases(), cases(korean=True)), sequence)
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    for index, key in enumerate(sequence):
        record = run(catalog[key])
        if args.json:
            print(json.dumps(record, ensure_ascii=False, sort_keys=True))
            continue
        if index:
            print()
        if demo:
            show(record)
            continue
        if args.note and record["result"]["decision"] == "MATCHED":
            parser.error("검토 대상이 아닙니다.")
        try:
            state = review(args.db, catalog[key], record["result"], args.note)
        except SnapshotError as error:
            parser.exit(2, f"{error} 판정과 메모를 저장하지 않았습니다.\n")
        show(record)
        if state is None:
            continue
        first = state["first"]
        prior = state.get("snapshot_first_result")
        if prior:
            summary, reasons = describe(record["source"], prior)
            print("동일 자료 재판정 | 입고 자료 변경 없음 · 판정 근거 확인 필요")
            label = "최초 판정" if prior == first["result"] else "이 자료의 첫 판정"
            print(label, "|", summary, "→", prior["action"], "·", reasons)
        seq = record["source"].get("snapshot_seq")
        heading = "검토함" if seq is None else f"검토함 · 현재 조회 {seq}"
        print(heading, "| 담당자", state["status"], "· 메모", len(state["notes"]), "건")
        for entry in state["notes"]:
            prefix = "" if seq is None else f"조회 {entry.get('snapshot_seq', '미상')} | "
            if "observed" in entry:
                ids = ", ".join(entry["evidence_ids"]) or "확인된 전표 번호 없음"
                observed = entry["observed"]
                amount = "수량 미상" if observed is None else f"{observed}개"
                prefix += f"작성 당시 {ids} · 관측 {amount} | "
            print(prefix + entry["action"], "→", entry["memo"])
        if first["result"] != record["result"] and first["result"] != prior:
            summary, reasons = describe(first["input"], first["result"])
            print("최초 판정 |", summary, "·", reasons)


if __name__ == "__main__":
    main()
