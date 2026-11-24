import uuid

from cache import get as cache_get
from cache import set as cache_set
from db import now, query, query_one, execute


def serialize(row) -> dict:
    return {
        "id": row["id"],
        "customer": row["customer"],
        "amount": row["amount"],
        "status": row["status"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def create_order(payload: dict, idempotency_key: str | None) -> tuple[dict, bool]:
    customer = payload.get("customer")
    amount = payload.get("amount")
    if not isinstance(customer, str) or not customer.strip():
        raise ValueError("customer 不能为空")
    if not isinstance(amount, int) or amount < 0:
        raise ValueError("amount 必须是非负整数")
    if idempotency_key:
        existing = query_one("SELECT * FROM orders WHERE idempotency_key = ?", (idempotency_key,))
        if existing:
            return serialize(existing), False
    order_id = str(uuid.uuid4())
    created = now()
    execute(
        "INSERT INTO orders (id, customer, amount, status, idempotency_key, created_at, updated_at) VALUES (?, ?, ?, 'created', ?, ?, ?)",
        (order_id, customer.strip(), amount, idempotency_key, created, created),
    )
    return serialize(query_one("SELECT * FROM orders WHERE id = ?", (order_id,))), True


def list_orders() -> list[dict]:
    cached = cache_get("orders")
    if cached is not None:
        return cached  # type: ignore[return-value]
    rows = query("SELECT * FROM orders ORDER BY created_at DESC")
    result = [serialize(row) for row in rows]
    cache_set("orders", result)
    return result


def get_order(order_id: str) -> dict | None:
    row = query_one("SELECT * FROM orders WHERE id = ?", (order_id,))
    return serialize(row) if row else None
