# Enterprise AI Sandbox · Three-way matching

**The purchase order and invoice both say 100 units. The receiving log shows 80. Should the buyer call the warehouse or retry the query?**

[한국어 빠른 시작](#한국어-빠른-시작) · [90-second walkthrough](#90-second-walkthrough) · [Buyer pilot](PILOT.md) · [All experiments](EXPERIMENTS.md)

From the repository root, run this read-only demo with Python 3.9+ and the standard library. It needs no API key, network connection or additional packages.

```sh
python3 -m sandbox demo
```

The [recorded run](evidence/demo.txt) includes these four lines in order.

```text
G1 | 입고 80 · 20개 부족 | HOLD → 추가 입고 전표 확인
G1 | 관측 80 · 확정 입고 및 차이 미정 | NEEDS_DATA → 입고 내역 재조회
G1, G2 | 입고 100 · 차이 0 | MATCHED → 대조 완료
원문 | K1 · 80개 검수 완료
```

These are independent, synthetic cases for one item. The demo uses Korean text rules. It never releases payment. No generative model has been evaluated.

## 90-second walkthrough

| Time | What to show | What to explain |
| --- | --- | --- |
| 0–15 s | [Order](examples/s1/order.json) · [Invoice](examples/s1/invoice.json) · [Receipt](examples/s1/receipts.json) | The order and invoice agree on 100. Is the receipt for 80 the whole delivery or just the first page? |
| 15–27 s | Run the command above. Start at **S1**. | The query finished. G1 confirms 80. Hold the invoice and ask the warehouse for another receipt covering the missing 20. |
| 27–39 s | **S4** shows the same 80 and `page 2 timeout`. | Retry the query. Only a subtotal is known. The confirmed quantity and gap stay empty. |
| 39–48 s | **S2** shows G1 and G2. | The complete query returns 80 + 20. The order, receipts and invoice agree. |
| 48–60 s | **T1** quotes “80개 검수 완료”. | The [full note](examples/cases.json#L14) also mentions 20 units planned for Friday. Only the completed 80 count. |
| 60–80 s | Compare the [initial pattern](evidence/baseline.txt) and [extended rules](evidence/results.txt). | Correct matches rose from 3/4 to 4/4. False matches stayed at 0/16. The text reader supplies evidence. Code checks the totals. |
| 80–90 s | [Pilot decision](PILOT.md) | A missing page can still go undetected if the source reports success. Compare with manual reviews and keep payment authority with the buyer. |

## What changed in the 20 cases?

| Method | Correct matches / normal cases | False matches / exceptions | Sent to review |
| --- | ---: | ---: | ---: |
| Manual review | 0/4 automated | No automatic decisions | 20/20 |
| [Initial pattern](evidence/baseline.txt) | 3/4 | 0/16 | 17/20 |
| [Extended rules](evidence/results.txt) | 4/4 | 0/16 | 16/20 |

[T6](examples/cases.json#L19) accounts for the extra match. The reader recognized “창고에서 30개를 모두 받았습니다.” The team would still review five holds and eleven requests for more data. The rules were tuned on these examples. Accuracy on new documents, buyer effort and time savings remain unknown.

**Why separate extraction from matching?** A reader can help interpret a receipt, but a phrase alone cannot establish that the query finished. The [extractor](sandbox/extraction.py) proposes a receipt ID, quantity, literal quote and review flag. The [matcher](sandbox/matching.py) checks document identity, duplicate receipts and query status before computing a gap. Treating the first visible quantity as final would turn S4 into a false shortage.

## Verify the result

```sh
python3 -m sandbox.evaluate
python3 -m unittest discover -v
```

The suite replays 15 saved outputs, including six deliberately faulty runs. See the [per-case trace](evidence/trace.jsonl), [reproduction guide](EXPERIMENTS.md) and [rollback criteria](PILOT.md).

## 한국어 빠른 시작

저장소 루트에서 `python3 -m sandbox demo`를 실행합니다. 네 사례는 서로 독립적입니다.

| 사례 | 구매 담당자의 판단 |
| --- | --- |
| S1 | 조회가 끝났습니다. 20개 부족으로 보류하고 창고에 추가 전표를 요청합니다. |
| S4 | 80개가 보이지만 두 번째 페이지에서 조회가 끊겼습니다. 부족분을 확정할 수 없어 다시 조회합니다. |
| S2 | G1 80개와 G2 20개를 합하면 발주·청구와 일치합니다. 지급 여부는 담당자가 결정합니다. |
| T1 | “80개 검수 완료, 나머지 20개는 금요일 예정”에서 완료한 80개만 반영합니다. |

**100개가 다 보여도 조회가 끊겼다면 일치로 처리할 수 있을까요?** `python3 -m sandbox S5 --json`으로 확인해 보세요. 관측값은 100이지만 확정 입고량과 차이는 모두 `null`입니다. 다음 페이지에 정정 전표가 있을 수 있어 재조회가 필요합니다.

**AI에 어디까지 맡길까요?** 문장에서 완료 수량과 근거 구절을 찾는 일에 활용할 수 있습니다. 조회 완료 여부와 전표 중복은 코드로 확인하고 지급은 담당자가 결정합니다. 여기서는 합성 자료와 한국어 규칙으로 이 분담을 시험했습니다. 실제 모델 성능과 업무 시간 절감은 측정하지 않았습니다.

`python3 -m sandbox S1 --note "창고에 전표 요청"`으로 메모를 남긴 뒤 `python3 -m sandbox S1`으로 다시 열어 보세요. 메모는 로컬 `.sandbox/review.db`에 저장됩니다. [재조회 시연](evidence/retry.txt)에서는 입고가 95개로 확정된 뒤에도 80개와 90개를 관측한 당시의 메모를 확인할 수 있습니다.

[실험 계획](PLAN.md) · [파일럿 제안](PILOT.md) · [추가 실습](EXPERIMENTS.md#한국어-추가-실습) · [검증 기록](PROGRESS.md)
