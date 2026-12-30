import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from pathlib import Path
from unittest.mock import patch

from sandbox.__main__ import catalog_for
from sandbox.examples import cases, run
from sandbox.extraction import baseline
from sandbox.review import SnapshotError, review


class Review(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.db"
        self.first = next(cases())

    def save(self, case, note=None):
        return review(self.db, case, run(case)["result"], note)

    def test_retry_same_invoice(self):
        memo = "추가 전표 요청"
        initial = self.save(self.first, memo)
        self.save(self.first, memo)
        self.assertEqual(self.save(self.first), initial)
        self.assertEqual(initial["notes"], [
            dict(action="추가 입고 전표 확인", memo=memo, observed=80, evidence_ids=["G1"])])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reviews").fetchone()[0], 1)

    def test_same_memo_on_two_timeouts_survives_an_immediate_retry_of_each(self):
        memo = "누락 페이지 확인 요청"
        partial = dict(self.first, complete=False, source_error="timeout")
        earlier = dict(partial, snapshot_seq=0)
        later = dict(partial, snapshot_seq=1, receipts=[dict(id="G1", qty=90)])
        for case in (earlier, earlier, later, later):
            self.save(case, memo)
        with self.assertRaises(SnapshotError):
            self.save(earlier, "늦은 메모")
        final = dict(self.first, snapshot_seq=2, receipts=later["receipts"] + [dict(id="G2", qty=5)])
        self.save(final)
        self.save(final)
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        original, latest, notes = map(json.loads, row)
        self.assertEqual(original["result"]["observed"], 80)
        self.assertIsNone(original["result"]["gap"])
        self.assertEqual(latest["result"]["gap"], 5)
        self.assertEqual(latest["result"]["evidence_ids"], ["G1", "G2"])
        self.assertEqual(notes, [dict(snapshot_seq=seq, action="입고 내역 재조회", memo=memo,
                                      observed=qty, evidence_ids=["G1"])
                                 for seq, qty in enumerate((80, 90))])

    def test_numbered_notes_distinguish_unknown_from_observed_zero_after_a_match(self):
        partial = dict(self.first, complete=False, source_error="timeout")
        self.save(dict(partial, snapshot_seq=1, receipts=[]), "재조회")
        self.save(dict(partial, snapshot_seq=2, receipts=[dict(id="Z", qty=0)]), "재조회")
        final = dict(self.first, snapshot_seq=3, receipts=[dict(id="F", qty=100)])
        notes = self.save(final)["notes"]
        self.assertEqual([(n["snapshot_seq"], n["observed"], n["evidence_ids"]) for n in notes],
                         [(1, None, []), (2, 0, ["Z"])])

    def test_legacy_numbered_note_is_not_backfilled_or_duplicated(self):
        legacy = dict(action="입고 내역 재조회", memo="재확인", snapshot_seq=1)
        case = dict(self.first, complete=False, snapshot_seq=1)
        self.save(case)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE reviews SET notes=?", (json.dumps([legacy]),))
        self.assertEqual(self.save(case, "재확인")["notes"], [legacy])
        later = dict(case, snapshot_seq=2, receipts=[dict(id="N", qty=90)])
        self.assertEqual(self.save(later, "재확인")["notes"],
                         [legacy, dict(legacy, snapshot_seq=2, observed=90, evidence_ids=["N"])])

    def test_unnumbered_notes_retain_each_observation_after_reopening(self):
        memo = "다음 페이지 확인"
        partial = dict(self.first, complete=False, source_error="timeout")
        for qty in (80, 90):
            case = dict(partial, receipts=[dict(id="G1", qty=qty)])
            self.save(case)
            saved = self.save(case, memo)
            self.assertEqual(self.save(case, memo), saved)
        state = self.save(dict(self.first, receipts=case["receipts"]))
        self.assertEqual(state["first"]["result"]["observed"], 80)
        self.assertEqual(state["notes"], [
            dict(action="입고 내역 재조회", memo=memo, observed=qty, evidence_ids=["G1"])
            for qty in (80, 90)])
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT latest, notes FROM reviews").fetchall()
            self.assertEqual(json.loads(row[0])["result"]["gap"], 10)
            self.assertEqual(json.loads(row[1]), state["notes"])
            self.assertEqual(db.execute("SELECT count(*) FROM snapshot_heads").fetchone(), (0,))

    def test_unnumbered_retry_ignores_order_but_not_redistributed_quantities(self):
        partial = dict(self.first, complete=False, source_error="timeout")
        memo = "창고 대조"
        for index, qty in enumerate((50, 60), 1):
            rows = [dict(id="B", qty=qty), dict(id="A", qty=80 - qty)]
            case = dict(partial, receipts=rows)
            reverse = dict(partial, receipts=rows[::-1])
            self.save(case)
            self.save(reverse)
            saved = self.save(case, memo)
            self.assertEqual(len(saved["notes"]), index)
            self.assertEqual(self.save(reverse, memo), saved)

    def test_viewing_a_different_input_does_not_duplicate_the_original_request(self):
        case = dict(self.first, complete=False)
        memo = "재조회"
        first = self.save(case, memo)
        self.save(dict(case, receipts=[dict(id="G1", qty=90)]))
        self.save(dict(case, receipts=[dict(id="G1", qty=95)]))
        self.assertEqual(self.save(case, memo), first)

    def test_legacy_note_is_never_backfilled_from_new_receipts(self):
        legacy = dict(action="입고 내역 재조회", memo="다시 확인")
        case = dict(self.first, complete=False)
        self.save(case)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE reviews SET notes=?", (json.dumps([legacy]),))
        self.assertEqual(self.save(case, legacy["memo"])["notes"], [legacy])
        newer = dict(case, receipts=[dict(id="N", qty=0)])
        state = self.save(newer, legacy["memo"])
        self.assertEqual(state["notes"], [legacy, dict(legacy, observed=0, evidence_ids=["N"])])

    def test_untagged_note_is_never_assigned_to_a_later_snapshot(self):
        first = self.save(self.first, "전표 요청")
        numbered = dict(self.first, snapshot_seq=0)
        self.save(numbered)
        state = self.save(numbered, "전표 요청")
        self.assertEqual(state["notes"], first["notes"] + [
            dict(action="추가 입고 전표 확인", memo="전표 요청", snapshot_seq=0,
                 observed=80, evidence_ids=["G1"])])
        self.assertEqual(state, self.save(numbered, "전표 요청"))

    def test_keep_original_after_update(self):
        initial = self.save(self.first, "문의")
        later = self.save(dict(self.first, complete=False), "재조회")
        self.assertEqual(later["first"], initial["first"])
        self.assertEqual(later["first"]["result"]["gap"], 20)
        self.assertEqual(len(later["notes"]), 2)

    def test_same_input_reinterpreted_after_a_timeout_retains_both_decisions(self):
        first = self.save(dict(self.first, snapshot_seq=1, complete=False), "재조회")
        rows = self.first["receipts"] + [dict(id="G2", text="오늘 오전에 20개 전부 입고됐습니다.")]
        case = dict(self.first, snapshot_seq=2, receipts=rows)
        old = partial(run, extract=baseline)
        prior = old(case)["result"]
        self.assertEqual(prior["observed"], 80)
        with patch("sandbox.review.run", old):
            saved = review(self.db, case, prior, "원문 문의")
        for attempt in (dict(case, receipts=rows[::-1]), case, case):
            state = self.save(attempt)
            self.assertEqual(state["first"], first["first"])
            self.assertEqual(state["notes"], saved["notes"])
            self.assertEqual(state["snapshot_first_result"], prior)
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
            original, latest, notes = map(json.loads, row)
        self.assertEqual(original, first["first"])
        self.assertEqual(latest["snapshot_first_result"], prior)
        self.assertEqual(latest["result"]["decision"], "MATCHED")
        self.assertEqual(notes, saved["notes"])
        with self.assertRaises(SnapshotError):
            review(self.db, case, prior, "과거 판정")
        self.assertEqual(self.save(case), state)
        newer = self.save(dict(case, snapshot_seq=3))
        self.assertNotIn("snapshot_first_result", newer)
        self.assertEqual(newer["notes"], saved["notes"])

    def test_changed_unnumbered_source_is_not_a_reinterpretation(self):
        self.save(dict(self.first, complete=False), "재조회")
        self.save(self.first, "전표 확인")
        full = dict(self.first, receipts=[dict(id="G1", qty=100)])
        self.assertNotIn("snapshot_first_result", self.save(full))

    def test_scenarios_are_isolated(self):
        self.save(self.first, "문의")
        for key in ("invoice", "case_id"):
            self.assertEqual(self.save(dict(self.first, **{key: "other"}))["notes"], [])

    def test_reused_invoice_cannot_move_notes_to_a_different_line(self):
        original = self.save(self.first, "품목 A 확인")
        for change in (dict(po="PO-99"), dict(item="B")):
            other = dict(self.first, **change)
            with self.subTest(change=change), self.assertRaises(SnapshotError):
                self.save(other, "다른 품목 메모")
            with self.assertRaises(SnapshotError):
                self.save(dict(other, snapshot_seq=2, receipts=[dict(id="F", qty=100)]))
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT latest, notes FROM reviews").fetchall()
            self.assertEqual(json.loads(row[0]), original["first"])
            self.assertEqual(json.loads(row[1]), original["notes"])
            self.assertEqual(db.execute("SELECT count(*) FROM snapshot_heads").fetchone()[0], 0)

    def test_first_numbered_match_binds_invoice_even_without_a_review(self):
        self.assertIsNone(self.save(dict(self.first, snapshot_seq=1, receipts=[dict(id="F", qty=100)])))
        with self.assertRaises(SnapshotError):
            self.save(dict(self.first, snapshot_seq=2, item="B"), "다른 품목")
        accepted = self.save(dict(self.first, snapshot_seq=2), "정상 갱신")
        self.assertEqual([n["memo"] for n in accepted["notes"]], ["정상 갱신"])

    def test_unlinked_documents_cannot_read_existing_notes(self):
        self.save(self.first, "기존 메모")
        for change in (dict(linked=False), dict(linked="true"), dict(item=None), dict(po=" ")):
            with self.subTest(change=change), self.assertRaises(SnapshotError):
                self.save(dict(self.first, **change))
        for field in ("po", "item"):
            with self.assertRaises(SnapshotError):
                self.save({k: v for k, v in self.first.items() if k != field})

    def test_foreign_invoice_reference_cannot_read_or_append_notes_or_advance_sequence(self):
        initial = self.save(dict(self.first, snapshot_seq=3), "원래 메모")
        retry = dict(self.first, snapshot_seq=4, receipts=[dict(id="new", qty=100)])
        for field in ("order_invoice", "page_invoice"):
            for note in (None, "엉뚱한 메모"):
                with self.subTest(field=field, note=note), self.assertRaisesRegex(SnapshotError, "청구번호"):
                    self.save(dict(retry, **{field: "INV-18"}), note)
        accepted = self.save(dict(retry, page_invoice=retry["invoice"]))
        self.assertEqual(accepted, initial)

    def test_unusable_keys_fail_before_creating_a_database(self):
        for key in ("case_id", "invoice"):
            missing = dict(self.first)
            del missing[key]
            with self.assertRaises(SnapshotError):
                self.save(missing)
            for value in (None, "", " ", " 7", "7 ", "A\nB", "\u200b", 7, True, [], {}):
                with self.subTest(key=key, value=value), self.assertRaises(SnapshotError):
                    self.save(dict(self.first, **{key: value}), "저장 금지")
        self.assertFalse(self.db.exists())

    def test_numeric_key_cannot_read_or_change_an_existing_text_key(self):
        for key in ("case_id", "invoice"):
            original = dict(self.first, **{key: "7"}, snapshot_seq=1)
            first = self.save(original, "원본 메모")
            for note in (None, "다른 메모"):
                with self.assertRaises(SnapshotError):
                    self.save(dict(original, **{key: 7}, snapshot_seq=2), note)
            self.assertEqual(self.save(original), first)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reviews").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM snapshot_heads").fetchone()[0], 2)

    def test_mismatched_result_cannot_change_review(self):
        result = run(dict(self.first, case_id="other"))["result"]
        with self.assertRaises(SnapshotError):
            review(self.db, self.first, result)
        self.assertFalse(self.db.exists())

    def test_same_case_cannot_mix_a_new_timeout_with_an_old_result(self):
        initial = self.save(dict(self.first, snapshot_seq=1), "전표 문의")
        full = dict(self.first, snapshot_seq=2, receipts=[dict(id="G", qty=100)])
        self.save(full)
        partial = dict(self.first, snapshot_seq=3, complete=False, source_error="timeout")
        with closing(sqlite3.connect(self.db)) as db:
            before = list(db.iterdump())
            for previous, note in ((full, None), (self.first, "잘못된 메모")):
                with self.assertRaisesRegex(SnapshotError, "현재 조회 자료"):
                    review(self.db, partial, run(previous)["result"], note)
                self.assertEqual(list(db.iterdump()), before)
            state = self.save(partial, "다시 조회")
            latest, = db.execute("SELECT latest FROM reviews").fetchone()
        self.assertEqual(json.loads(latest)["result"], run(partial)["result"])
        self.assertEqual(state["first"], initial["first"])
        self.assertEqual(state["notes"][-1], dict(action="입고 내역 재조회", memo="다시 조회",
                                                 snapshot_seq=3, observed=80, evidence_ids=["G1"]))

    def test_review_checks_evidence_and_action_even_when_decision_agrees(self):
        case = dict(self.first, receipts=[dict(id="R", text="80개 검수 완료")])
        result = run(case)["result"]
        for change in (dict(received=80.0), dict(duplicates=False), dict(evidence_ids=["old"]),
                       dict(reasons=[]), dict(action="입고 내역 재조회")):
            with self.subTest(change=change), self.assertRaises(SnapshotError):
                review(self.db, case, dict(result, **change), "전표 문의")
        self.assertFalse(self.db.exists())
        state = review(self.db, case, dict(reversed(list(result.items()))), "전표 문의")
        self.assertEqual(state["first"]["result"], result)
        self.assertEqual(state["notes"], [
            dict(action="추가 입고 전표 확인", memo="전표 문의", observed=80, evidence_ids=["R"])])

    def test_conflicting_legacy_identity_is_not_reassigned(self):
        case = dict(self.first, invoice="7", snapshot_seq=1)
        self.save(case, "기존 메모")
        for table, field, change in (
                ("reviews", "original", {"invoice": 7}), ("reviews", "latest", {"invoice": 7}),
                ("snapshot_heads", "snapshot", {"invoice": 7}),
                ("reviews", "original", {"item": "B"}), ("reviews", "latest", {"po": "PO-99"}),
                ("snapshot_heads", "snapshot", {"linked": False})):
            with self.subTest(field=field, change=change), closing(sqlite3.connect(self.db)) as db:
                raw, = db.execute(f"SELECT {field} FROM {table}").fetchone()
                stored = json.loads(raw)
                source = stored if field == "snapshot" else stored["input"]
                source.update(change)
                db.execute(f"UPDATE {table} SET {field}=?", (json.dumps(stored),))
                db.commit()
                before = list(db.iterdump())
                with self.assertRaises(SnapshotError):
                    self.save(dict(case, snapshot_seq=2), "다른 메모")
                self.assertEqual(before, list(db.iterdump()))
                db.execute(f"UPDATE {table} SET {field}=?", (raw,))
                db.commit()

    def test_catalog_requires_one_valid_record_for_requested_id(self):
        with self.assertRaises(SnapshotError):
            catalog_for([self.first, dict(self.first, invoice="INV-18")], ["S1"])
        for invalid in ({"case_id": []}, {}):
            with self.assertRaises(SnapshotError):
                catalog_for([invalid], ["S1"])

    def test_match_never_opens_a_review(self):
        full = dict(self.first, receipts=[dict(id="F", qty=100)])
        self.assertIsNone(self.save(full))
        self.assertFalse(self.db.exists())
        self.save(self.first, "문의")
        self.assertIsNone(self.save(dict(full, case_id="other")))
        self.assertIsNone(self.save(dict(full, invoice="other")))
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT latest FROM reviews").fetchall()
        self.assertEqual(json.loads(row[0])["result"]["decision"], "HOLD")

    def test_successful_retry_preserves_buyer_and_original_timeout(self):
        first = self.save(dict(self.first, complete=False, source_error="timeout"), "재조회 요청")
        full = dict(self.first, receipts=self.first["receipts"] + [dict(id="F", qty=20)])
        self.assertEqual(self.save(full), first)
        self.assertEqual(self.save(full), first)
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        original, latest, notes = map(json.loads, row)
        self.assertEqual(original["input"]["source_error"], "timeout")
        self.assertIsNone(original["result"]["received"])
        self.assertEqual(latest["result"]["decision"], "MATCHED")
        self.assertEqual(latest["result"]["received"], 100)
        self.assertEqual(latest["input"], full)
        self.assertEqual(notes, [dict(action="입고 내역 재조회", memo="재조회 요청",
                                     observed=80, evidence_ids=["G1"])])
        reopened = self.save(self.first)
        self.assertEqual(reopened, first)
        with closing(sqlite3.connect(self.db)) as db:
            latest, = db.execute("SELECT latest FROM reviews").fetchone()
        self.assertEqual(json.loads(latest)["result"]["decision"], "HOLD")

    def test_cli_retry_updates_existing_record(self):
        root = Path(__file__).resolve().parents[1]
        output = subprocess.check_output([sys.executable, "examples/retry.py"], cwd=root,
                                         encoding="utf8")
        self.assertIn("최초 NEEDS_DATA · 최신 MATCHED · 메모 1 건", output)
        self.assertEqual(output.count("누락 페이지 재조회 요청"), 3)
        self.assertEqual(output.count("page 2 timeout"), 3)
        self.assertIn("조회 순번 4 · 청구번호 누락", output)
        self.assertNotIn("저장 금지", output)
        self.assertIn("기존 청구와 발주번호 또는 품목이 일치하지 않습니다.", output)
        self.assertIn('JSON 필드 중복 "complete"', output)
        self.assertIn("입고 페이지 청구번호 INV-18 · 전표 합계 100", output)
        self.assertIn("입고 페이지 청구번호 INV-17 · 전표 합계 100", output)
        self.assertEqual(output.count("저장 유지 | 순번 3 · HOLD · 부족 20 · 메모 1 건"), 5)
        retry, comparison = output.split("별도 모의 시험 |")
        self.assertEqual(retry.count("MATCHED → 대조 완료"), 1)
        self.assertNotIn("동일 자료 재판정", retry)
        self.assertIn("입고 100 · 차이 0 | MATCHED", comparison)
        self.assertIn("동일 자료 재판정 | 입고 자료 변경 없음", comparison)
        self.assertIn("이 자료의 첫 판정 | G1, G2 | 관측 80", comparison)
        self.assertIn("최초 판정 | G1 | 관측 80", comparison)
        self.assertIn("조회 순번 2 유지 · 최초 판정과 메모 2 건 보존", comparison)
        repeated, unnumbered = output.split("같은 메모 재전송 |")[1].split("순번 없는 조회 |")
        self.assertIn("조회 0 · 관측 80 · 저장 직후 메모 1 건 · 재전송 후 1 건", repeated)
        self.assertIn("조회 1 · 관측 90 · 저장 직후 메모 2 건 · 재전송 후 2 건", repeated)
        self.assertIn("G1, G2 | 입고 95 · 5개 부족 | HOLD", repeated)
        self.assertIn("검토함 · 현재 조회 2", repeated)
        for seq, qty in enumerate((80, 90)):
            line = f"조회 {seq} | 작성 당시 G1 · 관측 {qty}개 | 입고 내역 재조회 → 누락 페이지 확인 요청"
            self.assertEqual(repeated.count(line), 1)
        unnumbered = unnumbered.split("거래 연결 시험 |")[0]
        self.assertIn("입고 90 · 10개 부족 | HOLD", unnumbered)
        self.assertIn("검토함 | 담당자 확인 중 · 메모 2 건", unnumbered)
        for qty in (80, 90):
            self.assertEqual(unnumbered.count(f"작성 당시 G1 · 관측 {qty}개 | 입고 내역 재조회 → 누락 페이지 확인 요청"), 1)
        self.assertIn("저장 거부 | 현재 조회 자료와 판정이 일치하지 않습니다.", output)
        self.assertIn("저장 유지 | 순번 4", output)
        self.assertEqual(output, (root / "evidence/retry.txt").read_text(encoding="utf8"))

    def test_stale_success_cannot_replace_a_newer_shortfall(self):
        first = self.save(dict(self.first, snapshot_seq=1, complete=False), "재조회")
        self.save(dict(self.first, snapshot_seq=3), "전표 확인")
        with self.assertRaises(SnapshotError):
            self.save(dict(self.first, snapshot_seq=2, receipts=[dict(id="F", qty=100)]))
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT original, latest, notes FROM reviews").fetchall()
        original, latest, notes = map(json.loads, row)
        self.assertEqual(original, first["first"])
        self.assertEqual(latest["result"]["gap"], 20)
        self.assertEqual(latest["input"]["snapshot_seq"], 3)
        self.assertEqual([n["memo"] for n in notes], ["재조회", "전표 확인"])

    def test_late_timeout_cannot_reopen_a_versioned_first_match(self):
        full = dict(self.first, snapshot_seq=8, receipts=[dict(id="F", qty=100)])
        self.assertIsNone(self.save(full))
        with self.assertRaises(SnapshotError):
            self.save(dict(self.first, snapshot_seq=7, complete=False), "과거 메모")
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reviews").fetchone()[0], 0)
        state = self.save(dict(self.first, snapshot_seq=9))
        self.assertFalse(state["notes"])
        self.assertEqual(state["first"]["result"]["decision"], "HOLD")

    def test_same_sequence_can_reorder_receipts_but_cannot_change_them(self):
        rows = [dict(id="X", qty=34), dict(id="Y", qty=46)]
        case = dict(self.first, snapshot_seq=0, receipts=rows)
        first = self.save(case, "문의")
        self.assertEqual(self.save(dict(case, receipts=rows[::-1]), "문의"), first)
        with self.assertRaises(SnapshotError):
            self.save(dict(case, complete=False), "잘못된 메모")
        self.assertEqual(self.save(case), first)

    def test_numbering_is_scoped_to_scenario_and_invoice(self):
        self.save(self.first)
        self.save(dict(self.first, snapshot_seq=4))
        with self.assertRaises(SnapshotError):
            self.save(self.first, "순번 없음")
        for key in ("invoice", "case_id"):
            self.assertIsNotNone(self.save(dict(self.first, snapshot_seq=1, **{key: "other"})))

    def test_invalid_sequence_never_enters_the_queue(self):
        for value in (True, False, -1, "1", None, 1.0):
            with self.subTest(seq=value), self.assertRaises(SnapshotError):
                self.save(dict(self.first, snapshot_seq=value))

    def test_snapshot_and_review_rollback_together(self):
        self.save(dict(self.first, snapshot_seq=1))
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("""CREATE TRIGGER reject_write BEFORE UPDATE ON reviews
                          BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                self.save(dict(self.first, snapshot_seq=3))
            db.execute("DROP TRIGGER reject_write")
        self.assertIsNotNone(self.save(dict(self.first, snapshot_seq=2)))

    def test_concurrent_writers_keep_the_highest_source_sequence(self):
        self.save(dict(self.first, snapshot_seq=0), "최초 확인")

        def write(seq):
            try:
                self.save(dict(self.first, snapshot_seq=seq, complete=bool(seq % 2)))
            except SnapshotError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=5) as pool:
            accepted = list(pool.map(write, range(1, 51)))
        self.assertTrue(accepted[-1])
        with closing(sqlite3.connect(self.db)) as db:
            (row,) = db.execute("SELECT latest, notes FROM reviews").fetchall()
            (head,) = db.execute("SELECT snapshot FROM snapshot_heads").fetchall()
        self.assertEqual(json.loads(head[0])["snapshot_seq"], 50)
        self.assertEqual(json.loads(row[0])["input"]["snapshot_seq"], 50)
        self.assertEqual(json.loads(row[1])[0]["memo"], "최초 확인")
