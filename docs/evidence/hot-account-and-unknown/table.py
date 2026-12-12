"""Render the measured phases and paired decisions from the four audited blocks."""
import json
import sys
from pathlib import Path

from compare import compare


def value(number, spec=".2f", missing="—"):
    return format(number, spec) if number is not None else missing


def report(blocks):
    print("| Block | Arm | Offered | Committed | On time/s | Hot on time/s | Ordinary p99 ms | Timeouts | Timeout % | Expired in queue | Errors | Lock % |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for block in blocks:
        for row in block["records"]:
            m, locks = row["measure"], row["locks"]
            total, hot = m["all"], m["hot"]
            share = 100 * locks["Waiting"] / locks["Active"] if locks["Active"] else None
            print("| " + " | ".join(map(str, [
                block["name"], row["mode"], total["offered"], total["committed"],
                value(total["on_time_per_s"]), value(hot and hot["on_time_per_s"]),
                value(m["ordinary"]["p99_ms"], ".3f", "∞"), total["timeouts"],
                value(100 * total["timeout_fraction"]), total["expired"], total["errors"],
                value(share),
            ])) + " |")
    print()
    print("Each triple gives the forward order, reverse order and arithmetic mean. "
          "Changes are relative to H0. Timeout differences are in percentage points. "
          "A dash denotes an undefined value.")
    for left, right in (blocks[:2], blocks[2:]):
        results = compare([left, right])
        print(f'\n### {left["records"][0]["rate"]:,} offers/s\n')
        for mode, comparison in results.items():
            rows = [*comparison["pairs"], comparison["means"]]

            def triple(key, scale=1):
                return " / ".join(value(None if r[key] is None else r[key] * scale) for r in rows)

            if mode == "H1":
                print(f'Uniform minus H0 on time/s was {triple("uniform_loss_per_s")}.\n')
            verdict = "passed" if comparison["improved"] else "did not pass"
            print(f'* **{mode} {verdict}**. Total/s changed by {triple("total_delta_per_s")}, '
                  f'hot/s by {triple("hot_delta_per_s")}, ordinary p99 by '
                  f'{triple("ordinary_p99_delta_ms")} ms and timeouts by {triple("timeout_delta", 100)} pp. '
                  f'Recovered share (%) was {triple("recovered_fraction", 100)}.')


if __name__ == "__main__":
    report([json.loads(Path(path).read_text()) for path in sys.argv[1:]])
