"""Print matched, complete-arm summaries. Missing commits rank at infinity."""

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path


def q(values):
    x = st.median(v if v is not None else float("inf") for v in values)
    return round(x, 4)


def stats(rows):
    groups = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        jobs = row["measure"]["all"]
        check = row["audit"]
        if (
            jobs["errors"]
            or row["warm"]["all"]["errors"]
            or jobs["offered"] != row["rate"] * 12
            or jobs["offered"] != jobs["committed"] + jobs["expired"]
            or jobs["offered"] != jobs["on_time"] + jobs["timeouts"]
            or row["durability"] != "on|on|on|5s"
            or check["verified_transfers"]
            != jobs["committed"] + row["warm"]["all"]["committed"]
            or check["verified_accounts"] != 10001
        ):
            raise ValueError("incomplete or failed trial")
        group = groups[row["rate"], row["mode"]][row["revision"]]
        if row["seed"] in group:
            raise ValueError("duplicate seed")
        group[row["seed"]] = row
    for (rate, mode), arms in groups.items():
        for sha, runs in arms.items():
            print(rate, mode, sha, len(runs))
            r = list(runs.values())
            on_time = [x["measure"]["all"]["on_time_per_s"] for x in r]
            print(
                "on-time/s",
                q(on_time),
                "sample SD",
                round(st.stdev(on_time), 2) if len(r) > 1 else None,
            )
            for k in ("latency_ms", "response_ms", "queue_ms", "service_ms"):
                print(k, list(map(q, zip(*(x[k] for x in r)))))
            print(
                "hot/s",
                q(x["measure"]["hot"]["on_time_per_s"] for x in r)
                if mode != "uniform"
                else None,
                "ordinary P99 ms",
                q(x["measure"]["ordinary"]["p99_ms"] for x in r),
            )
            print(
                "timeout %",
                q(x["measure"]["all"]["timeout_fraction"] * 100 for x in r),
                "queue %",
                q(x["queue_pct"] for x in r),
            )
            active = sum(x["locks"]["Active"] for x in r)
            wal = sum(
                x["locks"]["Wait"].get(k, 0)
                for x in r
                for k in ["IO:WALSync", "LWLock:WALWrite"]
            )
            print(
                "samples",
                active,
                "WAL %",
                round(100 * wal / active, 2),
                "lock %",
                round(100 * sum(x["locks"]["Waiting"] for x in r) / active, 2),
            )
            for k in [
                "offered",
                "on_time",
                "committed",
                "expired",
                "timeouts",
                "errors",
            ]:
                print(k, sum(x["measure"]["all"][k] for x in r), end=" ")
            print()
            m = [x["measure"]["all"] for x in r]
            durable = [v["committed"] / 12 for v in m]
            print(
                "durable transfers/s",
                round(st.mean(durable), 2),
                "sample SD",
                round(st.stdev(durable), 2) if len(r) > 1 else None,
                "late transfers",
                sum(v["committed"] - v["on_time"] for v in m),
                "aggregate miss %",
                round(
                    100 * sum(v["timeouts"] for v in m) / sum(v["offered"] for v in m),
                    2,
                ),
            )
        if len(arms) == 2:
            a, b = arms.values()
            if a.keys() != b.keys() or any(
                a[i]["trace_sha256"] != b[i]["trace_sha256"] for i in a
            ):
                raise ValueError("unpaired traces")
            increases = [
                b[i]["measure"]["all"]["committed"]
                - a[i]["measure"]["all"]["committed"]
                for i in a
            ]
            total = sum(r["measure"]["all"]["committed"] for r in a.values())
            print(
                "paired committed increases",
                increases,
                "aggregate gain %",
                round(sum(increases) * 100 / total, 2) if total else None,
            )
            delta = [
                b[i]["measure"]["all"]["on_time_per_s"]
                - a[i]["measure"]["all"]["on_time_per_s"]
                for i in a
            ]
            print(
                "paired delta/s",
                delta,
                "median",
                q(delta),
                "wins",
                sum(d > 0 for d in delta),
            )


if __name__ == "__main__":
    stats(
        [trial for path in sys.argv[1:] for trial in json.loads(Path(path).read_text())]
    )
