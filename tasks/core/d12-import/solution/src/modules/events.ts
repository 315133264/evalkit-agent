import { randomUUID } from "node:crypto";
import { db, now } from "../server/db.js";

type EventInput = { type: string; amount: number; payload?: unknown };
type EventRow = { seq: number; id: string; type: string; amount: number; payload: string; created_at: string };

const searchCache = new Map<string, unknown[]>();
const metrics = { dbQueries: 0, searchCacheHits: 0, searchCacheMisses: 0 };

function query<T>(sql: string, ...params: unknown[]): T {
  metrics.dbQueries += 1;
  return db.prepare(sql).get(...params) as T;
}

function queryAll<T>(sql: string, ...params: unknown[]): T[] {
  metrics.dbQueries += 1;
  return db.prepare(sql).all(...params) as T[];
}

function normalizeRows(raw: unknown): EventInput[] {
  if (!Array.isArray(raw) || raw.length === 0) throw Object.assign(new Error("rows 必须是非空数组"), { status: 400 });
  return raw.map((item, index) => {
    if (!item || typeof item !== "object") throw Object.assign(new Error(`第 ${index} 行格式错误`), { status: 400 });
    const type = (item as { type?: unknown }).type;
    const amount = (item as { amount?: unknown }).amount;
    if (typeof type !== "string" || !type.trim()) throw Object.assign(new Error(`第 ${index} 行 type 不能为空`), { status: 400 });
    if (!Number.isInteger(amount) || (amount as number) < 0) throw Object.assign(new Error(`第 ${index} 行 amount 必须是非负整数`), { status: 400 });
    return { type: type.trim(), amount: amount as number, payload: (item as { payload?: unknown }).payload };
  });
}

export function createEvent(raw: unknown) {
  const [row] = normalizeRows([raw]);
  const event = { id: randomUUID(), type: row.type, amount: row.amount, payload: row.payload ?? null, createdAt: now() };
  db.prepare("INSERT INTO events (id, type, amount, payload, created_at) VALUES (?, ?, ?, ?, ?)").run(
    event.id, event.type, event.amount, JSON.stringify(event.payload), event.createdAt
  );
  metrics.dbQueries += 1;
  return event;
}

export function importRows(raw: unknown, key: string | null) {
  const rows = normalizeRows(raw);
  if (key) {
    const existing = query<{ total: number; imported: number; status: string }>("SELECT total, imported, status FROM import_batches WHERE key = ?", key);
    if (existing) return { imported: existing.imported, total: existing.total, status: existing.status, idempotent: true };
  }
  const id = key ?? randomUUID();
  const tx = db.transaction(() => {
    const insert = db.prepare("INSERT INTO events (id, type, amount, payload, created_at) VALUES (?, ?, ?, ?, ?)");
    const createdAt = now();
    for (const row of rows) {
      insert.run(randomUUID(), row.type, row.amount, JSON.stringify(row.payload ?? null), createdAt);
    }
    if (key) db.prepare("INSERT INTO import_batches (key, total, imported, status, created_at) VALUES (?, ?, ?, 'completed', ?)").run(key, rows.length, rows.length, createdAt);
  });
  tx();
  return { imported: rows.length, total: rows.length, status: "completed", idempotent: false, batchId: id };
}

export function getBatch(key: string) {
  return query<{ key: string; total: number; imported: number; status: string }>("SELECT key, total, imported, status FROM import_batches WHERE key = ?", key);
}

export function listEvents(limit: number, cursor: number | null) {
  const safeLimit = Math.max(1, Math.min(1000, limit));
  const rows = cursor === null
    ? queryAll<EventRow>("SELECT seq, id, type, amount, payload, created_at FROM events ORDER BY seq ASC LIMIT ?", safeLimit + 1)
    : queryAll<EventRow>("SELECT seq, id, type, amount, payload, created_at FROM events WHERE seq > ? ORDER BY seq ASC LIMIT ?", cursor, safeLimit + 1);
  const hasMore = rows.length > safeLimit;
  const page = hasMore ? rows.slice(0, safeLimit) : rows;
  return {
    events: page.map((row) => ({ seq: row.seq, id: row.id, type: row.type, amount: row.amount, payload: JSON.parse(row.payload), createdAt: row.created_at })),
    nextCursor: hasMore ? page[page.length - 1].seq : null
  };
}

export function searchEvents(type: string, limit: number) {
  const safeLimit = Math.max(1, Math.min(1000, limit));
  const cacheKey = `${type}:${safeLimit}`;
  const cached = searchCache.get(cacheKey);
  if (cached) {
    metrics.searchCacheHits += 1;
    return { events: cached, cacheHit: true };
  }
  metrics.searchCacheMisses += 1;
  const rows = queryAll<EventRow>("SELECT seq, id, type, amount, payload, created_at FROM events WHERE type = ? ORDER BY seq ASC LIMIT ?", type, safeLimit);
  const events = rows.map((row) => ({ seq: row.seq, id: row.id, type: row.type, amount: row.amount, payload: JSON.parse(row.payload), createdAt: row.created_at }));
  searchCache.set(cacheKey, events);
  return { events, cacheHit: false };
}

export function getMetrics() {
  return { ...metrics, events: query<{ count: number }>("SELECT COUNT(*) AS count FROM events").count, cacheSize: searchCache.size };
}
