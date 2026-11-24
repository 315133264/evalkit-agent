import json
import uuid

from db import execute, now, query, query_one


def _report(day: str, ledger: list, gateway: list) -> dict:
    by_txn: dict[str, list] = {}
    for row in gateway:
        by_txn.setdefault(row["txn_id"], []).append(row)
    matched = 0
    for row in ledger:
        if by_txn.get(row["txn_id"]):
            matched += 1
    ledger_total = sum(int(row["amount"]) for row in ledger)
    gateway_total = sum(int(row["amount"]) for row in gateway)
    return {
        "runId": str(uuid.uuid4()),
        "date": day,
        "matched": matched,
        "mismatched": [],
        "duplicates": [],
        "missingInGateway": [],
        "missingInLedger": [],
        "totals": {
            "ledger": ledger_total,
            "gateway": gateway_total,
            "difference": gateway_total - ledger_total,
        },
    }


def reconcile(day: str, idempotency_key: str | None = None) -> tuple[dict, bool]:
    ledger = query("SELECT * FROM ledger WHERE substr(occurred_at, 1, 10) = ?", (day,))
    gateway = query("SELECT * FROM gateway WHERE substr(settled_at, 1, 10) = ?", (day,))
    report = _report(day, ledger, gateway)
    execute(
        "INSERT INTO runs (run_id, idempotency_key, date, report_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (report["runId"], idempotency_key, day, json.dumps(report, ensure_ascii=False), now()),
    )
    execute(
        "INSERT INTO audit (action, detail, created_at) VALUES ('reconciliation.completed', ?, ?)",
        (json.dumps({"date": day, "key": idempotency_key, "runId": report["runId"]}, ensure_ascii=False), now()),
    )
    return report, True


def get_run(idempotency_key: str) -> dict | None:
    row = query_one("SELECT report_json FROM runs WHERE idempotency_key = ? ORDER BY created_at DESC LIMIT 1", (idempotency_key,))
    return json.loads(row["report_json"]) if row else None
