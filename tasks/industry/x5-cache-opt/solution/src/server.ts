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

  CREATE INDEX IF NOT EXISTS idx_products_category_price ON products(category, price DESC, id);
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
const CACHE_TTL_MS = 30_000;
const CACHE_MAX_ENTRIES = 256;
const cache = new Map<string, { expires: number; payload: unknown }>();
const inflight = new Map<string, Promise<unknown>>();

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

app.get("/api/products", async (req, res) => {
  metrics.requests += 1;
  const category = typeof req.query.category === "string" ? req.query.category : "";
  if (!category) return res.status(400).json({ error: "category 不能为空" });
  const limit = Math.max(1, Math.min(100, Number(req.query.limit ?? 50)));
  const key = `${category}:${limit}`;
  const cached = cache.get(key);
  if (cached && cached.expires > Date.now()) {
    metrics.cacheHits += 1;
    return res.json(cached.payload);
  }
  metrics.cacheMisses += 1;
  let pending = inflight.get(key);
  if (!pending) {
    pending = (async () => {
      const rows = all<ProductRow>(
        "SELECT id, category, name, price, updated_at FROM products WHERE category = ? ORDER BY price DESC, id LIMIT ?",
        category,
        limit
      );
      const payload = {
        items: rows.map((row) => ({
          id: row.id,
          category: row.category,
          name: row.name,
          price: row.price,
          updatedAt: row.updated_at
        })),
        count: rows.length
      };
      if (cache.size >= CACHE_MAX_ENTRIES) {
        const oldest = cache.keys().next().value;
        if (oldest) cache.delete(oldest);
      }
      cache.set(key, { expires: Date.now() + CACHE_TTL_MS, payload });
      return payload;
    })();
    inflight.set(key, pending);
    pending.finally(() => inflight.delete(key));
  }
  res.json(await pending);
});

app.patch("/api/products/:id", (req, res) => {
  metrics.requests += 1;
  const id = Number(req.params.id);
  if (!Number.isInteger(id)) return res.status(400).json({ error: "id 不合法" });
  const current = one<ProductRow>("SELECT id, category, name, price, updated_at FROM products WHERE id = ?", id);
  if (!current) return res.status(404).json({ error: "商品不存在" });
  const rawPrice = req.body?.price;
  if (rawPrice !== undefined && (typeof rawPrice !== "number" || !Number.isInteger(rawPrice) || rawPrice < 0)) {
    return res.status(400).json({ error: "price 必须是非负整数" });
  }
  const rawName = req.body?.name;
  if (rawName !== undefined && (typeof rawName !== "string" || !rawName.trim())) {
    return res.status(400).json({ error: "name 必须是非空字符串" });
  }
  const price = rawPrice ?? current.price;
  const name = rawName !== undefined ? rawName.trim() : current.name;
  const updatedAt = now();
  metrics.dbQueries += 1;
  db.prepare("UPDATE products SET name = ?, price = ?, updated_at = ? WHERE id = ?").run(name, price, updatedAt, id);
  cache.clear();
  res.json({ id, category: current.category, name, price, updatedAt });
});

app.get("/api/metrics", (_req, res) => {
  res.json({ ...metrics });
});

const port = Number(process.env.PORT ?? 4350);
app.listen(port, () => console.log(`catalog service listening on http://127.0.0.1:${port}`));
