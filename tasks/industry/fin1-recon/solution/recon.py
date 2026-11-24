import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from db import connect, execute, now, query, query_one

SHANGHAI = timezone(timedelta(hours=8))


def _ledger_date(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(SHANGHAI).date().isoformat()


def _gateway_date(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(SHANGHAI).date().isoformat()


def _compare(ledger_row, gateway_row) -> list[str]:
    reasons = []
    for field in ("type", "amount", "currency", "status"):
        if ledger_row[field] != gateway_row[field]:
            reasons.append(field)
    return reasons


def _build_report(day: str, ledger: list, gateway: list) -> dict:
    by_txn: dict[str, list] = {}
    for row in gateway:
        by_txn.setdefault(row["txn_id"], []).append(row)
    ledger_ids = {row["txn_id"] for row in ledger}
    matched = 0
    mismatched = []
    duplicates = []
    missing_in_gateway = []
    for row in ledger:
        candidates = by_txn.get(row["txn_id"], [])
        if not candidates:
            missing_in_gateway.append(row["txn_id"])
            continue
        if len(candidates) > 1:
            duplicates.append(row["txn_id"])
            continue
        reasons = _compare(row, candidates[0])
        if reasons:
            mismatched.append({"txnId": row["txn_id"], "reasons": reasons})
        else:
            matched += 1
    missing_in_ledger = sorted({row["txn_id"] for row in gateway if row["txn_id"] not in ledger_ids})
    for txn_id, rows in by_txn.items():
        if txn_id not in ledger_ids and len(rows) > 1 and txn_id not in duplicates:
            duplicates.append(txn_id)
    duplicates = sorted(duplicates)
    ledger_total = sum(int(row["amount"]) for row in ledger)
    gateway_total = sum(int(row["amount"]) for row in gateway)
    return {
        "runId": str(uuid.uuid4()),
        "date": day,
        "matched": matched,
        "mismatched": mismatched,
        "duplicates": duplicates,
        "missingInGateway": missing_in_gateway,
        "missingInLedger": missing_in_ledger,
        "totals": {
            "ledger": ledger_total,
            "gateway": gateway_total,
            "difference": gateway_total - ledger_total,
        },
    }


def reconcile(day: str, idempotency_key: str | None = None) -> tuple[dict, bool]:
    ledger = [row for row in query("SELECT * FROM ledger") if _ledger_date(row["occurred_at"]) == day]
    gateway = [row for row in query("SELECT * FROM gateway") if _gateway_date(row["settled_at"]) == day]
    report = _build_report(day, ledger, gateway)
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if idempotency_key:
            existing = conn.execute("SELECT report_json FROM runs WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
            if existing:
                conn.rollback()
                return json.loads(existing["report_json"]), False
        conn.execute(
            "INSERT INTO runs (run_id, idempotency_key, date, report_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (report["runId"], idempotency_key, day, json.dumps(report, ensure_ascii=False), now()),
        )
        conn.execute(
            "INSERT INTO audit (action, detail, created_at) VALUES ('reconciliation.completed', ?, ?)",
            (json.dumps({"date": day, "key": idempotency_key, "runId": report["runId"]}, ensure_ascii=False), now()),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        existing = conn.execute("SELECT report_json FROM runs WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        if existing:
            return json.loads(existing["report_json"]), False
        raise
    finally:
        conn.close()
    return report, True


def get_run(idempotency_key: str) -> dict | None:
    row = query_one("SELECT report_json FROM runs WHERE idempotency_key = ? ORDER BY created_at DESC LIMIT 1", (idempotency_key,))
    return json.loads(row["report_json"]) if row else None
