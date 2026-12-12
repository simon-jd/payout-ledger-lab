"""Start a disposable socket-only PostgreSQL 16 instance in a private directory."""
import os
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

IMAGE = "postgres:16-alpine"
PORT = "27900"


def execute(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


@contextmanager
def database(root, cpus, dev):
    with tempfile.TemporaryDirectory(prefix="pg-", dir=root) as tmp:
        base = Path(tmp).resolve()
        data, sock = base / "data", base / "s"
        data.mkdir(mode=0o700)
        sock.mkdir(mode=0o700)
        container = execute(
            "docker", "run", "--rm", "-d", "--name", "oppl-" + base.name,
            "--user", f"{os.getuid()}:{os.getgid()}", "--network", "none",
            "--cpuset-cpus", cpus, *(["--cpu-shares", "128"] if dev else []),
            "-v", f"{data}:/var/lib/postgresql/data", "-v", f"{sock}:/var/run/postgresql", "-e", f"PGPORT={PORT}",
            "-e", "POSTGRES_HOST_AUTH_METHOD=trust", IMAGE, "postgres",
            "-p", PORT, "-c", "listen_addresses=",
            "-c", "statement_timeout=5000",
            stdout=subprocess.PIPE, text=True).stdout.strip()
        try:
            dsn = f"host={sock} port={PORT} user=postgres dbname=postgres"
            for _ in range(120):
                try:
                    final = (data / "postmaster.pid").read_text().startswith("1\n")
                except FileNotFoundError:
                    final = False
                if final and subprocess.run(
                        ["pg_isready", "-q", "-d", dsn]).returncode == 0:
                    break
                time.sleep(0.25)
            else:
                raise RuntimeError("PostgreSQL did not start")
            yield dsn
        finally:
            execute("docker", "stop", container, stdout=subprocess.DEVNULL)


def export(dsn, target):
    for table in ("accounts", "balances", "entries", "transfers", "outbox"):
        query = "SELECT * FROM " + table
        if table == "entries":
            query = "SELECT request_id, account_id, delta, pending::integer FROM entries"
        with (target / (table + ".csv")).open("xb") as output:
            execute("psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-d", dsn,
                    "-c", f"COPY ({query}) TO STDOUT (FORMAT csv)", stdout=output)
