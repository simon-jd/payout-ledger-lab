import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import audit
from metrics import stats


class EvidenceTest(unittest.TestCase):
    def test_late_and_missing_commits(self):
        rows = [{"result": r, "due_ns": "100", "done_ns": str(100 + ns), "code": code}
                for r, ns, code in [("ok", 1_000_000, ""), ("ok", 250_000_000, ""),
                                    ("expired", 251_000_000, ""), ("error", 50_000, "23514")]]
        result = stats(rows, 2)
        self.assertEqual((result["on_time_per_s"], result["timeouts"], result["errors"]), (0.5, 2, 1))
        self.assertEqual(result["committed"], 2)
        self.assertIsNone(result["p99_ms"])
        self.assertEqual(stats(rows[:2], 2)["p99_ms"], 250)

    @patch.object(audit, "ACCOUNTS", 2)
    @patch.object(audit, "OPENING", 10)
    def test_reconcile_pending_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = {"requests": "id,payer,payee,amount,result\n1,2,1,3,ok\n",
                    "accounts": "1,10\n2,7\n", "balances": "1,13\n2,7\n",
                    "transfers": "1,2,1,3\n", "outbox": "1,2,1,3\n",
                    "entries": "1,2,-3,0\n1,1,3,1\n"}
            for table, value in data.items():
                (root / (table + ".csv")).write_text(value)
            self.assertEqual(audit.reconcile(root)["pending"], 1)
            for table, broken in [("outbox", ""), ("transfers", data["transfers"] * 2),
                                  ("entries", "1,2,-4,0\n1,1,4,1\n"),
                                  ("balances", "1,10\n2,7\n"), ("accounts", "1,13\n2,7\n"),
                                  ("requests", data["requests"].replace("ok", "error"))]:
                with self.subTest(table=table):
                    file = root / (table + ".csv")
                    file.write_text(broken)
                    with self.assertRaises(ValueError):
                        audit.reconcile(root)
                    file.write_text(data[table])


class OutcomeTest(unittest.TestCase):
    def test_duplicate_and_wrong_negative(self):
        from outcomes import totals
        rows = [{"id": "1", "elapsed_s": "1", "scenario": "lost_reply",
                 "state": "PAID", "settlements": "2"},
                {"id": "2", "elapsed_s": "7", "scenario": "late_processing",
                 "state": "NOT_PAID", "settlements": "1"}]
        result = totals(rows)
        self.assertEqual(result["duplicates"], 1)
        self.assertEqual(result["mismatches"], ["1", "2"])
        self.assertEqual(result["resolution_s"], {"p50": 1, "p95": 7, "p99": 7})
