"""Exercise the same export, audit and comparison formats used by the runner."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import audit
from compare import compare
from experiment import BLOCKS, MODES, audit as audit_block, save
from metrics import BUDGET_NS


def fixture(directory, name):
    directory.mkdir()
    rate, seed = BLOCKS[name]
    order = MODES if name.endswith("-1") else MODES[::-1]
    save(directory / "block.json", dict(name=name, order=order, guard="fixture"))
    for mode in order:
        arm = directory / mode
        arm.mkdir()
        save(arm / "config.json", dict(mode=mode, rate=rate, seed=seed, warm=2, measure=12,
                                       revision="test", kernel="linux", db_cpus="0", go_cpus="1",
                                       image="test", go="test", postgres="16"))
        save(arm / "locks.json", dict(Polls=1, Active=2, Waiting=1))
        # Only the first request of each phase commits. All others expire.
        with (arm / "requests.csv").open("w") as trace:
            trace.write("id,phase,payer,payee,amount,due_ns,done_ns,result,code\n")
            key = 0
            for phase, seconds in (("warm", 2), ("measure", 12)):
                for i in range(rate * seconds):
                    key += 1
                    payee = 1 if mode != "uniform" and i % 5 == 4 else 3
                    due = i * 1_000_000_000 // rate
                    elapsed, result = (BUDGET_NS, "expired") if i else (1, "ok")
                    trace.write(f"{key},{phase},2,{payee},1,{due},{due + elapsed},{result},\n")
        keys = (1, rate * 2 + 1)
        for table in ("transfers", "outbox"):
            (arm / f"{table}.csv").write_text("".join(f"{k},2,3,1\n" for k in keys))
        (arm / "entries.csv").write_text("".join(f"{k},2,-1,0\n{k},3,1,0\n" for k in keys))
        for table in ("accounts", "balances"):
            with (arm / f"{table}.csv").open("w") as out:
                for i in range(1, audit.ACCOUNTS + 1):
                    out.write(f"{i},{audit.OPENING + {2: -2, 3: 2}.get(i, 0)}\n")


@patch.dict(BLOCKS, {"low-1": (5, 101), "low-2": (5, 102)})
@patch.object(audit, "ACCOUNTS", 3)
class ComparisonTest(unittest.TestCase):
    def test_audited_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocks = []
            for name in ("low-1", "low-2"):
                directory = Path(tmp) / name
                fixture(directory, name)
                audit_block(directory)
                blocks.append(json.loads((directory / "summary.json").read_text()))
            result = compare(blocks)
            for mode in ("H1", "H2"):
                self.assertEqual(len(result[mode]["pairs"]), 2)
                self.assertEqual(result[mode]["means"]["total_delta_per_s"], 0)
                self.assertFalse(result[mode]["improved"])
            blocks[1]["records"][0]["measure"]["seconds"] = 11
            with self.assertRaisesRegex(ValueError, "phase duration"):
                compare(blocks)

    def test_failure_after_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "low-1"
            fixture(directory, "low-1")
            save(directory / "H1.failure.json", {"failure": "CalledProcessError"})
            with self.assertRaisesRegex(SystemExit, "invalid block"):
                audit_block(directory)
            block = json.loads((directory / "summary.json").read_text())
            self.assertTrue(block["failed"])
            row = next(r for r in block["records"] if r["mode"] == "H1")
            self.assertEqual(row["failure"], "CalledProcessError")
            self.assertEqual(row["audit"]["verified_transfers"], 2)
            self.assertEqual(row["measure"]["all"]["expired"], 59)
            with self.assertRaisesRegex(ValueError, "incomplete audit"):
                compare([block, {"name": "low-2"}])
