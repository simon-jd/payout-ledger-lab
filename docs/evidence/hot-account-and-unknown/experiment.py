"""One reversible four-arm block per invocation. Reconciliation runs separately."""
import argparse
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from database import IMAGE, database, execute, export
from metrics import check, summarize

MODES = ["uniform", "H0", "H1", "H2"]
BLOCKS = {"low-1": (4000, 101), "low-2": (4000, 102),
          "high-1": (12000, 201), "high-2": (12000, 202)}
DB_CPUS = "0-5,16-21"
GO_CPUS = "6-7,22-23"


def save(path, value):
    with path.open("x") as out:
        json.dump(value, out, indent=2, allow_nan=False)
        out.write("\n")


def output(*args):
    return execute(*args, stdout=subprocess.PIPE, text=True).stdout.strip()


def run_arm(root, target, mode, rate, seed, dev=False):
    target.mkdir()
    db_cpus = os.environ["OP_DEV_CPUS_NOW"] if dev else DB_CPUS
    go_cpus = os.environ["OP_DEV_CPUS_NOW"] if dev else GO_CPUS
    warm, measure = (1, 1) if dev else (2, 12)
    with database(root, db_cpus, dev) as dsn:
        save(target / "config.json", dict(
            mode=mode, rate=rate, seed=seed, warm=warm, measure=measure,
            kernel=platform.release(), db_cpus=db_cpus, go_cpus=go_cpus,
            postgres=output("psql", "-XAt", "-d", dsn, "-c", "SHOW server_version"),
            image=output("docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"),
            go=output("go", "version", str(root / "load")).split()[-1],
            revision=output("git", "rev-parse", "HEAD")))
        with (target / "locks.json").open("x") as out:
            execute("taskset", "-c", go_cpus, root / "load", "-mode", mode, "-rate", str(rate),
                    "-seed", str(seed), "-warm", str(warm), "-seconds", str(measure),
                    cwd=target, env={**os.environ, "LEDGER_DSN": dsn}, stdout=out)
        export(dsn, target)


def smoke(root):
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        for mode in MODES:
            target = Path(tmp) / mode
            run_arm(root, target, mode, 400, 11, dev=True)
            result = check(target)
            if result["audit"]["verified_transfers"] != 800:
                raise ValueError(f"incomplete smoke: {mode}")
            if mode == "H1" and not result["locks"]["Batches"]:
                raise ValueError("hot writer inactive")
            if mode == "H2" and not result["locks"]["Compactions"]:
                raise ValueError("compactor inactive")
            print(mode, result["audit"], flush=True)


def unit(root, name, directory):
    if not os.getenv("OP_GUARD_UNIT") or os.environ.get("OP_MEASURE_CPUS") != "0-7,16-23":
        sys.exit("expected a guarded run on 0-7,16-23")
    if output("git", "status", "--porcelain"):
        sys.exit("commit the experiment before running")
    rate, seed = BLOCKS[name]
    directory.mkdir()
    order = MODES if name.endswith("1") else MODES[::-1]
    save(directory / "block.json", dict(name=name, order=order, guard=os.environ["OP_GUARD_UNIT"]))
    failed = []
    for mode in order:
        if shutil.disk_usage(root).free < 200 * 1024**3:
            sys.exit("insufficient free disk space")
        try:
            run_arm(root, directory / mode, mode, rate, seed)
        except Exception as exc:
            failed.append(mode)
            print(mode, type(exc).__name__, file=sys.stderr)
            save(directory / (mode + ".failure.json"), {"failure": type(exc).__name__})
    if failed:
        sys.exit("failed: " + ", ".join(failed))


def audit(directory):
    block = json.loads((directory / "block.json").read_text())
    records = []
    for mode in block["order"]:
        path = directory / mode
        try:
            row = check(path)
        except Exception as exc:
            print(mode, str(exc), file=sys.stderr)
            try:
                row = summarize(path)
            except Exception:
                row = {"mode": mode}
            row["failure"] = type(exc).__name__
        # Teardown can fail after a complete export. Keep both outcomes.
        marker = directory / (mode + ".failure.json")
        if marker.exists():
            if "failure" in row:
                row["audit_failure"] = row["failure"]
            try:
                row["failure"] = json.loads(marker.read_text())["failure"]
            except (OSError, ValueError, KeyError, TypeError):
                row["failure"] = "unreadable failure marker"
        records.append(row)
    failed = any("failure" in row for row in records)
    save(directory / "summary.json", dict(block, records=records, failed=failed))
    if failed:
        sys.exit("invalid block, see summary and logs")


def terminate(signum, frame):
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["test", "smoke", "unit", "audit"])
    parser.add_argument("root", type=Path)
    parser.add_argument("name", nargs="?", choices=BLOCKS)
    parser.add_argument("--attempt", type=int, default=1)
    args = parser.parse_args()
    data = args.root.resolve()
    if args.action == "test":
        with database(data, os.environ["OP_DEV_CPUS_NOW"], True) as dsn:
            execute("go", "test", "./...", env={**os.environ, "LEDGER_TEST_DSN": dsn})
    elif args.action == "smoke":
        smoke(data)
    elif not args.name:
        parser.error("block name required")
    else:
        folder = data / f"{args.name}-{args.attempt}"
        if args.action == "unit":
            unit(data, args.name, folder)
        else:
            audit(folder)
