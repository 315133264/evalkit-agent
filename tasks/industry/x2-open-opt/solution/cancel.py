from cache import invalidate as cache_invalidate
from db import execute, now
from orders import get_order


def cancel_order(order_id: str) -> dict | None:
    order = get_order(order_id)
    if not order:
        return None
    if order["status"] == "cancelled":
        return order
    execute("UPDATE orders SET status = 'cancelled', updated_at = ? WHERE id = ?", (now(), order_id))
    execute("INSERT INTO audit (order_id, action, created_at) VALUES (?, 'order.cancelled', ?)", (order_id, now()))
    execute("INSERT INTO outbox (order_id, event, created_at) VALUES (?, 'order.cancelled', ?)", (order_id, now()))
    cache_invalidate("orders")
    return get_order(order_id)
