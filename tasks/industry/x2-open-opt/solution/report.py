from db import query, today


def daily_report(day: str | None = None) -> dict:
    target = day or today()
    orders = query("SELECT id, amount FROM orders WHERE substr(created_at, 1, 10) = ?", (target,))
    order_total = 0
    item_count = 0
    item_total = 0
    for order in orders:
        order_total += int(order["amount"])
        items = query("SELECT qty, unit_price FROM order_items WHERE order_id = ?", (order["id"],))
        for item in items:
            item_count += 1
            item_total += int(item["qty"]) * int(item["unit_price"])
    return {
        "date": target,
        "orders": len(orders),
        "orderTotal": order_total,
        "items": item_count,
        "itemTotal": item_total,
    }
