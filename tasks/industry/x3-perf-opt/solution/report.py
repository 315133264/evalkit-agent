from datetime import date, timedelta

from db import query_one, today


def daily_report(day: str | None = None) -> dict:
    target = day or today()
    start = f"{target}T00:00:00"
    end = f"{(date.fromisoformat(target) + timedelta(days=1)).isoformat()}T00:00:00"
    row = query_one(
        """
        SELECT
          (SELECT COUNT(*) FROM orders WHERE created_at >= :start AND created_at < :end) AS orders,
          (SELECT COALESCE(SUM(amount), 0) FROM orders WHERE created_at >= :start AND created_at < :end) AS order_total,
          (SELECT COUNT(*) FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE o.created_at >= :start AND o.created_at < :end) AS items,
          (SELECT COALESCE(SUM(i.qty * i.unit_price), 0) FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE o.created_at >= :start AND o.created_at < :end) AS item_total
        """,
        {"start": start, "end": end},
    )
    return {
        "date": target,
        "orders": int(row["orders"]),
        "orderTotal": int(row["order_total"]),
        "items": int(row["items"]),
        "itemTotal": int(row["item_total"]),
    }
