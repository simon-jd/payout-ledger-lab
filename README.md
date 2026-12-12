# Payout ledger lab

Two local experiments examine a skewed transfer workload and ambiguous payout replies. The ledger uses Go and PostgreSQL 16. The payout provider runs entirely in memory on a virtual clock.

* [Transfer path](internal/ledger/schema.sql) — lock accounts in ID order and commit the request key, two signed entries, balances and an outbox event atomically. Compare row locks, a single hot writer and deferred credit aggregation.
* [Open-loop driver](cmd/load) — generate a fixed arrival schedule, include queueing in latency, and export every request outcome. A [separate checker](docs/evidence/hot-account-and-unknown/audit.py) reconciles each run against the database.
* [UNKNOWN resolver](internal/unknown) — query the original key with exponential backoff, stop on authoritative evidence and route unresolved cases to manual review at expiry.

See the [workloads and decision rules](docs/evidence/hot-account-and-unknown/rules.md) and [reproduction instructions](docs/evidence/hot-account-and-unknown/README.md).

## Unit tests

Use Go 1.26.10 and Python 3.10 or later. The PostgreSQL integration test skips when a disposable database is unavailable. Use the test command in the reproduction instructions to include it.

```sh
go test ./...
python3 -B -m unittest discover -s docs/evidence/hot-account-and-unknown
```
