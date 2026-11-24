import { randomUUID } from "node:crypto";
import { db, now } from "../server/db.js";
import { appendAudit, emitOutbox } from "./audit.js";
import { refundForCancellation, listRefunds } from "./billing.js";
import { DomainError, normalizeItems, releaseItems, reserveItems } from "./inventory.js";
import type { OrderItemRow, OrderRow } from "../shared/types.js";

function row(id: string): OrderRow | undefined {
  return db
    .prepare("SELECT id, status, total, created_at, paid_at, cancelled_at FROM orders WHERE id = ?")
    .get(id) as OrderRow | undefined;
}

function items(id: string): OrderItemRow[] {
  return db
    .prepare("SELECT order_id, sku, name, qty, unit_price FROM order_items WHERE order_id = ? ORDER BY sku")
    .all(id) as OrderItemRow[];
}

export function getOrder(id: string) {
  const order = row(id);
  if (!order) throw new DomainError(404, "订单不存在");
  return {
    id: order.id,
    status: order.status,
    total: order.total,
    createdAt: order.created_at,
    paidAt: order.paid_at,
    cancelledAt: order.cancelled_at,
    items: items(id).map((item) => ({
      sku: item.sku,
      name: item.name,
      qty: item.qty,
      unitPrice: item.unit_price
    })),
    refunds: listRefunds(id)
  };
}

export function listOrders(limit: number) {
  const rows = db
    .prepare("SELECT id FROM orders ORDER BY created_at DESC LIMIT ?")
    .all(Math.max(1, Math.min(100, limit))) as { id: string }[];
  return rows.map((entry) => getOrder(String(entry.id)));
}

export function createOrder(rawItems: unknown) {
  const normalized = normalizeItems(rawItems);
  const tx = db.transaction(() => {
    const lines = reserveItems(normalized);
    const total = lines.reduce((sum, line) => sum + line.qty * line.unitPrice, 0);
    const id = randomUUID();
    const createdAt = now();
    db.prepare("INSERT INTO orders (id, status, total, created_at) VALUES (?, 'created', ?, ?)").run(id, total, createdAt);
    const insert = db.prepare(
      "INSERT INTO order_items (order_id, sku, name, qty, unit_price) VALUES (?, ?, ?, ?, ?)"
    );
    for (const line of lines) insert.run(id, line.sku, line.name, line.qty, line.unitPrice);
    appendAudit("order.created", id, { total, items: lines });
    emitOutbox("order.created", { orderId: id, total });
    return getOrder(id);
  });
  return tx();
}

export function payOrder(id: string) {
  const tx = db.transaction(() => {
    const current = row(id);
    if (!current) throw new DomainError(404, "订单不存在");
    if (current.status === "paid") return getOrder(id);
    if (current.status !== "created") throw new DomainError(409, "当前状态不能支付");
    const result = db
      .prepare("UPDATE orders SET status = 'paid', paid_at = ? WHERE id = ? AND status = 'created'")
      .run(now(), id);
    if (result.changes !== 1) throw new DomainError(409, "订单状态已变化");
    appendAudit("order.paid", id, { total: current.total });
    emitOutbox("order.paid", { orderId: id, total: current.total });
    return getOrder(id);
  });
  return tx();
}

export function cancelOrder(id: string) {
  const tx = db.transaction(() => {
    const current = row(id);
    if (!current) throw new DomainError(404, "订单不存在");
    if (current.status === "cancelled") return getOrder(id);
    if (current.status !== "created" && current.status !== "paid") {
      throw new DomainError(409, "当前状态不能取消");
    }

    const result = db
      .prepare("UPDATE orders SET status = 'cancelled', cancelled_at = ? WHERE id = ? AND status IN ('created','paid')")
      .run(now(), id);
    if (result.changes !== 1) {
      const latest = row(id);
      if (latest?.status === "cancelled") return getOrder(id);
      throw new DomainError(409, "订单状态已变化");
    }

    const lines = items(id);
    releaseItems(lines.map((line) => ({ sku: line.sku, qty: line.qty })));
    if (current.status === "paid") {
      const { refund, created } = refundForCancellation(current);
      if (created) {
        appendAudit("refund.created", id, { refundId: refund.id, amount: refund.amount });
        emitOutbox("order.refunded", { orderId: id, refundId: refund.id, amount: refund.amount });
      }
    }
    appendAudit("order.cancelled", id, { status: current.status, total: current.total });
    emitOutbox("order.cancelled", { orderId: id, total: current.total });
    return getOrder(id);
  });
  return tx();
}
