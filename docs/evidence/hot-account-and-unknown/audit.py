"""Reconcile database exports against the client manifest, without ledger code."""
import csv
import json
import sys
from pathlib import Path

ACCOUNTS = 10_001
OPENING = 1_000_000_000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rows(directory, table):
    with (directory / (table + ".csv")).open(newline="") as data:
        for row in csv.reader(data):
            yield tuple(map(int, row))


def reconcile(directory):
    receipts = {}
    with (directory / "requests.csv").open(newline="") as data:
        for expected, row in enumerate(csv.DictReader(data), 1):
            key, src, dst, amount = (int(row[field]) for field in ("id", "payer", "payee", "amount"))
            require(key == expected, f"manifest gap or duplicate at {expected}")
            require(1 <= src <= ACCOUNTS and 1 <= dst <= ACCOUNTS and src != dst and amount > 0,
                    f"bad transfer {key}")
            require(row["result"] in ("ok", "expired", "error"), f"missing outcome {key}")
            if row["result"] == "ok":
                receipts[key] = (src, dst, amount)
    require(receipts, "no committed requests")
    for table in ("transfers", "outbox"):
        expected = receipts.copy()
        for key, src, dst, amount in rows(directory, table):
            require(expected.pop(key, None) == (src, dst, amount), f"{table} mismatch {key}")
        require(not expected, f"{table} missing {len(expected)} rows")

    balances = dict.fromkeys(range(1, ACCOUNTS + 1), OPENING)
    legs = {}
    for key, (src, dst, amount) in receipts.items():
        legs[key, src] = -amount
        legs[key, dst] = amount
    for key, account, delta in rows(directory, "entries"):
        require(legs.pop((key, account), None) == delta, f"wrong ledger leg {key}/{account}")
        balances[account] += delta
    require(not legs, f"missing {len(legs)} ledger legs")
    for account, balance in rows(directory, "accounts"):
        require(balances.pop(account, None) == balance and balance >= 0, f"balance mismatch {account}")
    require(not balances, f"missing {len(balances)} accounts")
    return {"verified_transfers": len(receipts), "verified_accounts": ACCOUNTS}


if __name__ == "__main__":
    print(json.dumps(reconcile(Path(sys.argv[1]))))
