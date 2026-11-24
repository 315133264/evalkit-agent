from cache import invalidate as cache_invalidate
from db import execute, now
from orders import get_order


def patch_order(order_id: str, payload: dict) -> dict | None:
    order = get_order(order_id)
    if not order:
        return None
    if order["status"] in ("paid", "cancelled"):
        raise ValueError("已支付/已取消订单不能修改金额")
    amount = payload.get("amount", order["amount"])
    if not isinstance(amount, int) or amount < 0:
        raise ValueError("amount 必须是非负整数")
    execute("UPDATE orders SET amount = ?, updated_at = ? WHERE id = ?", (amount, now(), order_id))
    cache_invalidate("orders")
    return get_order(order_id)
