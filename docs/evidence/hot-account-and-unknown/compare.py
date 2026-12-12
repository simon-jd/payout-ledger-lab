"""Compute paired differences from two complete, non-overlapping host windows."""
import json
import sys
from pathlib import Path
from statistics import mean

from audit import require
from experiment import BLOCKS, MODES


def difference(uniform, baseline, candidate):
    base, other = baseline["all"], candidate["all"]
    gap = uniform["all"]["on_time_per_s"] - base["on_time_per_s"]
    total = other["on_time_per_s"] - base["on_time_per_s"]
    hot = candidate["hot"]["on_time_per_s"] - baseline["hot"]["on_time_per_s"]
    p0, p1 = baseline["ordinary"]["p99_ms"], candidate["ordinary"]["p99_ms"]
    isolated = p1 is not None and (p0 is None or p1 <= p0 * 1.1)
    timeout = other["timeout_fraction"] - base["timeout_fraction"]
    return {
        "total_delta_per_s": total, "hot_delta_per_s": hot, "timeout_delta": timeout,
        "uniform_loss_per_s": gap, "recovered_fraction": total / gap if gap > 0 else None,
        "ordinary_p99_delta_ms": p1 - p0 if p0 is not None and p1 is not None else None,
        "meets_thresholds": total > 0 and hot > 0 and isolated and timeout <= 0,
    }


def compare(blocks):
    name = blocks[0]["name"].split("-")[0]
    require([b["name"] for b in blocks] == [name + "-1", name + "-2"], "need both orders for one rate")
    results = {"H1": [], "H2": []}
    clean = True
    for index, block in enumerate(blocks):
        require(not block.get("failed"), "incomplete audit")
        rows = block["records"]
        require([r["mode"] for r in rows] == (MODES if index == 0 else MODES[::-1]), "arm order")
        for row in rows:
            require("audit" in row and "failure" not in row, "incomplete audit")
            require((row["rate"], row["seed"]) == BLOCKS[block["name"]], "workload mismatch")
            require((row["warm"]["seconds"], row["measure"]["seconds"]) == (2, 12), "phase duration")
            for field in ("revision", "kernel", "db_cpus", "go_cpus", "image", "go", "postgres"):
                require(row[field] == blocks[0]["records"][0][field], f"mismatched {field}")
            if row["warm"]["all"]["errors"] or row["measure"]["all"]["errors"]:
                clean = False
        arms = {r["mode"]: r["measure"] for r in rows}
        for mode, pairs in results.items():
            pairs.append(difference(arms["uniform"], arms["H0"], arms[mode]))
    summary = {}
    for mode, pairs in results.items():
        means = {}
        for key in pairs[0]:
            if key != "meets_thresholds":
                values = [pair[key] for pair in pairs]
                means[key] = mean(values) if None not in values else None
        summary[mode] = {"pairs": pairs, "means": means,
                         "improved": clean and all(pair["meets_thresholds"] for pair in pairs)}
    return summary


if __name__ == "__main__":
    print(json.dumps(compare([json.loads(Path(arg).read_text()) for arg in sys.argv[1:]]),
                     indent=2, allow_nan=False))
