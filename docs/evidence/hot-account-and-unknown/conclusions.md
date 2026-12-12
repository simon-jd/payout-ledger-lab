# Can a hot payee be isolated, and when should a payout go to review?

## One payee receives 20% of transfers

**At 4,000 offers/s, the single batch writer (H1) kept every transfer under 250 ms in both orders.** It matched the uniform control at 4,000 on-time commits/s, including 800 hot credits/s. Ordinary p99 was 18.65 and 38.65 ms, below the corresponding uniform values of 28.06 and 42.61 ms. With row locks alone (H0), only 56.92 and 32.58 transfers/s finished on time. Over 83% of active backend samples showed lock waits under H0, compared with less than 0.5% under H1.

**Deferred credits (H2) also passed, with a weaker tail in reverse order.** Appending credits and folding them into the balance periodically recovered 99.43% of the uniform-to-H0 gap on average. Ordinary p99 went from 13.25 ms in the first run to 253.21 ms in the second. Of 547 timeouts in that run, 290 expired in the queue and 257 committed late. The [decision rule](rules.md#decision) compares ordinary p99 with H0, whose p99 was infinite. A finite p99 passed that comparison even when it exceeded the per-transfer budget. H1 was the more consistent choice in these runs.

**At 12,000 offers/s, neither change passed.** All four configurations left more than 1% of ordinary offers uncommitted in both orders, so the 99th percentile fell among missing commits. H1 served all 2,400 hot credits/s on time in reverse order, yet only 12,295 of 115,200 ordinary offers met the deadline. Even the uniform control timed out on over 95% of offers. H1's 438.64% mean recovery reflects the small control gaps under overload. It cannot establish sustainable capacity.

The [transfer table and paired differences](README.md#recorded-transfer-runs) include queueing from scheduled arrival to commit response. All 16 runs reconciled, including late commits. There were no SQL or client errors.

## 500 payouts with ambiguous replies

**The resolver closed 368 cases automatically (73.6%)** by querying the original key with exponential backoff. It confirmed 268 payments and 100 definitive rejections. All 368 agreed with the independent settlement records. Time to a decision or handoff was 7 virtual seconds at p50 and 60 at p95 and p99.

**All 132 cases sent to review had already settled.** In 100 cases the key expired before the first lookup. In 32 it expired after five unavailable replies. Expiry alone gave no safe reason to pay again. The resolver never resubmitted and the provider recorded zero duplicates. The [scenario table and individual outcomes](README.md#recorded-unknown-run) exclude subsequent human work.

## Limits and remaining risks

The comparison covers one [host](README.md#host-and-isolation), two orders with different seeds per rate and an inbound-only hot account. It cannot isolate an order effect or establish significance, hot-debit behavior or distributed capacity. We retained all thresholds and omitted the optional subaccount split. Lock samples cannot establish how long each request waited. Manually swapping a matched pair of trace and database exports between runs could escape reconciliation. The simulator assigns equal weight to five scripted scenarios, so its handoff rate depends on that mix.
