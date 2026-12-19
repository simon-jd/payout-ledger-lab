#!/usr/bin/env python3
"""Compare exactly pinned open-loop binaries in fresh isolated databases."""

import argparse
import csv
import fcntl
import hashlib
import math
import os
import platform
import subprocess as sp
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs/evidence/hot-account-and-unknown"))
from database import IMAGE, database, export
from experiment import DB_CPUS, GO_CPUS, output, save
from metrics import check


def build(out, revision):
    tree = out / revision
    tree.mkdir()
    archive = sp.check_output(["git", "archive", revision], cwd=ROOT)
    sp.run(["tar", "-x", "-C", tree], input=archive, check=True)
    sp.run(
        ["go", "build", "-trimpath", "-o", tree / "load", "./cmd/load"],
        cwd=tree,
        check=True,
    )
    return tree / "load"


def ptiles(xs):
    xs = sorted(xs)
    return [
        x / 1e6 if math.isfinite(x) else None
        for x in (xs[math.ceil(len(xs) * p / 1000) - 1] for p in (500, 950, 990, 999))
    ]


def read_results(path):
    result = check(path)
    h = hashlib.sha256()
    with (path / "requests.csv").open() as f:
        all_times, reply_times, starts, durations = [], [], [], []
        for r in csv.DictReader(f):
            h.update(
                ",".join(
                    r[k] for k in ("phase", "id", "payer", "payee", "amount", "due_ns")
                ).encode()
                + b"\n"
            )
            if r["phase"] != "measure":
                continue
            latency = int(r["done_ns"]) - int(r["due_ns"])
            all_times.append(latency if r["result"] == "ok" else math.inf)
            reply_times.append(latency)
            starts.append(int(r["start_ns"]) - int(r["due_ns"]))
            durations.append(int(r["done_ns"]) - int(r["start_ns"]))
    total = sum(starts) + sum(durations)
    result.update(
        trace_sha256=h.hexdigest(),
        latency_ms=ptiles(all_times),
        response_ms=ptiles(reply_times),
        queue_ms=ptiles(starts),
        service_ms=ptiles(durations),
        queue_pct=100 * sum(starts) / total,
    )
    return result


def run(target, binary, rate, seed, mode, db_cpus, go_cpus):
    target.mkdir()
    with database(target.parent, db_cpus, False) as dsn:

        def sql(query):
            return output(
                "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-d", dsn, "-c", query
            )

        settings = sql(
            "SELECT current_setting('fsync'),current_setting('synchronous_commit'),"
            "current_setting('full_page_writes'),current_setting('statement_timeout')"
        )
        if settings != "on|on|on|5s":
            raise ValueError(settings)
        save(
            target / "config.json",
            dict(
                mode=mode,
                rate=rate,
                seed=seed,
                warm=2,
                measure=12,
                durability=settings,
                postgres=sql("SHOW server_version"),
                kernel=platform.release(),
                cpu=next(
                    x.split(":")[1].strip()
                    for x in Path("/proc/cpuinfo").read_text().splitlines()
                    if x.startswith("model name")
                ),
                db_cpus=db_cpus,
                go_cpus=go_cpus,
                image=output(
                    "docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"
                ),
                go=output("go", "version", str(binary)).split()[-1],
                revision=binary.parent.name,
            ),
        )
        with (target / "locks.json").open("x") as out:
            sp.run(
                [
                    "taskset",
                    "-c",
                    go_cpus,
                    binary,
                    "-mode",
                    mode,
                    "-rate",
                    str(rate),
                    "-seed",
                    str(seed),
                    "-warm",
                    "2",
                    "-seconds",
                    "12",
                ],
                cwd=target,
                env={**os.environ, "LEDGER_DSN": dsn},
                check=True,
                stdout=out,
            )
        export(dsn, target)
    record = read_results(target)
    save(target / "summary.json", record)
    print(
        target.name,
        record["measure"]["all"],
        record["latency_ms"],
        record["queue_pct"],
        record["locks"],
        flush=True,
    )
    if record["measure"]["all"]["errors"] or record["warm"]["all"]["errors"]:
        raise ValueError("SQL or client failure")
    return record


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("baseline")
    p.add_argument("candidate", nargs="?")
    p.add_argument("--rates", type=int, nargs="+", default=[12000, 4000])
    p.add_argument(
        "--modes", nargs="+", choices=["uniform", "H0", "H1", "H2"], default=["H1"]
    )
    p.add_argument("--pairs", type=int, default=6)
    p.add_argument("--db-cpus", default=DB_CPUS)
    p.add_argument("--go-cpus", default=GO_CPUS)
    p.add_argument("--lock", type=Path, default=Path("/tmp/ledger-replay.lock"))
    a = p.parse_args()
    root = a.out.resolve()
    root.mkdir(mode=0o700)
    arms = [a.baseline] + ([a.candidate] if a.candidate else [])
    binaries = [
        build(root, output("git", "rev-parse", "--verify", rev + "^{commit}"))
        for rev in arms
    ]
    rows = []
    for rate in a.rates:
        for mode in a.modes:
            for i in range(a.pairs):
                seed = (201 if rate >= 12000 else 101) + i
                with a.lock.open("a") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    pair = [
                        run(
                            root / f"{mode}-{rate}-{seed}-{binary.parent.name[:8]}",
                            binary,
                            rate,
                            seed,
                            mode,
                            a.db_cpus,
                            a.go_cpus,
                        )
                        for binary in binaries[:: (-1 if i % 2 else 1)]
                    ]
                if len({row["trace_sha256"] for row in pair}) != 1:
                    raise ValueError("traces differ")
                rows.extend(pair)
    save(root / "results.json", rows)


if __name__ == "__main__":
    main()
