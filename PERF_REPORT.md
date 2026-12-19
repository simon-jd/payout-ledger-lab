# Durable commits under a skewed transfer load

This experiment compares two implementations of the H1 writer. Both reserve one FIFO for the hot account and use 31 ordinary workers. Scheduled arrivals, time budgets, PostgreSQL settings, ledger constraints and pool size stay fixed.

## Diagnosis and decision

The reference `0f81f9feac35674e2daf2bd7e5ee2a69010032de` instruments the original `257c11690a7fde54a77b31caf9d484f5e82afd4b` scheduler. At 12,000 offers/s in the first profile, queueing accounted for 98.44% of summed request response time. This includes overdue arrivals and the hot batch collection window. A separate 10 ms observer attributed 30,014 of 37,000 active PostgreSQL samples (81.12%) to WAL write lock or sync waits. Only 345 samples were heavyweight lock waits. Scheduling many ordinary one-transfer commits drove write-ahead log pressure.

The chosen implementation `05f772bb775c3b5cfe1f04d98dbaf40a24d1ae82` takes up to four already queued ordinary transfers. A singleton still uses the original call. A group locks its accounts in sorted order and runs each existing post with its own exception block. A business rejection rolls back that member. Successful members share one durable commit. A database-level failure invalidates all receipts for that group. There is no retry in the load path.

[Exploratory runs](docs/evidence/h1-commits/pilots.json) on the same high-rate seed motivated the cap. A 16-member group (`c65389aecf3d3bb50234bef12ade208086c1005d`) produced 9,638 on-time commits/s, with 18.45% of active backend samples waiting on locks. Four members reduced that share to 3.90% and produced 10,079/s. A 500 µs centralized collector (`607906a9c8866ea7b52705bf0398f837feb399aa`) produced 8,480/s and was reverted. These single trials are separate from the paired comparison.

## Paired results

Across six matched, alternating AB/BA pairs per load, the grouped writer posted **70.0% more durable transfers at 12,000 offers/s**. It still missed 49.06% of the response deadlines. The gain is in overload handling. These runs do not establish sustainable throughput or an improvement in every latency percentile.

Each row sums 72 seconds of scheduled arrivals. Counts are transfers, including multiple transfers that may share one SQL transaction. On-time means the successful response arrived **less than 250 ms after scheduled arrival**. Late transfers still count as durable. Dispatch expirations have no commit. Deadline misses equal late transfers plus expirations. Rates divide durable transfers by the scheduled window, including late arrivals drained after the last offer. ± denotes the sample standard deviation across arms of that revision.

| Offers/s | H1 version | Offered | Durable | On time | Late | Expired | Deadline misses | Durable transfers/s |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 12,000 | Reference | 864,000 | 378,802 | 51,995 | 326,807 | 485,198 | 93.98% | 5,261 ± 3,062 |
| 12,000 | Grouped | 864,000 | 643,901 | 440,162 | 203,739 | 220,099 | 49.06% | 8,943 ± 2,500 |
| 4,000 | Reference | 288,000 | 287,446 | 284,185 | 3,261 | 554 | 1.32% | 3,992 ± 19 |
| 4,000 | Grouped | 288,000 | 288,000 | 288,000 | 0 | 0 | 0.00% | 4,000 ± 0 |

Latency starts at scheduled arrival. The table gives medians of each arm's percentiles in milliseconds across the six seeds. Every offered request contributes to each percentile. A missing commit ranks at ∞ even if the client got a quick expiry response. The observer columns pool active PostgreSQL samples across the six arms.

| Offers/s | H1 version | P50 | P95 | P99 | P99.9 | WAL waits | Heavyweight lock waits |
|---:|---|---:|---:|---:|---:|---:|---:|
| 12,000 | Reference | ∞ | ∞ | ∞ | ∞ | 88.23% | 0.78% |
| 12,000 | Grouped | 140.62 | ∞ | ∞ | ∞ | 69.10% | 5.88% |
| 4,000 | Reference | 4.55 | 16.31 | 36.11 | 53.28 | 76.74% | 0.39% |
| 4,000 | Grouped | 4.27 | 14.88 | 26.14 | 48.86 | 73.47% | 0.38% |

At [12k/s](docs/evidence/h1-commits/high.json) all six pairs increased durable and on-time counts (two-sided sign test on durable counts, p = 0.03125 assuming independent pairs). Median on-time transfers/s rose from 215 to 6,039, with sample SD 1,312 and 4,762. The median for the hot FIFO moved from just 75 to 107 on-time transfers/s. Queueing fell from 98.65% to 92.42% of response time. More time spent waiting on account locks coincided with a slower tail. Counting expiry responses as well, median P50/P95/P99/P99.9 changed from 253.45/263.68/277.08/298.18 to 131.31/272.77/287.30/315.40 ms. The response P99 worsened 3.7%.

A thermal warning interrupted the shared host between measurement groups. The seed 203 client finished its fixed schedule before the paused supervisor resumed the audit. One-minute host load fell from 36.56 at the first start to 3.64 on resumption. Durable counts were 105,980 vs 241,113 for seeds 201–203 and 272,822 vs 402,788 for 204–206. All pairs remain in the totals. Treat the direction as more reliable than the absolute size of the effect.

At [4k/s](docs/evidence/h1-commits/normal.json), five of six pairs reduced P99. The 27.6% reduction in the median P99 is descriptive. All reference misses came from seed 101, where the reference P99 was infinite. Median on-time throughput was 4,000/s for both. There were zero SQL or client errors in either comparison.

[Control runs](docs/evidence/h1-commits/controls.json) exercised every unchanged mode on the grouped revision. Each entry below counts on-time transfers over two 12-second traces. H0 uses ordinary row locks. H2 defers credits and has different visibility semantics. These runs check behavior under load and do not establish a win over H0 or H2 under the historical acceptance criteria.

| Offers/s | Offered per mode | Uniform | H0 | H2 |
|---:|---:|---:|---:|---:|
| 4,000 | 96,000 | 96,000 | 1,384 | 96,000 |
| 12,000 | 288,000 | 8,781 | 758 | 7,217 |

## Validation and trade-offs

For each pair, both arms generated the same trace before dispatch. The digest covers the schedule, request IDs, accounts and amounts in both phases. A new PostgreSQL data directory started with 10,001 accounts and 1 billion minor units per account. Each block of five skewed offers sends one randomly selected credit to the hot account. Transfer sizes are 1–100 units. Warmup lasted 2 seconds, measurement 12 seconds, followed by a full drain and an untimed audit. Writers check expiry at SQL dispatch and late commits remain in the ledger. The hot FIFO keeps its 16-item ceiling and 2 ms timer. A request missing its commit ranks at infinity. A response from an expired request still counts in the separate response-time distribution.

The audit reconstructs every committed transfer, both signed entries, the outbox and every balance including warmup. Tests compare grouped and individual posting across 1,036 mixed inputs and all five tables. They also cover per-job receipt alignment, cancellation, concurrent idempotent replays and reverse account ordering. Killing one backend in the disposable PostgreSQL instance forced WAL recovery across a committed group and an in-flight group. Retrying the previously acknowledged group produced no extra money movement. Go vet, race-enabled tests and seven Python analysis tests passed. The provider simulator resolved 368 of 500 ambiguous replies automatically, sent 132 to manual review and observed zero duplicate settlements or state mismatches.

## Reproduction

Use a full Linux checkout with Docker, Go, Python 3, PostgreSQL client tools and `taskset`. Run inside a short path for the private Unix socket. Output directories must be new. The shared database helper uses `postgres:16-alpine`. Check the local tag against the image digest below for an exact replay.

```bash
python3 -B tools/check.py
python3 -B tools/replay.py ../ledger-h1 0f81f9f 05f772b --pairs 6
python3 -B tools/replay.py ../ledger-controls 05f772b --modes uniform H0 H2 --rates 4000 12000 --pairs 2
python3 tools/replay_stats.py ../ledger-h1/results.json ../ledger-controls/results.json
```

The shared Linux host used an Intel Core i9-13900K, 123 GiB RAM, Ubuntu 26.04.1, kernel 7.0.0-48-generic and ext4 on a Samsung 980 PRO NVMe SSD. PostgreSQL 16.15 used CPUs 0–5 and 16–21, Go 1.27.3 used 6–7 and 22–23 with `go build -trimpath`. The image digest was `postgres@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36`. The harness verifies fsync, full-page writes and synchronous commit are on with a 5 s statement timeout. Trials were serialized with other database measurements. Concurrent host workloads remain a source of variance.

The four exploratory points use the same `tools/replay.py` command with a fresh output path, a single revision from the diagnosis above and `--rates 12000 --pairs 1`. To validate and summarize the checked-in comparisons without starting a database, run `python3 tools/replay_stats.py docs/evidence/h1-commits/{high,normal,controls}.json` in Bash.
