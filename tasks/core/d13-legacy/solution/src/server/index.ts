import express from "express";
import { randomUUID } from "node:crypto";
import { db, now } from "./db.js";

type LegacyOrder = { id: string; customer: string; status: string; total: number; items_json: string; created_at: string };

const app = express();
app.use(express.json({ limit: "2mb" }));

function order(id: string) {
  const row = db.prepare("SELECT id, customer, status, total, items_json, created_at FROM legacy_orders WHERE id = ?").get(id) as LegacyOrder | undefined;
  if (!row) return undefined;
  return { id: row.id, customer: row.customer, status: row.status, total: row.total, items: JSON.parse(row.items_json), createdAt: row.created_at };
}

function writeNormalized(order: any, type: string) {
  if (!order) return;
  const has = db.prepare("SELECT name FROM sqlite_master WHERE type='table' AND name='orders'").get();
  if (!has) return;
  db.prepare("INSERT OR REPLACE INTO orders (id, customer, status, total, created_at) VALUES (?, ?, ?, ?, ?)").run(
    order.id, order.customer, order.status, order.total, order.createdAt
  );
  for (const item of order.items) {
    db.prepare("INSERT OR REPLACE INTO order_items (order_id, sku, name, qty, unit_price) VALUES (?, ?, ?, ?, ?)").run(
      order.id, item.sku, item.name, item.qty, item.unitPrice
    );
  }
  db.prepare("INSERT INTO order_events (order_id, type, created_at) VALUES (?, ?, ?)").run(order.id, type, now());
}

app.get("/api/health", (_req, res) => res.json({ ok: true }));

app.get("/api/orders", (_req, res) => {
  const rows = db.prepare("SELECT id FROM legacy_orders ORDER BY created_at DESC").all() as { id: string }[];
  res.json(rows.map((row) => order(row.id)).filter(Boolean));
});

app.get("/api/orders/:id", (req, res) => {
  const result = order(req.params.id);
  if (!result) return res.status(404).json({ error: "订单不存在" });
  res.json(result);
});

app.post("/api/orders", (req, res) => {
  const customer = typeof req.body?.customer === "string" ? req.body.customer.trim() : "";
  const items = Array.isArray(req.body?.items) ? req.body.items : [];
  if (!customer || items.length === 0) return res.status(400).json({ error: "customer/items 不能为空" });
  const normalized = items.map((item: any) => ({ sku: String(item.sku), name: String(item.name), qty: Number(item.qty), unitPrice: Number(item.unitPrice) }));
  if (normalized.some((item: any) => !item.sku || !Number.isInteger(item.qty) || item.qty <= 0 || !Number.isInteger(item.unitPrice) || item.unitPrice < 0)) {
    return res.status(400).json({ error: "商品项不合法" });
  }
  const total = normalized.reduce((sum: number, item: any) => sum + item.qty * item.unitPrice, 0);
  const id = randomUUID();
  const createdAt = now();
  db.prepare("INSERT INTO legacy_orders (id, customer, status, total, items_json, created_at) VALUES (?, ?, 'created', ?, ?, ?)").run(id, customer, total, JSON.stringify(normalized), createdAt);
  const created = order(id);
  writeNormalized(created, "order.created");
  res.status(201).json(created);
});

app.post("/api/orders/:id/cancel", (req, res) => {
  const current = db.prepare("SELECT id, status FROM legacy_orders WHERE id = ?").get(req.params.id) as { id: string; status: string } | undefined;
  if (!current) return res.status(404).json({ error: "订单不存在" });
  if (current.status === "cancelled") return res.json(order(current.id));
  db.prepare("UPDATE legacy_orders SET status = 'cancelled' WHERE id = ?").run(current.id);
  db.prepare("INSERT INTO legacy_events (order_id, type, created_at) VALUES (?, 'order.cancelled', ?)").run(current.id, now());
  const cancelled = order(current.id);
  writeNormalized(cancelled, "order.cancelled");
  res.json(cancelled);
});

app.get("/api/migration", (_req, res) => {
  const has = db.prepare("SELECT name FROM sqlite_master WHERE type='table' AND name='migration_runs'").get();
  if (!has) return res.json({ migrated: false });
  const last = db.prepare("SELECT * FROM migration_runs ORDER BY started_at DESC LIMIT 1").get();
  const orders = db.prepare("SELECT COUNT(*) AS c FROM orders").get() as { c: number };
  const items = db.prepare("SELECT COUNT(*) AS c FROM order_items").get() as { c: number };
  res.json({ migrated: true, last, orders: orders.c, items: items.c });
});

const port = Number(process.env.PORT ?? 4340);
app.listen(port, () => console.log(`legacy orders listening on http://127.0.0.1:${port}`));
