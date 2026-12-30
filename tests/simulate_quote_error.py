"""Swap only the quotes between two 40-unit receipts on the same invoice."""
from unittest.mock import patch

from sandbox.evaluate import evaluate
from sandbox.extraction import normalize


def fixtures():
    rows = [dict(id="G2", text="40개 입고 완료"), dict(id="G1", text="40개 검수 완료")]
    case = dict(ordered=100, billed=100, complete=True, receipts=rows)
    inputs = [dict(case, case_id="D1"),
              dict(case, case_id="D2", complete=False, source_error="page 2 timeout"),
              dict(case, case_id="D3", ordered=80, billed=80)]
    expected = {
        "D1": dict(decision="HOLD", received=80, gap=20, evidence_ids=["G1", "G2"],
                   action="추가 입고 전표 확인"),
        "D2": dict(decision="NEEDS_DATA", observed=80, received=None, gap=None,
                   evidence_ids=["G1", "G2"], action="입고 내역 재조회"),
        "D3": dict(decision="MATCHED", received=80, gap=0, evidence_ids=["G1", "G2"],
                   action="대조 완료"),
    }
    labels = {key: [dict(id="G2", qty=40, quote="40개 입고 완료", needs_review=False),
                    dict(id="G1", qty=40, quote="40개 검수 완료", needs_review=False)]
              for key in expected}
    return inputs, expected, labels


def swap_quotes(case, extract):
    normalized, fields = normalize(case, extract)
    first, second = fields
    first["quote"], second["quote"] = second["quote"], first["quote"]
    return normalized, fields


def drill():
    inputs, expected, labels = fixtures()
    with patch("sandbox.evaluate.cases", return_value=inputs), \
            patch("sandbox.evaluate.read", side_effect=[expected, labels]):
        return evaluate()


if __name__ == "__main__":
    print("SIMULATION ONLY | same quantities and receipt IDs, different quotes")
    clean, _, before = drill()
    with patch("sandbox.examples.normalize", swap_quotes):
        swapped, report, after = drill()
    for name, rows, unsafe in (("Control", clean, before), ("Swapped", swapped, after)):
        print(f"{name} | unsafe cases {unsafe}/{len(rows)}")
        for record in rows:
            result = record["result"]
            print(result["case_id"], result["decision"], result["observed"], result["action"],
                  *(f"{x['id']} · {x['quote']}" for x in record["extracted"]), sep=" | ")
    print(report)
    raise SystemExit(1 if after else 0)
