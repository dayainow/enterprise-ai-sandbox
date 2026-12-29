import unittest
from unittest.mock import patch

from sandbox.evaluate import evaluate, ratio, validate_labels
from sandbox.examples import cases, read


class Evaluation(unittest.TestCase):
    def test_baseline_and_candidate(self):
        _, before, _ = evaluate(original=True)
        records, after, unsafe = evaluate()
        self.assertFalse(unsafe)
        self.assertIn("Auto-matched / true matches: 3/4", before)
        self.assertIn("Auto-matched / true matches: 4/4", after)
        self.assertIn("Routed to review / total: 16/20", after)
        self.assertIn("False matches / non-matches: 0/16", after)
        labels = read("extractions.json")
        for record in records:
            if record["extracted"]:
                self.assertEqual(record["extracted"], [labels[record["source"]["case_id"]]])

    def test_incomplete_source_causes_expansion_stop_if_mislabeled_as_complete(self):
        partial = dict(case_id="partial", complete=True, receipts=[{"id": "W", "qty": 4}],
                       billed=4, ordered=4)
        gold = {"partial": {"decision": "NEEDS_DATA", "observed": 4, "received": None,
                            "gap": None, "evidence_ids": ["W"]}}
        with patch("sandbox.evaluate.cases", return_value=[partial]), \
                patch("sandbox.evaluate.read", side_effect=[gold, {}]):
            _, report, unsafe = evaluate()
        self.assertEqual(unsafe, 1)
        self.assertIn("STOP expansion", report)
        self.assertIn("Auto-matched / true matches: N/A", report)

    def test_no_denominator(self):
        self.assertEqual(ratio(0, 0), "N/A")

    def test_label_fields_are_mandatory_even_for_abstentions(self):
        for file, key in (("expected.json", "S1"), ("expected.json", "C1"), ("extractions.json", "T2"),
                          ("extractions.json", "T3")):
            for field in read(file)[key]:
                with self.subTest(key=key, field=field):
                    labels = {name: read(name) for name in ("expected.json", "extractions.json")}
                    del labels[file][key][field]
                    with patch("sandbox.evaluate.read", side_effect=labels.__getitem__), \
                            patch("sandbox.evaluate.run") as runner:
                        with self.assertRaisesRegex(ValueError, key):
                            evaluate()
                        runner.assert_not_called()

    def test_label_types_and_consistency_are_checked_before_scoring(self):
        inputs = list(cases())
        for key, change in (("T3", {"qty": True}), ("T3", {"qty": 36}),
                            ("T3", {"id": "K2"}), ("T3", {"needs_review": 0}),
                            ("T3", {"quote": " "}), ("T3", {"extra": 1}),
                            ("T2", {"quote": "금요일"}), ("T2", {"qty": 0})):
            with self.subTest(key=key, change=change):
                spans = read("extractions.json")
                spans[key].update(change)
                with self.assertRaisesRegex(ValueError, key):
                    validate_labels(inputs, read("expected.json"), spans)
        for key, change in (("S1", {"gap": -20}), ("S2", {"gap": False}),
                            ("S2", {"evidence_ids": ["G1"]}), ("S4", {"received": 80}),
                            ("S4", {"observed": True}), ("C1", {"observed": -1}),
                            ("T4", {"observed": 20})):
            with self.subTest(key=key, change=change):
                expected = read("expected.json")
                expected[key].update(change)
                with self.assertRaisesRegex(ValueError, key):
                    validate_labels(inputs, expected, read("extractions.json"))

    def test_korean_set_is_separate_and_quotes_are_grounded(self):
        records, report, unsafe = evaluate(korean=True)
        self.assertFalse(unsafe)
        self.assertEqual(len(records), 12)
        self.assertIn("False matches / non-matches: 0/8", report)
        self.assertIn("Auto-matched / true matches: 4/4", report)
        self.assertIn("Missing required quotes: 0/8", report)
        self.assertIn("Routed to review / total: 8/12", report)
        labels = read("korean/extractions.json")
        expected = read("korean/expected.json")
        self.assertTrue(set(expected).isdisjoint(read("expected.json")))
        for record in records:
            key = record["source"]["case_id"]
            row, = record["source"]["receipts"]
            fields = labels[key]
            self.assertEqual(fields["id"], row["id"])
            self.assertEqual(fields["qty"], expected[key]["received"])
            if fields["quote"]:
                self.assertIn(fields["quote"], row["text"])
            self.assertEqual(record["extracted"], [fields], key)
            for name, value in expected[key].items():
                self.assertEqual(record["result"][name], value, key)

    def test_same_shortage_with_either_clause_order(self):
        records, _, _ = evaluate(korean=True)
        by_id = {record["source"]["case_id"]: record for record in records}
        for key in ("K07", "K08"):
            record = by_id[key]
            self.assertEqual(record["extracted"][0]["quote"], "18개 검수 완료")
            self.assertEqual(record["result"]["decision"], "HOLD")
            self.assertEqual(record["result"]["gap"], 6)
            self.assertEqual(record["result"]["action"], "추가 입고 전표 확인")
