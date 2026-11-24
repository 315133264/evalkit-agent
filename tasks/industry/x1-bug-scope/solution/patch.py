from db import execute, now
from orders import get_order


def patch_order(order_id: str, payload: dict) -> dict | None:
    order = get_order(order_id)
    if not order:
        return None
    amount = payload.get("amount", order["amount"])
    if not isinstance(amount, int) or amount < 0:
        raise ValueError("amount 必须是非负整数")
    execute("UPDATE orders SET amount = ?, updated_at = ? WHERE id = ?", (amount, now(), order_id))
    return get_order(order_id)
