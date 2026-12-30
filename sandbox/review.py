"""Keep the first and latest machine evidence separate from human follow-up."""
import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from .examples import run
from .matching import identifier, invoice_references_match, valid_line


class SnapshotError(ValueError):
    """The source snapshot cannot safely replace the last accepted one."""


def _verify_stored_key(source, case):
    # Older databases may have coerced a numeric identifier to SQL TEXT.
    # The original JSON preserves its type. Never reassign an ambiguous note.
    if any(source.get(k) != case[k] for k in ("case_id", "invoice")):
        raise SnapshotError("저장된 자료의 식별자가 다릅니다. 원본을 확인하세요.")
    if not valid_line(source) or any(source[k] != case[k] for k in ("po", "item")):
        raise SnapshotError("기존 청구와 발주번호 또는 품목이 일치하지 않습니다.")


def _snapshot(case):
    # Receipt order may change across retries. Retain duplicates and all fields.
    source = dict(case)
    if isinstance(source.get("receipts"), list):
        source["receipts"] = sorted(source["receipts"], key=lambda r: json.dumps(r, sort_keys=True))
    return json.dumps(source, sort_keys=True, ensure_ascii=False)


def _check_snapshot(db, key, case):
    # Keep a head even for first-time matches, which have no review row.
    db.execute("""CREATE TABLE IF NOT EXISTS snapshot_heads (
        scenario TEXT NOT NULL, invoice TEXT NOT NULL, snapshot TEXT NOT NULL,
        PRIMARY KEY (scenario, invoice))""")
    row = db.execute("SELECT snapshot FROM snapshot_heads WHERE scenario=? AND invoice=?",
                     key).fetchone()
    if "snapshot_seq" not in case:
        if row:
            raise SnapshotError("기존 조회에 순번이 있어 순번 없는 결과를 저장할 수 없습니다.")
        return
    seq = case["snapshot_seq"]
    if type(seq) is not int or seq < 0:
        raise SnapshotError("조회 순번은 0 이상의 정수여야 합니다.")

    snapshot = _snapshot(case)
    if row:
        previous = json.loads(row[0])
        _verify_stored_key(previous, case)
        latest = previous["snapshot_seq"]
        if seq < latest:
            raise SnapshotError(f"최신 조회보다 오래된 결과입니다(수신 순번 {seq}, 최신 순번 {latest}).")
        if seq == latest:
            if snapshot != row[0]:
                raise SnapshotError(f"조회 순번 {seq}의 자료가 기존 기록과 다릅니다.")
            return
    db.execute("""INSERT INTO snapshot_heads VALUES (?, ?, ?)
                  ON CONFLICT(scenario, invoice) DO UPDATE SET snapshot=excluded.snapshot""",
               (*key, snapshot))


def review(path, case, result, note=None):
    # Validate and persist the same snapshot even if the caller reuses its input.
    case = deepcopy(case)
    # SQLite TEXT affinity can silently merge an integer key with a string.
    # Check before both read and write paths, including legacy databases.
    if (not identifier(case.get("case_id")) or not isinstance(result, dict)
            or case["case_id"] != result.get("case_id")):
        raise SnapshotError("사례 ID가 없거나 판정과 일치하지 않습니다.")
    if not identifier(case.get("invoice")):
        raise SnapshotError("청구번호를 확인하세요. 앞뒤 공백이 없는 문자열이 필요합니다.")
    if not valid_line(case):
        if not invoice_references_match(case):
            raise SnapshotError("발주서 또는 입고 자료에 표시된 청구번호가 청구서와 다릅니다.")
        raise SnapshotError("발주서, 청구서, 입고 자료의 발주번호와 품목을 확인하세요.")
    # A case ID survives retries. Recompute with the local rules before trusting
    # a decision or attaching a note. JSON distinguishes 0, false and 0.0.
    verified = run(case)["result"]
    if json.dumps(result, sort_keys=True) != json.dumps(verified, sort_keys=True):
        raise SnapshotError("현재 조회 자료와 판정이 일치하지 않습니다.")
    result = verified
    path = Path(path)
    matched = result["decision"] == "MATCHED"
    if matched and note:
        raise ValueError("검토 대상이 아닙니다.")
    if matched and "snapshot_seq" not in case and not path.exists():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    key = case["case_id"], case["invoice"]
    latest = {"input": case, "result": result}
    changed_since_note = False
    with closing(sqlite3.connect(path)) as db, db:
        # Serialize the sequence check and review update in one transaction.
        db.execute("BEGIN IMMEDIATE")
        _check_snapshot(db, key, case)
        db.execute("""CREATE TABLE IF NOT EXISTS reviews (
            scenario TEXT NOT NULL, invoice TEXT NOT NULL, original TEXT, latest TEXT, notes TEXT,
            PRIMARY KEY (scenario, invoice))""")
        row = db.execute(
            "SELECT original, latest, notes FROM reviews WHERE scenario=? AND invoice=?", key
        ).fetchone()
        if row:
            first = json.loads(row[0])
            previous = json.loads(row[1])
            _verify_stored_key(first["input"], case)
            _verify_stored_key(previous["input"], case)
            notes = json.loads(row[2])
            previous_input, current_input = _snapshot(previous["input"]), _snapshot(case)
            # Opening other pages updates latest. Retain a comparison key
            # only while viewing a different input, so returning to the same
            # receipts and resending the last note still counts once.
            if notes and "snapshot_seq" not in case:
                noted = previous.get("last_note_input_hash") or sha256(previous_input.encode()).hexdigest()
                changed_since_note = noted != sha256(current_input.encode()).hexdigest()
                if changed_since_note and not note:
                    latest["last_note_input_hash"] = noted
            # A rule change can alter the decision without a new receipt. Keep
            # the first reading of this input even when the review began earlier.
            if previous_input == current_input:
                prior = previous.get("snapshot_first_result", previous["result"])
                if json.dumps(prior, sort_keys=True) != json.dumps(result, sort_keys=True):
                    latest["snapshot_first_result"] = prior
            db.execute("UPDATE reviews SET latest=? WHERE scenario=? AND invoice=?",
                       (json.dumps(latest, ensure_ascii=False), *key))
        elif matched:
            # A successful retry refreshes an existing review, never opens one.
            return None
        else:
            payload = json.dumps(latest, ensure_ascii=False)
            first, notes = json.loads(payload), []
            db.execute("INSERT INTO reviews VALUES (?, ?, ?, ?, '[]')", (*key, payload, payload))
        if note:
            entry = dict(action=result["action"], memo=note)
            if "snapshot_seq" in case:
                entry["snapshot_seq"] = case["snapshot_seq"]
            # Legacy unnumbered notes have only the action and memo. Compare
            # them as written and never fill in observations retroactively.
            repeated = notes and all(notes[-1].get(k) == entry.get(k)
                                     for k in ("action", "memo", "snapshot_seq"))
            if changed_since_note or not repeated:
                if "snapshot_seq" not in case:
                    entry.update(observed=result["observed"], evidence_ids=result["evidence_ids"])
                notes.append(entry)
                db.execute("UPDATE reviews SET notes=? WHERE scenario=? AND invoice=?",
                           (json.dumps(notes, ensure_ascii=False), *key))
        state = dict(first=first, notes=notes, status="확인 중" if notes else "미처리")
        if "snapshot_first_result" in latest:
            state["snapshot_first_result"] = latest["snapshot_first_result"]
        return state
