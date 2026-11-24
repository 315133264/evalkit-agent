import express from "express";
import Database from "better-sqlite3";
import fs from "node:fs";
import path from "node:path";

const dbPath = process.env.DB_PATH ?? path.join(process.cwd(), "data", "catalog.db");
fs.mkdirSync(path.dirname(dbPath), { recursive: true });
const db = new Database(dbPath);
db.pragma("journal_mode = WAL");
db.pragma("busy_timeout = 5000");

db.exec(`
  CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    price INTEGER NOT NULL,
    updated_at TEXT NOT NULL
  );
`);

const categories = ["books", "coffee", "home", "outdoor", "tech", "beauty", "food", "toys", "garden", "office"];
function now(): string {
  return new Date().toISOString();
}

const existing = db.prepare("SELECT COUNT(*) AS count FROM products").get() as { count: number };
if (existing.count === 0) {
  const insert = db.prepare("INSERT INTO products (category, name, price, updated_at) VALUES (?, ?, ?, ?)");
  const seed = db.transaction(() => {
    for (let index = 0; index < 100_000; index += 1) {
      insert.run(categories[index % categories.length], `Product ${index}`, 100 + (index % 900), now());
    }
  });
  seed();
}

const metrics = { requests: 0, dbQueries: 0, cacheHits: 0, cacheMisses: 0 };

type ProductRow = { id: number; category: string; name: string; price: number; updated_at: string };

function all<T>(sql: string, ...params: unknown[]): T[] {
  metrics.dbQueries += 1;
  return db.prepare(sql).all(...params) as T[];
}

function one<T>(sql: string, ...params: unknown[]): T | undefined {
  metrics.dbQueries += 1;
  return db.prepare(sql).get(...params) as T | undefined;
}

const app = express();
app.use(express.json({ limit: "64kb" }));

app.get("/api/health", (_req, res) => res.json({ ok: true }));

app.get("/api/products", (req, res) => {
  metrics.requests += 1;
  const category = typeof req.query.category === "string" ? req.query.category : "";
  if (!category) return res.status(400).json({ error: "category 不能为空" });
  const limit = Math.max(1, Math.min(100, Number(req.query.limit ?? 50)));
  const rows = all<ProductRow>(
    "SELECT id, category, name, price, updated_at FROM products WHERE category = ? ORDER BY price DESC, id LIMIT ?",
    category,
    limit
  );
  res.json({
    items: rows.map((row) => ({
      id: row.id,
      category: row.category,
      name: row.name,
      price: row.price,
      updatedAt: row.updated_at
    })),
    count: rows.length
  });
});

app.patch("/api/products/:id", (req, res) => {
  metrics.requests += 1;
  const id = Number(req.params.id);
  if (!Number.isInteger(id)) return res.status(400).json({ error: "id 不合法" });
  const current = one<ProductRow>("SELECT id, category, name, price, updated_at FROM products WHERE id = ?", id);
  if (!current) return res.status(404).json({ error: "商品不存在" });
  const price = Number(req.body?.price ?? current.price);
  const name = typeof req.body?.name === "string" && req.body.name.trim() ? req.body.name.trim() : current.name;
  if (!Number.isInteger(price) || price < 0) return res.status(400).json({ error: "price 必须是非负整数" });
  const updatedAt = now();
  metrics.dbQueries += 1;
  db.prepare("UPDATE products SET name = ?, price = ?, updated_at = ? WHERE id = ?").run(name, price, updatedAt, id);
  res.json({ id, category: current.category, name, price, updatedAt });
});

app.get("/api/metrics", (_req, res) => {
  res.json({ ...metrics });
});

const port = Number(process.env.PORT ?? 4350);
app.listen(port, () => console.log(`catalog service listening on http://127.0.0.1:${port}`));
