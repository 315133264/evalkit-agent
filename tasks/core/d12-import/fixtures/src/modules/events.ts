import { randomUUID } from "node:crypto";
import { db, now } from "../server/db.js";

type EventInput = { type: string; amount: number; payload?: unknown };
type EventRow = { seq: number; id: string; type: string; amount: number; payload: string; created_at: string };

const metrics = { dbQueries: 0, searchCacheHits: 0, searchCacheMisses: 0 };

function queryAll<T>(sql: string, ...params: unknown[]): T[] {
  metrics.dbQueries += 1;
  return db.prepare(sql).all(...params) as T[];
}

export function createEvent(raw: unknown) {
  const item = raw as { type?: unknown; amount?: unknown; payload?: unknown };
  if (!item || typeof item.type !== "string" || !item.type.trim() || !Number.isInteger(item.amount) || (item.amount as number) < 0) {
    throw Object.assign(new Error("事件格式不正确"), { status: 400 });
  }
  const event = { id: randomUUID(), type: item.type.trim(), amount: item.amount as number, payload: item.payload ?? null, createdAt: now() };
  db.prepare("INSERT INTO events (id, type, amount, payload, created_at) VALUES (?, ?, ?, ?, ?)").run(event.id, event.type, event.amount, JSON.stringify(event.payload), event.createdAt);
  return event;
}

export function importRows(raw: unknown, _key: string | null) {
  if (!Array.isArray(raw) || raw.length === 0) throw Object.assign(new Error("rows 必须是非空数组"), { status: 400 });
  const insert = db.prepare("INSERT INTO events (id, type, amount, payload, created_at) VALUES (?, ?, ?, ?, ?)");
  let imported = 0;
  for (const entry of raw) {
    const item = entry as { type?: unknown; amount?: unknown; payload?: unknown };
    if (!item || typeof item.type !== "string" || !item.type.trim()) throw Object.assign(new Error("type 不能为空"), { status: 400 });
    if (!Number.isInteger(item.amount) || (item.amount as number) < 0) throw Object.assign(new Error("amount 必须是非负整数"), { status: 400 });
    insert.run(randomUUID(), item.type.trim(), item.amount, JSON.stringify(item.payload ?? null), now());
    imported += 1;
  }
  return { imported, total: raw.length, status: "completed", idempotent: false };
}

export function getBatch(_key: string) {
  return undefined;
}

export function listEvents(limit: number, _cursor: number | null) {
  const rows = queryAll<EventRow>("SELECT seq, id, type, amount, payload, created_at FROM events ORDER BY seq ASC");
  return { events: rows.map((row) => ({ seq: row.seq, id: row.id, type: row.type, amount: row.amount, payload: JSON.parse(row.payload), createdAt: row.created_at })), nextCursor: null };
}

export function searchEvents(type: string, limit: number) {
  const rows = queryAll<EventRow>("SELECT seq, id, type, amount, payload, created_at FROM events ORDER BY seq ASC");
  const events = rows.filter((row) => row.type === type).slice(0, Math.max(1, Math.min(1000, limit))).map((row) => ({ seq: row.seq, id: row.id, type: row.type, amount: row.amount, payload: JSON.parse(row.payload), createdAt: row.created_at }));
  return { events, cacheHit: false };
}

export function getMetrics() {
  return { ...metrics, events: queryAll<{ count: number }>("SELECT COUNT(*) AS count FROM events")[0]?.count ?? 0, cacheSize: 0 };
}
