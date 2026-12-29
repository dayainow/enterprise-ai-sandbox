# Enterprise AI Sandbox · Three-way matching

**An invoice says 100. The receiving log shows 80. Should the buyer call the warehouse or retry the query?**

Run four independent snapshots of the same purchase with Python 3.9+ and the standard library. No keys, network access or installation required.

```sh
python3 -m sandbox demo
```

The [recorded run](evidence/demo.txt) includes these lines in order.

```text
G1 | 입고 80 · 20개 부족 | HOLD → 추가 입고 전표 확인
G1 | 관측 80 · 확정 입고 및 차이 미정 | NEEDS_DATA → 입고 내역 재조회
G1, G2 | 입고 100 · 차이 0 | MATCHED → 대조 완료
원문 | 80개 검수 완료
```

A complete query establishes the 20-unit shortfall in S1. A timeout leaves the confirmed quantity and gap unknown. Only a complete three-way match enters the matched bucket. All data is synthetic. This offline experiment covers one item, uses narrow Korean patterns and never initiates payment. No generative model has been evaluated.

## Reproduce the decision

| Command | What to inspect |
| --- | --- |
| `python3 -m sandbox S1` | Read three documents and open one local review. |
| `python3 -m sandbox S1 --note "창고에 전표 요청"` | Accept the suggested follow-up and record a note. Re-run S1 to check persistence. |
| `python3 examples/retry.py` | Replay one invoice through a timeout and a successful retry in a temporary copy. [Recorded CLI and database results](evidence/retry.txt) |
| `python3 -m sandbox S4 --json` | Compare observed 80 with null received and gap after a timeout. |
| `python3 -m sandbox S5 --json` | Inspect a timeout despite a completion flag and an exact visible total. |
| `python3 -m sandbox S6 --json` | Inspect the same conflict with 80 visible units. |
| `python3 -m sandbox T1 --json` | Check the original Korean note, extracted quote and normalized quantity. |
| `python3 -m sandbox.evaluate --baseline` | Reproduce the [original pattern](evidence/baseline.txt). |
| `python3 -m sandbox.evaluate` | Inspect the [confusion matrix and reasons](evidence/results.txt). A false match exits with status 1. |
| `python3 -m sandbox.evaluate --korean` | Reproduce the [separate 12-note evaluation](evidence/korean.txt) with the same rules. |
| `python3 -m sandbox K05 --json` | See how the system handles a correction from 24 to 21 units. |
| `python3 -m sandbox.evaluate --trace` | Rebuild the [per-case evidence](evidence/trace.jsonl) as JSON Lines. |
| `python3 -m unittest discover -v` | Run the regression suite, including conflicting IDs and replay. |

The demo, JSON output and evaluation are read-only. Individual exceptions persist in `.sandbox/review.db` under the current directory. Use `--db PATH` to keep drills separate. Each scenario and invoice pair has at most one review record. A successful retry refreshes its latest evidence and preserves the original timeout and buyer notes. A first-time match creates no review. A match does not sign off the buyer’s review. Only the original and most recently processed snapshots are retained, so replay order matters.

## Where would AI help?

The [extractor](sandbox/extraction.py) receives only a receipt ID and text. It proposes an ID, quantity, exact quote and review flag. The current validator requires a full supported sentence, so even a plausible model response cannot expand the accepted vocabulary on its own. Fixed test responses exercise missing evidence, timeouts and misleading substrings. The [matcher](sandbox/matching.py) deduplicates IDs, checks completeness and computes the signed gap as billed minus received.

**Interview question** — Why keep two exception states? Assigning the visible subtotal to the confirmed total would send S4 to the warehouse for a presumed shortage. Retrying the data source first avoids that inference. C6 goes further. Even an apparently exact total stays unresolved when the query is incomplete.

## What changed in the experiment?

**Query reliability.** S5 and S6 carry both `complete=true` and a timeout. The [previous matcher](evidence/before-source-error.txt) incorrectly matched S5 and reported a shortage for S6. The [current matcher](evidence/results.txt) requests a retry for both. It preserves the observed quantity and leaves the confirmed total and gap null. Only an absent, null or empty-string `source_error` clears this check. A silently missing page can still go undetected.

**Korean extraction.** Both patterns below use the current query checks.

| Method | False matches / exceptions | Auto-matched / normal | Reviews / total |
| --- | ---: | ---: | ---: |
| Manual review | No automatic decisions | 0/4 | 18/18 |
| Initial pattern | 0/14 | 3/4 | 15/18 |
| Extended rules | 0/14 | 4/4 | 14/18 |

The initial pattern missed “창고에서 30개를 모두 받았습니다.” The additional rule recognizes this receipt wording and refuses appended cancellations or returns. We tuned the rule on examples included in this 18-case regression set. Performance on unseen documents, human accuracy and time savings remain unknown. See the [pilot decision](PILOT.md).

### What did the rules miss?

We labeled [12 additional synthetic notes](examples/korean) before the [first evaluation](evidence/korean-before-planned-first.txt). All orders and invoices are for 24 units. The notes include negations, corrections, future deliveries and straightforward controls. We count only unambiguous completed quantities as evidence.

Compare `python3 -m sandbox K07 --json` with `python3 -m sandbox K08 --json`. Both notes describe 18 completed units and six planned units. The original rule missed the shortage when the plan came first. The updated rule accepts an explicit plan followed by today's completed receipt. Both notes now yield the exact quote “18개 검수 완료” and a six-unit shortfall.

On the [same 12 notes after tuning](evidence/korean.txt), correctly identified shortages rose from 1/4 to 2/4 and missing required quotes fell from 5/8 to 4/8. False matches remained at 0/8 and automatic matches at 2/4 normal invoices. **Review volume stayed at 10/12** because a shortage still needs a buyer. This regression set cannot predict a customer’s workload.

Try `python3 -m sandbox K05`. The note explicitly corrects 24 units to 21. The current rules cannot parse this correction, so the buyer sees the source sentence and an unknown observation. In JSON, `observed` is null when there is no readable quantity and evidence is incomplete. A recorded zero stays zero. A readable subtotal can still be shown while `received` and `gap` remain null.

## 90-second walkthrough

| Time | Show |
| --- | --- |
| 0–15 s | Ask who should act when 80 of 100 units are visible. Open the [three source documents](examples/s1). |
| 15–60 s | Run the demo. Compare S1 shortfall, S4 timeout and S2 complete match as independent scenarios. Check T1's quote against the planned 20 units. |
| 60–80 s | Compare the two reports above. Explain the extra normal invoice recovered and why an exact quote needs context. |
| 80–90 s | State the limits. A false completion flag without an error record can defeat the rule. Keep the buyer responsible for release. |

## 한국어 빠른 시작

`python3 -m sandbox demo`로 네 사례를 봅니다. S1은 창고에 추가 전표를 요청하고 S4는 조회부터 다시 합니다. S2는 전표 두 장이 합계 100개로 일치합니다. T1은 금요일 예정분을 제외합니다.

`python3 -m sandbox S1 --note "창고에 전표 요청"`을 실행한 뒤 `python3 -m sandbox S1`으로 메모를 확인합니다. `python3 examples/retry.py`는 같은 청구를 임시 복사본에서 두 번 처리합니다. 마지막 줄에서 최초 판정, 최신 판정과 메모 수를 확인합니다. `python3 -m unittest discover -v`로 회귀 테스트를 실행합니다. [실험 계획](PLAN.md)과 [검증 기록](PROGRESS.md)에 판단 기준과 남은 과제를 정리했습니다.
