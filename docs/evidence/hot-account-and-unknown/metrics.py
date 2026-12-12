"""Summarize every scheduled request, including queue expirations and SQL errors."""
import csv
import json
import math
from collections import Counter

from audit import reconcile, require

BUDGET_NS = 250_000_000


def stats(records, seconds):
    counts = Counter()
    latencies = []
    codes = Counter()
    for row in records:
        elapsed = int(row["done_ns"]) - int(row["due_ns"])
        require(elapsed >= 0, "completion precedes schedule")
        result = row["result"]
        if result == "error":
            codes[row["code"]] += 1
        if result == "expired":
            require(elapsed >= BUDGET_NS, "premature expiration")
        timeout = elapsed >= BUDGET_NS or row["code"] == "57014"
        counts["timeouts"] += timeout
        counts["expired"] += result == "expired"
        counts["errors"] += result == "error"
        counts["committed"] += result == "ok"
        counts["on_time"] += result == "ok" and not timeout
        latencies.append(elapsed if result == "ok" else math.inf)
    n = len(latencies)
    if not n:
        return None
    p99 = sorted(latencies)[(99 * n + 99) // 100 - 1]
    return dict(counts, offered=n, error_codes=dict(codes), on_time_per_s=counts["on_time"] / seconds,
                timeout_fraction=counts["timeouts"] / n,
                p99_ms=p99 / 1e6 if math.isfinite(p99) else None)


def summarize(path):
    config = json.loads((path / "config.json").read_text())
    mode, rate = config["mode"], config["rate"]
    locks = json.loads((path / "locks.json").read_text())
    require(locks["Polls"] > 0 and 0 <= locks["Waiting"] <= locks["Active"], "invalid lock counters")
    with (path / "requests.csv").open(newline="") as f:
        reader = csv.DictReader(f)
        phases = {}
        for phase in ("warm", "measure"):
            duration = config.pop(phase)
            records = []
            hot = []
            ordinary = []
            for i in range(rate * duration):
                row = next(reader, None)
                require(row is not None and row["phase"] == phase, f"incomplete {phase} trace")
                require(int(row["due_ns"]) == i * 1_000_000_000 // rate, "incorrect schedule")
                records.append(row)
                (hot if row["payee"] == "1" else ordinary).append(row)
            require(len(hot) == (0 if mode == "uniform" else rate * duration // 5), "incorrect skew")
            phases[phase] = {"seconds": duration, "all": stats(records, duration),
                             "hot": stats(hot, duration), "ordinary": stats(ordinary, duration)}
        require(next(reader, None) is None, "extra requests")
    return dict(config, **phases, locks=locks)


def check(path):
    result = summarize(path)
    result["audit"] = reconcile(path)
    require(result["mode"] == "H2" or result["audit"]["pending"] == 0, "unexpected pending entries")
    return result
