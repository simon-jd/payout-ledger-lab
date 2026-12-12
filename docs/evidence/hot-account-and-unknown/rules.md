# Hot account experiment plan

## Workload and order

One block is one guarded unit. Start a fresh PostgreSQL 16 database per arm, with default durability, 10,001 accounts funded with 1,000,000,000 minor units each, and a five-second statement timeout. In each arm run two seconds of warmup at the target rate, drain, then offer twelve seconds of traffic and drain again. Keep warmup data in the ledger. Report warmup separately. Reconcile **both** phases.

| Block | Offered/s | Seed | Execution order |
|---|---:|---:|---|
| low-1 | 4,000 | 101 | uniform, H0, H1, H2 |
| low-2 | 4,000 | 102 | H2, H1, H0, uniform |
| high-1 | 12,000 | 201 | uniform, H0, H1, H2 |
| high-2 | 12,000 | 202 | H2, H1, H0, uniform |

Generate the complete trace before dispatch. Sample a payer and a different payee uniformly from accounts 2 through 10,001. Sample amounts from 1 through 100. The three skewed arms replace exactly one random payee per five requests with account 1, preserving the rest of the paired trace. The uniform control runs H0 with no replacement. There is no external payment network.

All arms share a 32-connection writer pool and a separate observer. H0 uses 32 workers and locks both accounts in increasing order. H1 reserves one of the 32 workers for a hot FIFO, batching up to 16 requests with a two-millisecond collection timer. It locks the sorted union and commits once per batch. H2 uses 32 workers, appends hot credits and folds them every 250 ms through the same pool. Reads include pending credits. Hot debits lock, fold and check funds, but the experiment only directs credits to the hot account.

## Measurements

* The Go scheduler and service run in one process. Arrival i is due at floor(i × 1e9 / rate) ns from the phase start, independent of completions. Fully buffered queues hold the entire phase. Measure through the database response including commit, using Go monotonic elapsed time from the **scheduled** arrival. Scheduler delay, service queueing, batch formation, pool and lock waits count.
* A 250 ms budget runs from that arrival. Skip expired work at dispatch to SQL, including the end of H1 batch formation. Allow already submitted work to finish. Count elapsed times at or above budget and SQL cancellations (57014) as timeouts. Keep late commits in the ledger. Report SQL/client errors, queue expirations and timeouts with all offered requests as denominator. An SQL timeout also counts as an error. Never retry a transfer.
* Primary throughput is on-time commits per offered second for the total and the hot subset. Include counts of all commits, errors and timeouts. Ordinary p99 uses nearest rank over all non-hot offers. A late commit has its actual latency. Missing commits rank at infinity, represented by null for p99 in JSON. Do not present a finite p99 when this rank is missing.
* Every 10 ms through drain sample active client backends in this database excluding the observer. Lock fraction is samples with wait_event_type = Lock divided by active backend samples (undefined for zero active). This is a sampled share, not a duration per request.
* Reconcile each arm after export. Require the complete scheduled trace, exactly one matching transfer and outbox row per acknowledged commit, none for other outcomes, exactly two matching opposite legs, all snapshots equal to opening plus folded movements and all visible balances equal to opening plus every movement. An ambiguous commit fails the audit if it appears in the database without a receipt.

## Decision

Compare each skewed candidate with H0 within the same block. Report total and hot on-time throughput differences, ordinary p99 and timeout differences. Also show the uniform-to-H0 throughput loss. Where uniform exceeds H0, recovered share is (candidate − H0) / (uniform − H0), unclipped. Otherwise recovery is undefined. Use raw paired differences and their arithmetic mean per rate, never pool rates or compute a ratio against a zero baseline.

Claim improvement **at a given rate** only when both orders pass all of the following. Total and hot on-time throughput each increase, ordinary p99 is finite and at most 110% of H0 (a finite value beats infinity), and total timeout fraction does not rise. Require complete reconciled blocks and no SQL/client errors for a positive claim. Report mixed outcomes or a missing baseline gap as such. This is a two-repeat local comparison without a significance claim.

Keep each attempt including failures. A failed arm, missing data, audit error or incomplete block prevents a decision for that block. Discard timing from interrupted or overlapping host windows and repeat the full block under a new attempt number. Retain the interruption reason. Never select the best attempt.

## UNKNOWN lifecycle

Use a deterministic virtual clock in integer seconds. No real payment API is involved. Each of 500 distinct intents is submitted once at time zero, enters UNKNOWN after an unusable response and has its own simulated provider instance. Query by the same key after waits of 1, 2, 4, 8, 16, … seconds. If the next lookup would reach or cross the known expiry, stop at expiry and enqueue for manual review with the last status (or no lookup). Never resubmit. A definitive confirmation closes as PAID and an authoritative rejection as NOT_PAID. Pending, missing and unavailable replies are inconclusive.

| Scenario | Count | Simulated behavior (index 0–99 per scenario) |
|---|---:|---|
| lost_reply | 100 | Settled immediately, reply lost |
| not_processed | 100 | No payout. Queries see absence until the provider irrevocably closes admission at 10 s |
| late_processing | 100 | Pending until settlement at 2 + (index mod 29) seconds |
| unstable_query | 100 | Settled immediately. First 1 + (index mod 6) lookups unavailable |
| key_expiry | 100 | Settled immediately. Key expires at 1 s, before a valid lookup is possible |

The key lifetime is 60 s except in the short-key group. The provider can pay twice if re-submitted after expiry. Count its actual scheduled settlements through 60 s per intent independently from resolver state, including manual cases. A duplicate is any settlement beyond the first for that intent. Require zero duplicates, no disagreement with definitive outcomes, correct settlement presence per scenario, and one final disposition per input. Retain failed outcomes.

Report elapsed virtual seconds from UNKNOWN to a definitive outcome or manual handoff, histogram and nearest-rank p50/p95/p99, automatic fraction (PAID plus NOT_PAID over all inputs), manual count by reason, and duplicates per scenario and overall. Manual handoff does not assert whether a payout occurred. The distribution describes these scripted cases only. It excludes any subsequent human processing.
