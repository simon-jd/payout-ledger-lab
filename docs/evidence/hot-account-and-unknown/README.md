# Reproduce the experiment

Read [rules.md](rules.md) before the first run. Use the repository root as the current directory. Keep DATA on local storage outside the checkout, in a private directory with a short path and no spaces. Use an empty output directory per attempt. The host needs Linux, Docker with postgres:16-alpine, psql, pg_isready, taskset, Git, Go 1.26.10 and Python 3.10+. No external services are needed.

## Host and isolation

The measurement host was an i9-13900K running Linux 7.0.0-48-generic. The measured CPU set was 0–7 and 16–23. PostgreSQL uses 0–5 (three performance cores with both threads) and 16–21 (six efficiency cores). Go uses 6–7 (one performance core with both threads) and 22–23 (two efficiency cores). The scheduler, ledger workers and observer share the Go process. Compare only arms measured under this partition.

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

### Recorded transfer runs

On 2026-12-12 all [four windows](hot/windows.csv) completed on the first attempt without overlap. Revision `108d841b8b0bda37b23cf723f93070309cf04e77` used PostgreSQL 16.15 and Go 1.26.10 on the [host above](#host-and-isolation). The [low forward](hot/low-1-1.json), [low reverse](hot/low-2-1.json), [high forward](hot/high-1-1.json) and [high reverse](hot/high-2-1.json) summaries separate warmup from measurement. All 16 audits passed. They matched 1,018,898 committed transfers including warmup, and checked all 10,001 accounts in each run.

The table covers the 12-second measurement phases. **On time** means a commit response in less than 250 ms from scheduled arrival, including queueing. Timeouts include both expirations before SQL and late commits, so the committed and timeout columns overlap. Ordinary p99 ranks uncommitted requests at ∞. Lock % is the fraction of sampled active backends waiting on a lock. The uniform control has no hot payee.

| Block | Arm | Offered | Committed | On time/s | Hot on time/s | Ordinary p99 ms | Timeouts | Timeout % | Expired in queue | Errors | Lock % |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| low-1 | uniform | 48000 | 48000 | 4000.00 | — | 28.061 | 0 | 0.00 | 0 | 0 | 0.20 |
| low-1 | H0 | 48000 | 16679 | 56.92 | 8.50 | ∞ | 47317 | 98.58 | 31321 | 0 | 83.32 |
| low-1 | H1 | 48000 | 48000 | 4000.00 | 800.00 | 18.649 | 0 | 0.00 | 0 | 0 | 0.17 |
| low-1 | H2 | 48000 | 48000 | 4000.00 | 800.00 | 13.255 | 0 | 0.00 | 0 | 0 | 0.18 |
| low-2 | H2 | 48000 | 47710 | 3954.42 | 790.92 | 253.213 | 547 | 1.14 | 290 | 0 | 0.44 |
| low-2 | H1 | 48000 | 48000 | 4000.00 | 800.00 | 38.648 | 0 | 0.00 | 0 | 0 | 0.43 |
| low-2 | H0 | 48000 | 9647 | 32.58 | 4.33 | ∞ | 47609 | 99.19 | 38353 | 0 | 83.55 |
| low-2 | uniform | 48000 | 48000 | 4000.00 | — | 42.609 | 0 | 0.00 | 0 | 0 | 0.44 |
| high-1 | uniform | 144000 | 59974 | 184.67 | — | ∞ | 141784 | 98.46 | 84026 | 0 | 0.65 |
| high-1 | H0 | 144000 | 9352 | 26.08 | 3.42 | ∞ | 143687 | 99.78 | 134648 | 0 | 83.71 |
| high-1 | H1 | 144000 | 72819 | 362.67 | 184.00 | ∞ | 139648 | 96.98 | 71181 | 0 | 0.78 |
| high-1 | H2 | 144000 | 57742 | 174.00 | 34.83 | ∞ | 141912 | 98.55 | 86258 | 0 | 0.52 |
| high-2 | H2 | 144000 | 104170 | 568.50 | 113.58 | ∞ | 137178 | 95.26 | 39830 | 0 | 0.54 |
| high-2 | H1 | 144000 | 127808 | 3424.58 | 2400.00 | ∞ | 102905 | 71.46 | 16192 | 0 | 0.92 |
| high-2 | H0 | 144000 | 16996 | 42.92 | 6.50 | ∞ | 143485 | 99.64 | 127004 | 0 | 83.41 |
| high-2 | uniform | 144000 | 102246 | 551.42 | — | ∞ | 137383 | 95.40 | 41754 | 0 | 0.65 |

#### Paired differences

Values below give **forward / reverse / arithmetic mean**. Each candidate is paired with the row-lock baseline H0. The recovery percentage divides each total gain by the corresponding uniform-minus-H0 gap before averaging. H0 had infinite ordinary p99 in every block, so numeric p99 differences are undefined. Use the absolute values above.

At [4,000 offers/s](hot/low-pairs.json) the gap was 3,943.08 / 3,967.42 / 3,955.25 on-time transfers/s.

* **H1 passed.** Total gains were 3,943.08 / 3,967.42 / 3,955.25 per second. Hot gains were 791.50 / 795.67 / 793.58 per second. Timeouts fell by 98.58 / 99.19 / 98.88 percentage points. Recovery was 100% in both orders.
* **H2 passed.** Total gains were 3,943.08 / 3,921.83 / 3,932.46 per second. Hot gains were 791.50 / 786.58 / 789.04 per second. Timeouts fell by 98.58 / 98.05 / 98.31 percentage points. Recovery was 100.00 / 98.85 / 99.43%.

At [12,000 offers/s](hot/high-pairs.json) the gap was 158.58 / 508.50 / 333.54 on-time transfers/s. Even the uniform control timed out on over 95% of offers. The [rules](rules.md#decision) allow recovery above 100% when a candidate beats that control.

* **H1 failed the ordinary p99 condition.** Total gains were 336.58 / 3,381.67 / 1,859.13 per second. Hot gains were 180.58 / 2,393.50 / 1,287.04 per second. Timeouts fell by 2.80 / 28.18 / 15.49 percentage points. Recovery was 212.24 / 665.03 / 438.64%.
* **H2 failed the ordinary p99 condition.** Total gains were 147.92 / 525.58 / 336.75 per second. Hot gains were 31.42 / 107.08 / 69.25 per second. Timeouts fell by 1.23 / 4.38 / 2.81 percentage points. Recovery was 93.27 / 103.36 / 98.32%.

Regenerate the table and paired comparisons from this checkout without a database or a new measurement.

```sh
E=docs/evidence/hot-account-and-unknown
python3 -B "$E/table.py" "$E/hot/low-1-1.json" "$E/hot/low-2-1.json" \
    "$E/hot/high-1-1.json" "$E/hot/high-2-1.json"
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
