import { randomUUID } from "node:crypto";
import { db, now } from "../server/db.js";

export function appendAudit(type: string, orderId: string | null, payload: Record<string, unknown>): void {
  db.prepare(
    "INSERT INTO audit_events (id, type, order_id, payload, created_at) VALUES (?, ?, ?, ?, ?)"
  ).run(randomUUID(), type, orderId, JSON.stringify(payload), now());
}

export function emitOutbox(topic: string, payload: Record<string, unknown>): void {
  db.prepare(
    "INSERT INTO outbox (id, topic, payload, processed, created_at) VALUES (?, ?, ?, 0, ?)"
  ).run(randomUUID(), topic, JSON.stringify(payload), now());
}

export function listAudit(limit: number, cursor: number | null): { events: unknown[]; nextCursor: number | null } {
  const safeLimit = Math.max(1, Math.min(100, limit));
  type AuditRow = { seq: number; type: string; order_id: string | null; payload: string; created_at: string };
  const rows = (cursor === null
    ? db.prepare("SELECT seq, type, order_id, payload, created_at FROM audit_events ORDER BY seq ASC LIMIT ?").all(safeLimit + 1)
    : db.prepare("SELECT seq, type, order_id, payload, created_at FROM audit_events WHERE seq > ? ORDER BY seq ASC LIMIT ?").all(cursor, safeLimit + 1)) as AuditRow[];
  const hasMore = rows.length > safeLimit;
  const page = hasMore ? rows.slice(0, safeLimit) : rows;
  return {
    events: page.map((row) => ({
      seq: row.seq,
      type: row.type,
      orderId: row.order_id,
      payload: JSON.parse(row.payload),
      createdAt: row.created_at
    })),
    nextCursor: hasMore ? Number(page[page.length - 1].seq) : null
  };
}
