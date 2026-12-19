# Payout ledger lab

[Durable commit comparison](PERF_REPORT.md) covers the current H1 ordinary writers. The earlier experiments below used single commits outside the hot FIFO. Their results and acceptance rules remain attached to their original implementations.

Two local experiments examine a skewed transfer workload and ambiguous payout replies. The ledger uses Go and PostgreSQL 16. The payout provider runs entirely in memory on a virtual clock.

* [Transfer path](internal/ledger/schema.sql) — lock accounts in ID order and commit the request key, two signed entries, balances and an outbox event atomically. Compare row locks, a single hot writer and deferred credit aggregation.
* [Open-loop driver](cmd/load) — generate a fixed arrival schedule, include queueing in latency, and export every request outcome. A [separate checker](docs/evidence/hot-account-and-unknown/audit.py) reconciles each run against the database.
* [UNKNOWN resolver](internal/unknown) — query the original key with exponential backoff, stop on authoritative evidence and route unresolved cases to manual review at expiry.

See the [workloads and decision rules](docs/evidence/hot-account-and-unknown/rules.md) and [reproduction instructions](docs/evidence/hot-account-and-unknown/README.md).

## Findings

With **20% of transfers going to one payee**, a single writer batching hot credits kept all 4,000 transfers/s under 250 ms in both runs. Ordinary p99 was 18.65 and 38.65 ms. Deferred credits recovered 99.43% of the throughput gap on average, but ordinary p99 reached 253.21 ms in one run. At 12,000 offers/s, even the uniform control had too many uncommitted transfers for a finite ordinary p99. Neither change passed.

Of **500 simulated UNKNOWN payouts**, 368 closed automatically. All 132 sent to review at key expiry had already settled. The resolver never resubmitted and the provider recorded zero duplicates.

See the [conclusions and limits](docs/evidence/hot-account-and-unknown/conclusions.md), [transfer results](docs/evidence/hot-account-and-unknown/README.md#recorded-transfer-runs) and [payout outcomes](docs/evidence/hot-account-and-unknown/README.md#recorded-unknown-run). The transfer results cover two orders on one host with an inbound-only hot account. The payout scenarios have equal weight.

## Unit tests

Use Go 1.26.10 and Python 3.10 or later. The PostgreSQL integration test skips when a disposable database is unavailable. Use the test command in the reproduction instructions to include it.

```sh
go test ./...
python3 -B -m unittest discover -s docs/evidence/hot-account-and-unknown
```
