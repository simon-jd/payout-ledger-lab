"""Count outcomes and validate the resolver against the simulated settlements."""
import csv
import json
import sys
from collections import Counter

from audit import require

SCENARIOS = ["lost_reply", "not_processed", "late_processing", "unstable_query", "key_expiry"]


def totals(rows):
    durations = sorted(int(r["elapsed_s"]) for r in rows)
    n = len(rows)
    states = Counter(r["state"] for r in rows)
    settlements = [int(r["settlements"]) for r in rows]
    mismatches = [r["id"] for r in rows if
                  (r["state"] == "PAID" and int(r["settlements"]) != 1) or
                  (r["state"] == "NOT_PAID" and int(r["settlements"]) != 0) or
                  (r["scenario"] == "not_processed") != (int(r["settlements"]) == 0)]
    return {
        "n": n,
        "resolution_s": {f"p{p}": durations[(n * p + 99) // 100 - 1] for p in (50, 95, 99)},
        "elapsed_histogram_s": dict(Counter(durations)),
        "paid": states["PAID"], "unpaid": states["NOT_PAID"], "manual": states["MANUAL"],
        "automatic_fraction": (states["PAID"] + states["NOT_PAID"]) / n,
        "manual_reasons": dict(Counter(r["reason"] for r in rows if r["state"] == "MANUAL")),
        "duplicates": sum(max(0, count - 1) for count in settlements),
        "mismatches": mismatches,
    }


def report(rows):
    require(len(rows) == 500 and {int(r["id"]) for r in rows} == set(range(1, 501)), "intent coverage")
    require(len({r["key"] for r in rows}) == 500, "repeated key")
    require(Counter(r["scenario"] for r in rows) == {s: 100 for s in SCENARIOS}, "scenario coverage")
    for row in rows:
        require(row["state"] in {"PAID", "NOT_PAID", "MANUAL"}, "unfinished intent")
        require(0 < int(row["elapsed_s"]) <= int(row["ttl_s"]), "invalid resolution time")
        require(int(row["settlements"]) >= 0, "invalid payment count")
    groups = {s: totals([r for r in rows if r["scenario"] == s]) for s in SCENARIOS}
    groups["all"] = totals(rows)
    return groups


def enqueue(rows, destination):
    # Exclude simulator ground truth from the work queue.
    fields = ["id", "key", "ttl_s", "elapsed_s", "reason", "queries"]
    writer = csv.DictWriter(destination, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in sorted(rows, key=lambda r: (int(r["elapsed_s"]), int(r["id"]))):
        if row["state"] == "MANUAL":
            writer.writerow(row)


if __name__ == "__main__":
    with open(sys.argv[1], newline="") as data:
        rows = list(csv.DictReader(data))
    result = report(rows)
    with open(sys.argv[2], "x", newline="") as queue:
        enqueue(rows, queue)
    print(json.dumps(result, indent=2))
    if result["all"]["duplicates"] or result["all"]["mismatches"]:
        sys.exit("settlement check failed")
