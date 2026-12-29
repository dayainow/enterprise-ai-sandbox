"""Keep the first and latest machine evidence separate from human follow-up."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def review(path, case, result, note=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = case["case_id"], case["invoice"]
    payload = json.dumps({"input": case, "result": result}, ensure_ascii=False)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS reviews (
            scenario TEXT, invoice TEXT, original TEXT, latest TEXT, notes TEXT,
            PRIMARY KEY (scenario, invoice))""")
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
