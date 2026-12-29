"""Keep the first and latest machine evidence separate from human follow-up."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path


class SnapshotError(ValueError):
    """The source snapshot cannot safely replace the last accepted one."""


def _check_snapshot(db, key, case):
    # Keep a head even for first-time matches, which have no review row.
    db.execute("""CREATE TABLE IF NOT EXISTS snapshot_heads (
        scenario TEXT, invoice TEXT, snapshot TEXT NOT NULL,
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

    # Receipt order may change across retries. Retain duplicates and all fields.
    source = dict(case)
    if isinstance(source.get("receipts"), list):
        source["receipts"] = sorted(source["receipts"], key=lambda r: json.dumps(r, sort_keys=True))
    snapshot = json.dumps(source, sort_keys=True, ensure_ascii=False)
    if row:
        latest = json.loads(row[0])["snapshot_seq"]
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
    path = Path(path)
    matched = result["decision"] == "MATCHED"
    if matched and note:
        raise ValueError("검토 대상이 아닙니다.")
    if matched and "snapshot_seq" not in case and not path.exists():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    key = case["case_id"], case["invoice"]
    payload = json.dumps({"input": case, "result": result}, ensure_ascii=False)
    with closing(sqlite3.connect(path)) as db, db:
        # Serialize the sequence check and review update in one transaction.
        db.execute("BEGIN IMMEDIATE")
        _check_snapshot(db, key, case)
        db.execute("""CREATE TABLE IF NOT EXISTS reviews (
            scenario TEXT, invoice TEXT, original TEXT, latest TEXT, notes TEXT,
            PRIMARY KEY (scenario, invoice))""")
        if matched:
            # A successful retry refreshes an existing review, never opens one.
            updated = db.execute("UPDATE reviews SET latest=? WHERE scenario=? AND invoice=?",
                                 (payload, *key))
            if not updated.rowcount:
                return None
        else:
            db.execute("""INSERT INTO reviews VALUES (?, ?, ?, ?, '[]')
                ON CONFLICT(scenario, invoice) DO UPDATE SET latest=excluded.latest""",
                       (*key, payload, payload))
        original, notes = db.execute(
            "SELECT original, notes FROM reviews WHERE scenario=? AND invoice=?", key
        ).fetchone()
        notes = json.loads(notes)
        if note:
            entry = dict(action=result["action"], memo=note)
            if not notes or notes[-1] != entry:
                notes.append(entry)
                db.execute("UPDATE reviews SET notes=? WHERE scenario=? AND invoice=?",
                           (json.dumps(notes, ensure_ascii=False), *key))
        return dict(first=json.loads(original), notes=notes,
                    status="확인 중" if notes else "미처리")
