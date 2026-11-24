import { randomUUID } from "node:crypto";
import { db, now } from "../server/db.js";
import type { OrderRow, RefundRow } from "../shared/types.js";

export function refundForCancellation(order: OrderRow): { refund: RefundRow; created: boolean } {
  const key = `cancel:${order.id}`;
  const existing = db
    .prepare("SELECT id, order_id, amount, status, created_at FROM refunds WHERE order_id = ? AND idempotency_key = ?")
    .get(order.id, key) as RefundRow | undefined;
  if (existing) return { refund: existing, created: false };

  const refund: RefundRow = {
    id: randomUUID(),
    order_id: order.id,
    amount: order.total,
    status: "succeeded",
    created_at: now()
  };
  db.prepare(
    "INSERT INTO refunds (id, order_id, amount, status, idempotency_key, created_at) VALUES (?, ?, ?, ?, ?, ?)"
  ).run(refund.id, refund.order_id, refund.amount, refund.status, key, refund.created_at);
  return { refund, created: true };
}

export function listRefunds(orderId: string): RefundRow[] {
  return db
    .prepare("SELECT id, order_id, amount, status, created_at FROM refunds WHERE order_id = ? ORDER BY created_at")
    .all(orderId) as RefundRow[];
}
