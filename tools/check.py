#!/usr/bin/env python3
"""Checks for posting groups, WAL recovery and unknown provider outcomes."""

import argparse
import csv
import os
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs/evidence/hot-account-and-unknown"
sys.path.insert(0, str(EVIDENCE))
from database import database
from outcomes import report


def crash_check(dsn):
    # This socket belongs to the disposable, network-isolated test container.
    container = "oppl-" + Path(dsn.split(" port=")[0].removeprefix("host=")).parent.name
    psql = ["psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-d", dsn]

    def query(q):
        return sp.check_output([*psql, "-c", q], text=True).strip()

    schema = (ROOT / "internal/ledger/schema.sql").read_text()
    query(
        "CREATE SCHEMA crash; SET search_path=crash; "
        + schema
        + " INSERT INTO accounts VALUES (1,100),(2,100),(3,100);"
    )
    committed = (
        "SET search_path=crash; SELECT post_group('{1,2}','{1,2}','{2,3}','{7,11}')"
    )
    query(committed)
    # A killed PostgreSQL backend forces the postmaster to reinitialize from WAL.
    with sp.Popen(
        psql, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL, text=True
    ) as tx:
        tx.stdin.write(
            "BEGIN; SET search_path=crash; SELECT post_group('{3,4}','{1,2}','{2,3}','{5,9}'); SELECT pg_backend_pid();\n"
        )
        tx.stdin.flush()
        if not tx.stdout.readline().strip():
            raise RuntimeError("uncommitted batch failed")
        pid = int(tx.stdout.readline())
        sp.run(["docker", "exec", container, "sh", "-c", f"kill -9 {pid}"], check=True)
        tx.communicate("COMMIT;\n", timeout=10)
        if tx.returncode == 0:
            raise RuntimeError("expected a lost connection")
    for _ in range(100):
        if not sp.run(["pg_isready", "-q", "-d", dsn]).returncode:
            break
        time.sleep(0.1)
    query(committed)  # retransmit after an ambiguous acknowledgement
    check = query("""SET search_path=crash;
        SELECT array_agg(balance ORDER BY id),
        (SELECT count(*) FROM transfers), (SELECT count(*) FROM outbox),
        (SELECT count(*) FROM entries), (SELECT sum(delta) FROM entries)
        FROM accounts""")
    if check != "{93,96,111}|2|2|4|0":
        raise RuntimeError(("WAL/retry mismatch", check))
    print("WAL recovery and retry passed")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db-cpus", default="8-13")
    a = p.parse_args()
    os.chdir(ROOT)
    sp.run(["go", "vet", "./..."], check=True)
    sp.run(["python3", "-B", "-m", "unittest", "discover", "-s", EVIDENCE], check=True)
    with tempfile.TemporaryDirectory() as directory:
        with database(Path(directory), a.db_cpus, True) as dsn:
            sp.run(
                ["go", "test", "-race", "-count=1", "./..."],
                env=dict(os.environ, LEDGER_TEST_DSN=dsn),
                check=True,
            )
            crash_check(dsn)
    rows = sp.check_output(["go", "run", "./cmd/resolve"], text=True)
    r = report(list(csv.DictReader(rows.splitlines())))["all"]
    if r["duplicates"] or r["mismatches"]:
        raise ValueError(r)
    print(r)


if __name__ == "__main__":
    main()
