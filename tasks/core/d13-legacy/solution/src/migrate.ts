import { randomUUID } from "node:crypto";
import { db, now } from "./server/db.js";

type Legacy = { id: string; customer: string; status: string; total: number; items_json: string; created_at: string };

function migrate() {
  const runId = randomUUID();
  const startedAt = now();
  db.prepare("INSERT INTO migration_runs (id, started_at, status) VALUES (?, ?, 'running')").run(runId, startedAt);
  try {
    const tx = db.transaction(() => {
      const orders = db.prepare("SELECT id, customer, status, total, items_json, created_at FROM legacy_orders").all() as Legacy[];
      let itemCount = 0;
      for (const order of orders) {
        db.prepare("INSERT OR IGNORE INTO orders (id, customer, status, total, created_at) VALUES (?, ?, ?, ?, ?)").run(
          order.id, order.customer, order.status, order.total, order.created_at
        );
        const items = JSON.parse(order.items_json) as { sku: string; name: string; qty: number; unitPrice: number }[];
        for (const item of items) {
          db.prepare("INSERT OR IGNORE INTO order_items (order_id, sku, name, qty, unit_price) VALUES (?, ?, ?, ?, ?)").run(
            order.id, item.sku, item.name, item.qty, item.unitPrice
          );
          itemCount += 1;
        }
      }
      db.prepare("UPDATE migration_runs SET finished_at=?, orders=?, items=?, status='completed' WHERE id=?").run(now(), orders.length, itemCount, runId);
    });
    tx();
    console.log(JSON.stringify({ ok: true, orders: db.prepare("SELECT COUNT(*) AS c FROM orders").get(), items: db.prepare("SELECT COUNT(*) AS c FROM order_items").get() }));
  } catch (error) {
    db.prepare("UPDATE migration_runs SET finished_at=?, status='failed' WHERE id=?").run(now(), runId);
    console.error(error);
    process.exit(1);
  }
}

function rollback() {
  const tx = db.transaction(() => {
    db.exec("DROP TABLE IF EXISTS order_items; DROP TABLE IF EXISTS order_events; DROP TABLE IF EXISTS orders; DROP TABLE IF EXISTS migration_runs;");
  });
  tx();
  console.log(JSON.stringify({ ok: true, rolled_back: true }));
}

if (process.argv[2] === "rollback") rollback();
else migrate();
