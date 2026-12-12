# Can a hot payee be isolated, and when should a payout go to review?

## One payee receives 20% of transfers

Results pending measurement. Compare a uniform control and three skewed arms at 4,000 and 12,000 offers/s. H0 locks both rows. H1 collects hot credits into batches on one writer. H2 appends credits, reads the snapshot plus pending entries and folds them periodically.

Timing starts at scheduled arrival and includes all queues through the commit response. A commit must arrive in under 250 ms to count toward throughput. Missing commits rank at infinity for ordinary p99. A candidate must raise both total and hot throughput in both orders, keep ordinary p99 finite and within 110% of H0, and avoid increasing timeouts. A positive finding requires reconciled runs without errors. Recovery is defined only where the uniform control beats H0. See the [decision rules](rules.md) and [host layout](README.md#host-and-isolation).

## 500 payouts with ambiguous replies

The resolver closed **368 cases automatically (73.6%)**. It confirmed 268 payments and 100 definitive rejections. It handed off 132 cases at key expiry, 100 before the first valid lookup and 32 after five unavailable replies. **All 132 had already settled** in the simulator. Expiry alone would have been a poor reason to send another payout.

The resolver queried the original key with exponential backoff and never resubmitted. The provider recorded zero duplicate settlements and agreed with every automatic disposition. Time to a decision or handoff was 7 virtual seconds at p50 and 60 at p95 and p99. The [scenario table and individual outcomes](README.md#recorded-unknown-run) exclude subsequent human work.

## Limits and remaining risks

The comparison uses a single host, two orders per rate and an inbound-only hot account. It cannot establish significance or predict performance for hot debits or a distributed deployment. The optional subaccount split was outside the three planned arms. No thresholds were relaxed. Lock samples give the share of active backends waiting. They cannot measure elapsed lock time. Reconciliation checks each export against its receipts. Manually mixing entire matching trace and database pairs between blocks could evade that check. The simulator gives each scripted behavior equal weight, so its handoff rate depends on this mix.
