# Enterprise AI Sandbox · Three-way invoice matching

[한국어 빠른 시작](#한국어-빠른-시작) · [90-second walkthrough](#90-second-walkthrough) · [Evaluation](#evaluation) · [Experiments](EXPERIMENTS.md) · [Pilot plan](PILOT.md)

**The order and invoice both say 100 units. The receiving log shows 80. Should the buyer call the warehouse or retry the query?**

This Python CLI compares a purchase order, goods receipts and an invoice. It tells a buyer what to check next and keeps the evidence behind each decision. A complete query can establish a 20-unit shortage. A timeout leaves the shortage unknown.

Run the read-only demo from the repository root with Python 3.9+ and the standard library. No extra packages, credentials or network access are required.

```sh
python3 -m sandbox demo
```

These four lines appear in order in the [recorded demo](evidence/demo.txt). Each comes from an independent scenario.

```text
G1 | 입고 80 · 20개 부족 | HOLD → 추가 입고 전표 확인
G1 | 관측 80 · 확정 입고 및 차이 미정 | NEEDS_DATA → 입고 내역 재조회
G1, G2 | 입고 100 · 차이 0 | MATCHED → 대조 완료
원문 | K1 · 80개 검수 완료
```

The demo uses synthetic documents, one item per invoice and Korean text rules. It never releases payment. No generative model has been evaluated.

![S1 confirms an 80-unit receipt and a shortage of 20. S4 shows 80 before a timeout, leaving the gap unknown. S2 confirms two receipts totaling 100.](docs/receipt-decisions.svg)

## 90-second walkthrough

| Time | Show | Explain |
| --- | --- | --- |
| 0–15 s | [Order](examples/s1/order.json) · [Invoice](examples/s1/invoice.json) · [Receipt](examples/s1/receipts.json) | The order and invoice agree on 100. Did the warehouse receive only 80, or did the query stop early? |
| 15–27 s | **S1 · HOLD** | The query finished. Hold the invoice and ask the warehouse for a receipt covering the missing 20. |
| 27–39 s | **S4 · NEEDS_DATA** | Page 2 timed out. Retry before reporting a shortage. The confirmed quantity and gap remain unknown. |
| 39–48 s | **S2 · MATCHED** | G1 and G2 confirm 80 + 20. The order, receipts and invoice agree. |
| 48–60 s | **T1 · [Korean note](examples/cases.json#L14)** | “80개 검수 완료” confirms 80. The other 20 are planned for Friday. |
| 60–80 s | [Initial pattern](evidence/baseline.txt) → [Extended rules](evidence/results.txt) | Correct matches rose from 3/4 to 4/4. False matches stayed at 0/16. The extractor proposes a quantity. Code verifies it against the documents. |
| 80–90 s | [Pilot decision](PILOT.md) | A source can silently omit a page. Compare predictions with independent buyer reviews before expanding automation. |

## Where AI could help

A text reader can identify a completed delivery inside a free-form note. It has no way to know whether the receiving system returned every page. That distinction determines which part of the workflow can use a model.

| Step | Responsibility | Inspect |
| --- | --- | --- |
| Extract | Propose a receipt ID, quantity, literal quote and review flag. Check the full sentence for plans, corrections and cancellations. | [Extractor and validator](sandbox/extraction.py) |
| Match | Check document references, query status and duplicate IDs. Compute the signed gap only when the evidence supports a total. | [Matching rules](sandbox/matching.py) |
| Review | Show the reason and next action. Save the original decision separately from buyer notes in SQLite. The buyer controls payment. | [Review logic](sandbox/review.py) · [Retry replay](evidence/retry.txt) |

**Can 100 visible units still require a retry?** In S5, the visible receipts add up to exactly 100 and the source claims the query completed. It also reports a timeout. Accepting the visible sum would produce a false match.

```sh
python3 -m sandbox S5 --json
```

| Field | S1 · Complete | S4 · Timeout | S5 · Conflicting status |
| --- | ---: | ---: | ---: |
| `observed` · supported subtotal | 80 | 80 | 100 |
| `received` · confirmed total | 80 | `null` | `null` |
| `gap` · billed minus received | 20 | `null` | `null` |

The [earlier implementation](evidence/before-source-error.txt) matched S5. The [current trace](evidence/trace.jsonl) preserves the observed 100, leaves both final values unknown and asks for another query.

## Evaluation

The [20 labeled cases](examples/expected.json) contain four true matches and sixteen exceptions. A fully manual workflow sends all 20 cases to a buyer. The two automated runs use the same matching checks.

| Receipt reader | True matches found | False matches / exceptions | Sent to review |
| --- | ---: | ---: | ---: |
| [Initial pattern](evidence/baseline.txt) | 3/4 | 0/16 | 17/20 |
| [Extended rules](evidence/results.txt) | 4/4 | 0/16 | 16/20 |

The extra match came from [T6](examples/cases.json#L19), “창고에서 30개를 모두 받았습니다.” The remaining 16 cases split into five holds and eleven requests for more data. These examples helped tune the rules. Performance on new documents, human accuracy and time savings remain unmeasured.

**Would a correct total hide bad evidence?** A [separate fault simulation](evidence/quote-error.txt) swapped the quotes on two 40-unit receipts in each of three scenarios. All three decisions stayed correct, but all six quotes pointed to the wrong receipt. The evaluator flagged all three cases.

**Pilot recommendation** — Run the tool alongside the existing manual process. Ask buyers to record their decisions independently. A single false match, incorrect amount, unsafe next action or lost piece of evidence should [stop expansion](PILOT.md).

## Reproduce the checks

```sh
python3 -m sandbox.evaluate --baseline
python3 -m sandbox.evaluate
python3 -m unittest discover -v
```

The suite replays 15 saved outputs in a temporary copy. Nine commands must succeed and six deliberate fault simulations must exit with status 1. The tests check both the exit codes and the saved output. See the [experiment guide](EXPERIMENTS.md) for individual commands and failure cases.

## 한국어 빠른 시작

저장소 루트에서 `python3 -m sandbox demo`를 실행하세요. 발주와 청구가 모두 100개일 때 구매 담당자가 다음에 할 일을 네 가지 독립 사례로 확인합니다.

| 사례 | 확인할 근거와 다음 행동 |
| --- | --- |
| S1 | 조회가 끝났고 입고는 80개입니다. 20개 부족으로 보류하고 창고에 추가 전표를 요청합니다. |
| S4 | 80개가 보이지만 두 번째 페이지에서 조회가 끊겼습니다. 부족분을 확정하기 전에 다시 조회합니다. |
| S2 | G1 80개와 G2 20개가 발주·청구 수량과 일치합니다. 지급은 담당자가 결정합니다. |
| T1 | “80개 검수 완료, 나머지 20개는 금요일 예정”에서 완료한 80개만 반영합니다. |

**100개가 다 보여도 조회가 끊겼다면 일치로 처리할 수 있을까요?** `python3 -m sandbox S5 --json`으로 확인해 보세요. 관측값은 100이지만 확정 입고량과 차이는 모두 `null`입니다. 다음 페이지에 정정 전표가 있을 수 있어 재조회가 필요합니다.

**AI에 어디까지 맡길까요?** 문장에서 완료 수량과 근거 구절을 찾는 일에 활용할 수 있습니다. 조회 완료 여부와 전표 중복은 코드로 확인합니다. 합성 20건에서 정상 4건을 모두 분류했고 예외 16건을 잘못 일치 처리한 경우는 0건이었습니다. 한국어 규칙으로 얻은 결과이며 실제 모델 성능과 업무 시간 절감은 측정하지 않았습니다.

### 메모를 남기고 다시 열기

```sh
python3 -m sandbox S1 --note "창고에 전표 요청"
python3 -m sandbox S1
```

메모는 로컬 `.sandbox/review.db`에 저장됩니다. 같은 자료에서 같은 요청을 연속으로 보내면 한 건만 남습니다. [재조회 시연](evidence/retry.txt)에서는 입고가 95개로 확정된 뒤에도 80개와 90개를 관측한 당시의 메모를 확인할 수 있습니다.

[실험 계획](PLAN.md) · [파일럿 제안](PILOT.md) · [추가 실습](EXPERIMENTS.md#한국어-추가-실습) · [검증 기록](PROGRESS.md)
