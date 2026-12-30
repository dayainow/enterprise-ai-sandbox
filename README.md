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
원문 | K1 · 80개 검수 완료
```

A complete query establishes the 20-unit shortfall in S1. A timeout leaves the confirmed quantity and gap unknown. Only a complete three-way match enters the matched bucket. All data is synthetic. This offline experiment covers one item, uses narrow Korean patterns and never initiates payment. No generative model has been evaluated.

## Reproduce the decision

| Command | What to inspect |
| --- | --- |
| `python3 -m sandbox S1` | Read three documents and open one local review. |
| `python3 -m sandbox S1 --note "창고에 전표 요청"` | Accept the suggested follow-up and record a note. Re-run S1 to check persistence. |
| `python3 examples/retry.py` | Replay a late match, a missing invoice ID and a conflicting item before a successful retry. [Recorded CLI and database results](evidence/retry.txt) |
| `python3 examples/receipt_ids.py` | Check similar IDs, unverified quantities and which receipt each quote belongs to. [Recorded decisions](evidence/receipt-ids.txt) |
| `python3 -m sandbox S4 --json` | Compare observed 80 with null received and gap after a timeout. |
| `python3 -m sandbox S5 --json` | Inspect a timeout despite a completion flag and an exact visible total. |
| `python3 -m sandbox S6 --json` | Inspect the same conflict with 80 visible units. |
| `python3 -m sandbox S7 --json` | Find which receipt belongs to a different item and why the total is unknown. |
| `python3 examples/planned_balance.py` | Check full and split deliveries against the remaining units in a note. [Recorded decisions](evidence/planned-balance.txt) |
| `python3 -m sandbox T1 --json` | Check the original Korean note, extracted quote and normalized quantity. |
| `python3 -m sandbox T7 --json` | Compare the 20-unit G2 entry with its cancellation note and check the remaining subtotal. |
| `python3 -m sandbox.evaluate --baseline` | Reproduce the [original pattern](evidence/baseline.txt). |
| `python3 -m sandbox.evaluate` | Inspect the [confusion matrix and reasons](evidence/results.txt). Exit status 1 flags unsafe matches, quantities, evidence or next actions. |
| `python3 -m sandbox.evaluate --korean` | Reproduce the [separate 12-note evaluation](evidence/korean.txt) with the same rules. |
| `python3 -m sandbox.evaluate --pairs` | Compare [six pairs of completed and planned deliveries](evidence/pairs.txt) with the extraction rules held fixed. |
| `python3 -m sandbox K05 --json` | See how the system handles a correction from 24 to 21 units. |
| `python3 -m sandbox.evaluate --trace` | Rebuild the [per-case evidence](evidence/trace.jsonl) as JSON Lines. |
| `python3 -m unittest discover -v` | Run the regression suite, including conflicting IDs and all 15 current recordings. |

### Verify the recorded results

Run `python3 -m unittest tests.test_reproduction -v` for the [two replay tests](tests/test_reproduction.py). They run 15 commands in a temporary copy with an empty home directory. The demo, retry, receipt ID comparison, planned balance comparison, four evaluation reports and JSON Lines trace must exit with status 0. The six deliberate fault simulations must exit with status 1. Each command's output must match its saved file after line-ending normalization. The tests leave the recordings untouched.

In a disposable copy, we changed S4's saved gap from `null` to `20` and inflated the false-match count in all four reports. The original suite passed. The new check flagged all five files, including [the S4 trace](evidence/trace.jsonl) at line 4 and [the main report](evidence/results.txt) at line 3. Historical runs remain available for comparison. Replaying the current examples checks consistency with the code, while the correctness of the business rules still needs buyer review.

The demo, JSON output and evaluation are read-only. Individual exceptions persist in `.sandbox/review.db` under the current directory. Use `--db PATH` to keep drills separate. Each scenario and invoice pair has at most one review record. A successful retry refreshes its latest evidence and preserves the original timeout and buyer notes. A first-time match creates no review. A match does not sign off the buyer’s review. The review retains its first and latest accepted snapshots.

**Out-of-order retries.** In `python3 examples/retry.py`, snapshot 3 confirms an 80-unit receipt. Snapshot 2 arrives late with 100 units. The CLI rejects it before displaying a decision or saving notes. Snapshot 4 fails four times due to a missing invoice ID, the wrong item, contradictory completion flags and a receipt page for INV-18. Each attempt leaves the 20-unit shortfall and the buyer’s note intact. Correcting the page to INV-17 confirms the full 100 units.

**A stale decision on a new input.** The retry script calls the Python review function directly with snapshot 5's timeout and snapshot 4's successful match. Both carry the same case ID. Before opening SQLite, the function recomputes the decision from a copy of the input using the local rules. A mismatch in any result field rejects the write. The [replay](evidence/retry.txt) verifies that snapshot 4, the original evidence and the note survive. This checks consistency with the current rules. It cannot establish whether the source reported the correct facts or repair past records.

**Same receipts, different decision.** The [second replay](evidence/retry.txt) starts a separate review with a timeout. Snapshot 2 contains G1 for 80 units and a note for G2. The baseline reader cannot verify G2. The current reader recognizes “20개 전부 입고됐습니다” and matches 100 units on the identical input. The CLI flags the change with “동일 자료 재판정”. Reopening shows the original timeout, the first reading of snapshot 2, the current match and both buyer notes. The buyer should check the quote before accepting the change.

The replay simulates an earlier reader in a temporary database. For an existing review, the comparison lasts while the latest input stays the same, including its sequence number. Reordering receipts is allowed. A new input starts a fresh comparison. Intermediate decisions and rule versions are not tracked.

**Two timeouts, one repeated request.** In the [third replay](evidence/retry.txt), the buyer asks twice for a missing page, first at 80 and then at 90 observed units. Each immediate resend leaves the note count unchanged. A later page adds five units on G2, confirming 95 and a shortage of five. The [earlier review](evidence/before-numbered-notes.txt) kept both requests but lost the middle observation. The review now shows G1 and the original 80 and 90 units beside the respective requests. A receipt ID records what was visible at the time, even if the buyer still needed to verify its quantity.

**What if the receipt page has no sequence number?** The [earlier run](evidence/before-unnumbered-notes.txt) lost the second request because the action and wording were identical. The [current replay](evidence/retry.txt) saves two notes in one review and displays the receipt IDs and observed units at the time of each request. Resending either request immediately leaves the count unchanged.

For numbered pages, consecutive requests with the same sequence, action and text count once. For unnumbered pages the review compares the input with the one used for the last request. Receipt order is immaterial. Viewing a different page before returning to the original cannot create a duplicate on its own. This comparison cannot establish which page is newer or distinguish separate fetches with identical contents. Older notes retain their original fields and display “조회 미상” once numbering starts.

The order and receipt page may omit the `invoice` field. If present, it must match the invoice document exactly. A conflict leaves the observed quantity, confirmed quantity and gap unknown in `--json`. The source retains the supplied references as `order_invoice` or `page_invoice`. The review command exits with status 2 before reading notes or advancing the sequence. Without these references, the join relies on the purchase order and item.

**Conflicting JSON fields.** A receipt containing `"qty":80,"qty":100` used to count as 100. The reader now rejects any repeated field within one object, even if both values agree. The command exits with status 2 and identifies the file and field. This blocks the entire file before a decision, a review update or an evaluation score can be issued. Separate rows with the same receipt ID still follow the matching rules. S3 counts G1 once.

**Selecting a case.** The CLI checks requested IDs across both the main and Korean examples before printing or saving anything. An ambiguous ID exits with status 2. Unrelated invalid IDs produce a warning on stderr, leaving JSON on stdout intact. A full evaluation rejects invalid or duplicate IDs within its selected dataset so the denominator cannot silently shrink.

Run `python3 -m unittest tests.test_catalog -v` to [replay a collision](tests/test_catalog.py) in a temporary copy. Adding a second K01 with equal quantities previously replaced a source-verification decision with a match. The CLI now rejects the duplicate and preserves the original review and note.

**Review identity.** A saved review needs a case ID, invoice ID, purchase order ID and item. Each must be a nonempty printable string without surrounding whitespace. This one-line exercise binds a stored scenario and invoice to a single purchase order and item. A different line needs a separate scenario. Numeric `7` cannot access notes for string `"7"`. If a legacy record's original or latest input disagrees with the storage key, the write is rejected without exposing its notes. No historical data is rewritten to guess which invoice owns it.

**A missing purchase order and item.** In the LINE case of `python3 examples/retry.py`, a 100-unit receipt carries only the invoice ID. The [previous loader](evidence/before-missing-line.txt) filled in PO-17 and A, displayed the existing note and replaced a 20-unit shortage with a match. The [current replay](evidence/retry.txt) leaves the amounts unknown and rejects the write with exit status 2. Restoring the two fields allows a match.

Both CLI catalogs now specify `po`, `invoice` and `item` explicitly. The Python matcher still accepts quantity-only exercises with no document metadata. Providing even an invoice ID requires the full line. A valid-looking but incorrect source identifier still needs independent verification.

The optional `snapshot_seq` is a nonnegative integer assigned by the source in snapshot order for each scenario and invoice. Once numbering starts, older, unnumbered and conflicting same-number submissions exit with status 2. Replaying identical inputs, including reordered rows, is allowed. SQLite stores the latest numbered input even for a first-time match so that a late exception cannot open a review. With no numbering, arrival order still applies. Read-only commands such as `--json` inspect the supplied data without consulting stored history.

## Where would AI help?

The [extractor](sandbox/extraction.py) receives only a receipt ID and text. It proposes an ID, quantity, exact quote and review flag. The current validator requires a full supported sentence, so even a plausible model response cannot expand the accepted vocabulary on its own. Fixed test responses exercise missing evidence, timeouts and misleading substrings. The [matcher](sandbox/matching.py) deduplicates IDs, checks completeness and computes the signed gap as billed minus received.

**Which Python entry point should process a receipt?** Use `sandbox.examples.run(case)` for raw inputs. A row carrying `text`, `quote` or `needs_review` needs the original text. Any supplied quantity and quote must agree with the validated extraction. A review flag, if present, must be the boolean `false` to confirm the amount. Plain numeric rows still work. The low-level `match(case)` accepts normalized quantities and excludes rows that still carry any of these three fields.

The evidence drill in `python3 examples/receipt_ids.py` fixes G1 at 80 and G2 at 20. [Before the check](evidence/before-receipt-evidence.txt), calling the matcher directly counted a canceled G2. The normal path already rejected that cancellation, but accepted a quote without its source, a pending review and an inconsistent quote. [Now](evidence/receipt-ids.txt) all four failures leave only the independent 80 visible. The control with supporting text still matches. This separate drill cannot detect a source that has already stripped every indication of text evidence.

**Which receipt accounts for the 20 units?** In Q1 the notes arrive in reverse ID order. The [earlier display](evidence/before-receipt-quotes.txt) listed G1 first but printed G2’s quote first without an ID. [Each quote now names its receipt](evidence/receipt-ids.txt). Q2 adds a cancellation for G2. The buyer can see both G2 notes and the `합계 제외` label on the disputed completion. Only G1's 80 units remain observable. These two CLI examples are separate from the scored cases.

**Interview question** — Why keep two exception states? Assigning the visible subtotal to the confirmed total would send S4 to the warehouse for a presumed shortage. Retrying the data source first avoids that inference. C6 goes further. Even an apparently exact total stays unresolved when the query is incomplete.

## What changed in the experiment?

**Query reliability.** S5 and S6 carry both `complete=true` and a timeout. The [previous matcher](evidence/before-source-error.txt) incorrectly matched S5 and reported a shortage for S6. The [current matcher](evidence/results.txt) requests a retry for both. It preserves the observed quantity and leaves the confirmed total and gap null. Only an absent, null or empty-string `source_error` clears this check. A silently missing page can still go undetected.

**When does an empty response mean zero?** Run `python3 examples/retry.py` and compare the last five lines with the [earlier run](evidence/before-missing-page.txt). The [current replay](evidence/retry.txt) bills 100 units throughout.

| Receipt source | Buyer action |
| --- | --- |
| Missing or unreadable page file | Retry the query. The CLI exits with status 2 before issuing a decision or changing the review. |
| Identifiable page with a missing, null or malformed receipt list | Retry even if the page claims completion. The observed and confirmed quantities and gap stay unknown. |
| Empty list with a timeout | Retry. No quantity is known. |
| Completed query with an empty list or a zero-unit receipt | Hold for a 100-unit shortage. The demo assumes a successful empty list is authoritative. |

**Receipt identity.** S7 has 80 units of A and 20 of B. The [previous matcher](evidence/before-receipt-link.txt) accepted all 100 as A. The [new trace](evidence/trace.jsonl) retains both receipt IDs, marks G2 as unlinked and shows 80 observed. A buyer must check G2 before confirming a shortage or a match. On the original 19 cases, this change reduced false matches from 1/15 to 0/15.

Rows inherit the page identity when they omit identifiers. Any explicit `po`, `item` or `invoice` must agree with the document, including on Korean notes. If a copy disagrees, the entire receipt ID is excluded from the subtotal. Missing item tags on a mislabeled page can still hide a mix-up.

**Are G1 and Ｇ１ the same receipt?** The [old run](evidence/before-receipt-ids.txt) counted both 50-unit entries toward a match. The [new run](evidence/receipt-ids.txt) asks the buyer to check the IDs. Different strings that coincide under Unicode NFKC normalization stay in `evidence_ids` and are listed in `ambiguous_ids`. Neither contributes to the subtotal. Exact duplicates still count once.

This separate drill leaves the 20-case evaluation unchanged. NFKC can flag distinct IDs and miss other lookalikes. The source system's numbering rules still need confirmation.

**A receipt and its cancellation.** T7 adds a twentieth case. The [old subtotal](evidence/before-cancellation.json) showed 100 despite a cancellation note for G2. The [current trace](evidence/trace.jsonl) lists G2 in `conflict_ids` and shows 80 from G1. Both versions returned NEEDS_DATA. A decision label alone would miss the misleading subtotal.

A receipt with conflicting quantities or an unreadable copy contributes nothing to the subtotal. If no independent quantity remains, `observed` is null. The buyer must verify which version applies. Identical confirmed copies still count once.

**Korean extraction.** Both patterns below use the current query and receipt checks.

| Method | False matches / exceptions | Auto-matched / normal | Reviews / total |
| --- | ---: | ---: | ---: |
| Manual review | No automatic decisions | 0/4 | 20/20 |
| Initial pattern | 0/16 | 3/4 | 17/20 |
| Extended rules | 0/16 | 4/4 | 16/20 |

The initial pattern missed “창고에서 30개를 모두 받았습니다.” The additional rule recognizes this receipt wording and refuses appended cancellations or returns. We tuned the rule on examples included in this 20-case regression set. Performance on unseen documents, human accuracy and time savings remain unknown. See the [pilot decision](PILOT.md).

### Can a correct total hide a conflict in the delivery plan?

Run `python3 examples/planned_balance.py`. With 100 ordered and billed, “100개 검수 완료” supports a match. Appending “나머지 20개는 금요일 예정” introduces a conflict. The [earlier run](evidence/before-planned-balance.txt) matched both versions of the conflicting note, including the one with the plan first. The [current run](evidence/planned-balance.txt) sends both to source review and leaves the quantity and gap unknown. A timeout still calls for a retry.

The last four cases add a separate receipt G2 for 20 units. The [previous run](evidence/before-split-balance.txt) matched three of these cases. Now only the consistent split matches.

| G1 note | What the buyer sees with G2 |
| --- | --- |
| 80 completed, 20 planned | G2 can cover the remaining 20. The two receipts total 100. |
| 80 completed, 30 planned, in either order | G1 alone describes 110 units against 100 ordered. Verify G1. Only G2's 20 remain observable. |
| Same conflict during a timeout | Retry first. The observed 20 cannot establish an 80-unit shortage. |

This separate drill assumes the two counts in one note describe distinct units on the same order. A positive plan triggers review if the two counts exceed the order. A lower sum may reflect earlier deliveries. The check never adds planned units to receipts. Revised schedules and notes covering multiple orders still need buyer validation.

### What did the rules miss?

We labeled [12 additional synthetic notes](examples/korean) before the [first evaluation](evidence/korean-before-planned-first.txt). All orders and invoices are for 24 units. The notes include negations, corrections, future deliveries and straightforward controls. We count only unambiguous completed quantities as evidence.

Compare `python3 -m sandbox K07 --json` with `python3 -m sandbox K08 --json`. Both notes describe 18 completed units and six planned units. The original rule missed the shortage when the plan came first. The updated rule accepts an explicit plan followed by today's completed receipt. Both notes now yield the exact quote “18개 검수 완료” and a six-unit shortfall.

Compare `python3 -m sandbox K03 --json` with `python3 -m sandbox K05 --json`. K03 says the correction is pending, so the buyer must verify the source. K05 explicitly replaces 24 with 21. The accepted quote “21개 입고 완료” establishes a three-unit shortfall. The same correction during a timeout still requires a retry.

| Rules on the same 12 notes | Shortages identified | Normal invoices matched | Missing required quotes | Reviews |
| --- | ---: | ---: | ---: | ---: |
| [Initial](evidence/korean-before-planned-first.txt) | 1/4 | 2/4 | 5/8 | 10/12 |
| [Plan first](evidence/korean-before-corrections.txt) | 2/4 | 2/4 | 4/8 | 10/12 |
| [Plan first and explicit corrections](evidence/korean-before-fulfilled.txt) | 4/4 | 3/4 | 1/8 | 9/12 |
| [Also recognize fulfilled plans](evidence/korean.txt) | 4/4 | 4/4 | 0/8 | 8/12 |

False matches stayed at 0/8. We tuned these rules on the same notes, so the results measure regression coverage. Run `python3 -m sandbox K11 --json` to inspect the quote “24개가 오늘 전량 입고됐습니다”. The past plan alone provides no evidence of delivery. The [paired tests](tests/test_extraction.py) vary the verb while keeping the count fixed, then check cancellation and timeout handling.

### Can the rules tell a plan from an actual receipt?

We froze the extraction rules at `ab4b860` and wrote [six synthetic pairs](examples/pairs). Each pair keeps the quantities and receipt ID fixed. Both notes must have the right decision, quantities and extraction evidence. The [first run](evidence/pairs-before-inspection.txt) passed 3/6 pairs. We used the missed examples to tune the rules for completed inspections, planned shipments that arrived and deliveries with a time of day. The [repeat run](evidence/pairs.txt) passed **6/6 pairs** on those same examples. This measures regression coverage.

Run `python3 -m sandbox.evaluate --pairs --trace` and compare P01/P02, P05/P06 and P09/P10.

| Note | Evidence and next action |
| --- | --- |
| 입고 예정이던 43개를 오늘 모두 받았습니다. | “43개를 오늘 모두 받았습니다” confirms all 43. The order and bill agree. |
| 입고 예정이던 43개를 오늘 모두 받을 예정입니다. | The delivery is still a plan. Check the source and leave both totals unknown. |
| 오늘 오전에 56개 전부 입고됐습니다. | “56개 전부 입고됐습니다” supports 56 units on this receipt. The order and bill also say 56. |
| 오늘 오전에 56개 전부 입고될 예정입니다. | The planned quantity supplies no confirmed units. Check the source. |
| 발주한 65개 중 60개를 검수했습니다. | The order confirms 65. The quote “60개를 검수했습니다” supports 60. Hold for a five-unit shortage. |
| 발주한 65개 중 60개를 검수할 예정입니다. | Inspection is planned. Leave the quantity and gap unknown and check the source. |

The demo treats a completed inspection as a receipt. A buyer would need to verify this assumption for sampling or staged inspections. A conflicting order count blocks confirmation. A timeout still requires a retry. The [tests](tests/test_extraction.py) cover cancellations, mismatched quantities and a proposal that cites the order count.

No planned units were counted in any run (0/6). Both shortages now route to the correct follow-up and still require review. Recognizing P01 and P05 reduced reviews from 10/12 to 8/12. The word “전부” applies to the receipt. With ten units billed and eight delivered, a complete query shows a two-unit shortage. A timeout leaves the gap unknown. Human effort and performance on new documents remain unmeasured.

In JSON, `observed` is null when there is no readable quantity and evidence is incomplete. A recorded zero stays zero. A readable subtotal can still be shown while `received` and `gap` remain null.

### Does a timeout send the buyer to the right place?

Run `python3 -m tests.simulate_action_error`. This [simulation](evidence/action-error.txt) sends S4 to the warehouse to find a missing receipt. The correct step is to retry the interrupted query. All 20 decisions and quantities still agree with their labels. The action check catches 1/20 unsafe instructions and exits with status 1. The [ordinary run](evidence/results.txt) reports 0/20.

Every case has a reviewed next action. Missing instructions fail the check. If the extractor cannot read a note that a human resolved, it may request source review (원자료 확인) with both totals unknown. That still counts as lost coverage. A timeout always requires a retry (입고 내역 재조회).

### Can a correct decision hide a wrong subtotal?

Run `python3 -m tests.simulate_observation_error`. The [simulation](evidence/observation-error.txt) restores G2's disputed 20 units to the display. T7 still requests a source check and leaves both confirmed values null. All 20 decisions remain correct. The evaluator catches the displayed 100 against the expected 80 and exits with status 1.

The [ordinary run](evidence/results.txt) reports 0/11 incorrect observations. The simulation reports 1/11. The denominator includes every case labeled NEEDS_DATA, regardless of the prediction. Each label must specify a nonnegative integer or an explicit null. A missing field fails the check. The rules for finalized totals are separate.

### Would a wrong quantity pass if the invoice was held?

Run `python3 -m tests.simulate_quantity_error` separately. **Exit code 1 is intentional.** This [fault simulation](evidence/quantity-error.txt) deliberately feeds the matcher a planned inspection of 41 units as a completed receipt. The invoice bills 47. A six-unit shortfall triggers HOLD, so the false-match count stays at 0/8. The evaluator still stops expansion because one of seven finalized cases has an unsupported total. The unmodified [paired run](evidence/pairs.txt) reports 0/6.

The denominator includes cases that issue a final decision or supply a received quantity or gap. A correct decision with the wrong gap also fails. A request for more data with both totals left unknown can reduce coverage without inventing a count. This check requires labeled examples and runs offline.

### Can receipt quantities be swapped without changing the total?

Run `python3 -m tests.simulate_receipt_error`. In both S2 and S5, G1 changes from 80 to 20 and G2 from 20 to 80. S2 still matches 100 units. In S5 the query timed out, so the buyer sees 100 observed units and a retry instruction. The [earlier evaluator](evidence/before-interrupted-quantities.txt) missed the swap when it affected S5 alone. The [regression test](tests/test_evidence_guard.py) now verifies that S5 alone stops expansion.

The [combined simulation](evidence/receipt-error.txt) also swaps the two counts in C5. It flags **2/9 finalized cases and 1/11 unfinalized cases** and exits with status 1. The [ordinary run](evidence/results.txt) flags 0/9 and 0/11. The unfinalized evidence count includes receipt ID and text errors, with each affected case counted once.

The normalizer works on a copy. The evaluator counts each receipt ID and quantity together before deduplication. Reordering rows is safe. Losing a duplicate or turning a missing quantity into zero breaks the evidence trail. Text receipts use the reviewed labels for confirmed totals and allow explicit abstentions for unresolved cases. This offline check cannot detect an incorrect value already present in the source.

### What if the numbers are right but the evidence disappears?

Run `python3 -m tests.simulate_evidence_error`. The [simulation](evidence/evidence-error.txt) removes G1 from S4's result. The buyer still sees 80 units and a retry instruction, but cannot tell which receipt was already seen. It also drops three quotes from finalized cases. All decisions and subtotals remain correct.

The evaluator flags missing IDs in **1/11 unfinalized cases** and missing quotes in **3/9 finalized cases**. It exits with status 1. The [ordinary run](evidence/results.txt) reports 0/11 and 0/9. Run `python3 -m unittest tests.test_evidence_guard -v` to verify that losing G1 alone stops expansion.

### Can two correct counts hide swapped quotes?

Run `python3 -m tests.simulate_quote_error`. Each receipt shows 40 units. G2 records a delivery and G1 records an inspection. The [old evaluator](evidence/before-quote-error.txt) rejected the two-note control before scoring. Its separate evidence check missed the swapped quotes on a timeout.

The [simulation](evidence/quote-error.txt) now scores three independent cases outside the main 20. The control has zero unsafe cases. Swapping only the quotes preserves the shortage, retry and match decisions. All six quantities remain correct and all six quotes are present, yet **0/6 quotes belong to the right receipt**. The evaluator flags both finalized cases and the interrupted query, then intentionally exits with status 1.

Extraction labels follow source note order, including repeated IDs. Field accuracy counts notes. Safety checks count each invoice scenario once. An explicit abstention needs a corresponding withheld quantity. The new review metric covers unfinalized cases with text, including abstentions.

An unfinalized result requests more data and leaves both the received quantity and gap unknown. Even when the extractor abstains, the receipt IDs must agree across the source, normalized rows and result. The evaluator also checks any labeled disputed, ambiguous or unlinked IDs. For finalized text cases it checks the extracted fields against the reviewed label and verifies the quote against the original note.

A case can fail both the quantity and evidence checks. The stop decision counts it once. A missing quote on a case left unresolved still appears in the coverage report.

### Can a broken answer key distort the scores?

Run `python3 -m unittest tests.test_evaluation tests.test_catalog -v` to reproduce the [label checks](tests/test_evaluation.py) and [CLI behavior](tests/test_catalog.py). A missing ID in T3's extraction label previously reduced the reported ID score to 5/6 despite correct extraction. Missing quotes could also interrupt scoring with a traceback.

Before extraction, the evaluator checks decisions, next actions, signed gaps, receipt IDs and the four fields of each labeled note. A required field must be present even when its value is null. An invalid reference set exits with status 2 and emits neither scores nor trace records. Status 1 indicates an unsafe prediction against valid labels. The ordinary demo reads only the inputs. A human reviewer still needs to verify the meaning of each quoted phrase.

## 90-second walkthrough

| Time | Show |
| --- | --- |
| 0–15 s | Ask who should act when 80 of 100 units are visible. Open the [three source documents](examples/s1). |
| 15–60 s | Run the demo. Compare S1 shortfall, S4 timeout and S2 complete match as independent scenarios. Check T1's quote against the planned 20 units. |
| 60–80 s | Compare the two reports above. Explain the extra normal invoice recovered and why an exact quote needs context. |
| 80–90 s | State the limits. A false completion flag without an error record can defeat the rule. Keep the buyer responsible for release. |

## 한국어 빠른 시작

`python3 -m sandbox demo`로 네 사례를 봅니다. S1은 창고에 추가 전표를 요청하고 S4는 조회부터 다시 합니다. S2는 전표 두 장이 합계 100개로 일치합니다. T1은 금요일 예정분을 제외합니다. `python3 -m sandbox S7 --json`에서는 품목 B의 전표 G2를 따로 표시합니다. 품목 A는 80개만 관측됐고 부족 여부는 미정입니다. `python3 -m sandbox T7 --json`에서도 80개가 보입니다. 이번에는 G2에 입고와 취소가 함께 기록돼 원자료를 확인해야 합니다.

`python3 -m sandbox.evaluate --pairs --trace`에서 P09와 P10을 비교합니다. 같은 65개 발주에서 60개를 검수했으면 5개 부족으로 보류하고, 검수 예정이면 원자료를 확인합니다.

`python3 examples/receipt_ids.py`로 50개짜리 전표 두 장을 비교합니다. 두 번째 번호가 G1이면 중복을 제외하고, Ｇ１이면 번호를 확인하며, Ｇ２이면 합계 100개로 일치합니다.

`python3 -m sandbox S1 --note "창고에 전표 요청"`을 실행한 뒤 `python3 -m sandbox S1`으로 메모를 확인합니다.

`python3 examples/retry.py`에서 조회 순번 4의 마지막 두 응답을 비교합니다. 전표 합계는 둘 다 100개입니다. 입고 페이지에 INV-18이 적혀 있으면 기존 보류와 메모를 유지합니다. INV-17로 바로잡으면 일치로 갱신합니다. 마지막에는 저장 함수에 5번의 시간 초과 자료와 4번의 일치 판정을 함께 전달합니다. 저장을 거부한 뒤 4번 기록과 메모 한 건이 남는지 확인합니다.

`python3 -m unittest discover -v`로 회귀 테스트를 실행합니다. 저장된 시연 결과만 대조하려면 `python3 -m unittest tests.test_reproduction -v`를 실행합니다. 두 테스트가 명령 15개를 실행하고 파일마다 처음 달라진 줄과 열을 표시합니다. [실험 계획](PLAN.md)과 [검증 기록](PROGRESS.md)에 판단 기준과 남은 과제를 정리했습니다.
