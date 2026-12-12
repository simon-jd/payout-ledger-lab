# Reproduce the experiment

Read [rules.md](rules.md) before the first run. Use the repository root as the current directory. Keep DATA on local storage outside the checkout, in a private directory with a short path and no spaces. Use an empty output directory per attempt. The host needs Linux, Docker with postgres:16-alpine, psql, pg_isready, taskset, Git, Go 1.26.10 and Python 3.10+. No external services are needed.

## Host and isolation

The planned host is an i9-13900K running Linux 7.0.0-48-generic. The measured CPU set is 0–7 and 16–23. PostgreSQL uses 0–5 (three performance cores with both threads) and 16–21 (six efficiency cores). Go uses 6–7 (one performance core with both threads) and 22–23 (two efficiency cores). The scheduler, ledger workers and observer share the Go process. Compare only arms measured under this partition.

LITE and GUARD below denote host-provided launchers. LITE binds low-priority development work and supplies OP_DEV_CPUS_NOW. GUARD serializes measurement windows, sets OP_GUARD_UNIT and OP_MEASURE_CPUS (0-7,16-23) and records interruptions and overlaps. The runner expects this host layout. Use an equivalent exclusive measurement window for a different host and document the CPU mapping separately.

Each container has networking disabled and listens on a private bind-mounted Unix socket using port 27900. Its data directory is also a bind mount. The script stops the exact container ID and releases its temporary files after exporting the database. The host must have at least 200 GiB free for a measured arm. The configuration JSON captures the actual kernel, CPU assignments, PostgreSQL version, image ID, Go version and source revision.

## Build and verify

Set DATA, LITE and GUARD to the local data directory and launcher paths. Build from a clean revision and keep that revision through both orders.

```sh
E=docs/evidence/hot-account-and-unknown
"$LITE" go build -o "$DATA/load" ./cmd/load
"$LITE" go build -o "$DATA/resolve" ./cmd/resolve
"$LITE" python3 -B "$E/experiment.py" test "$DATA"
"$LITE" python3 -B -m unittest discover -s "$E"
"$LITE" python3 -B "$E/experiment.py" smoke "$DATA"
```

The smoke test uses 400 requests per second for two one-second phases in each arm and only prints reconciliation counts. It discards temporary observations.

## Hot account runs

Run one block at a time in the order low-1, low-2, high-1, high-2. An attempt number creates a new directory, so a completed block can be left in place across sessions.

```sh
block=low-1
attempt=1
"$GUARD" --wait 60 "ledger-$block-$attempt" python3 -B "$E/experiment.py" unit "$DATA" "$block" --attempt "$attempt"
```

Check the exit code and corresponding stop record before using results. Exit 75 means the host did not grant a window. Exit 76 or an overlap marker invalidates timing. Keep the reason and any partial data and repeat an invalidated block with a new attempt number. For other failures retain the logs and failed rows. Reconcile every exported arm outside the measurement window.

```sh
"$LITE" python3 -B "$E/experiment.py" audit "$DATA" "$block" --attempt "$attempt"
```

The block contains block.json, per-arm requests.csv, locks.json, config.json, exports of accounts, balances, entries, transfers and outbox, and summary.json after audit. Raw exports stay in DATA. Each arm's summary stores the duration in `warm.seconds` and `measure.seconds` alongside the phase statistics.

An arm with a `<mode>.failure.json` file retains its failure reason and any available statistics and reconciliation results, even when all exports are complete. A run or audit failure sets `failed` on the block. The audit writes the summary before exiting with an error, and the comparison rejects the block. Use the valid attempt paths in these comparisons.

```sh
"$LITE" python3 -B "$E/compare.py" "$DATA/low-1-1/summary.json" "$DATA/low-2-1/summary.json"
"$LITE" python3 -B "$E/compare.py" "$DATA/high-1-1/summary.json" "$DATA/high-2-1/summary.json"
```

Render the transfer table and paired differences after both comparisons pass validation. Supply the audited summary files in block order, selecting only the valid window for each block.

```sh
"$LITE" python3 -B "$E/table.py" "$DATA/low-1-1/summary.json" "$DATA/low-2-1/summary.json" \
    "$DATA/high-1-1/summary.json" "$DATA/high-2-1/summary.json"
```

## UNKNOWN simulation

Use fresh filenames. Elapsed time is simulated. Each output row includes the lookup trace and the independent provider settlement count. The manual queue omits provider ground truth.

```sh
"$LITE" "$DATA/resolve" > "$DATA/intents.csv"
"$LITE" python3 -B "$E/outcomes.py" "$DATA/intents.csv" "$DATA/manual.csv" > "$DATA/outcomes.json"
```

### Recorded UNKNOWN run

On 2026-12-12, revision `74e30b129cd1c5110e7c962a83f58807754cfe47` ran on Linux 7.0.0-48-generic (x86-64, efficiency CPUs 24–31) with Go 1.26.10 and Python 3.14.4. The [500 intent traces](unknown/intents.csv) include simulated settlements through second 60. The [manual queue](unknown/manual.csv) contains only information available at handoff, with line endings normalized to LF. The [summary](unknown/outcomes.json) includes the elapsed-time histograms and consistency checks.

The resolver closed 368 of 500 cases automatically (73.6%). Percentiles include time to manual handoff and exclude subsequent human work. All times are virtual seconds.

| Scenario | PAID | NOT_PAID | Manual | Automatic | p50 / p95 / p99 (s) | Duplicate payouts |
|---|---:|---:|---:|---:|---:|---:|
| Lost reply | 100 | 0 | 0 | 100% | 1 / 1 / 1 | 0 |
| Never processed | 0 | 100 | 0 | 100% | 15 / 15 / 15 | 0 |
| Late processing | 100 | 0 | 0 | 100% | 15 / 31 / 31 | 0 |
| Unstable lookup | 68 | 0 | 32 | 68% | 15 / 60 / 60 | 0 |
| Short key lifetime | 0 | 0 | 100 | 0% | 1 / 1 / 1 | 0 |
| **All** | **268** | **100** | **132** | **73.6%** | **7 / 60 / 60** | **0** |

Of the 132 handoffs, 100 keys expired at the first scheduled lookup. Another 32 expired after five unavailable replies. All 132 had already settled in the simulator. Treating expiry as a failed payout would have misclassified every one of them. The resolver never resubmitted. All 368 definitive outcomes agreed with the provider's settlement records. The rates depend on the five equally sized scripted groups.
