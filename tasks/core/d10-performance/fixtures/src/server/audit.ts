import { randomUUID } from "node:crypto";

import { db } from "./db.js";
import type { AuditEvent } from "../shared/types.js";

type AuditRow = {
  id: string;
  action: string;
  actor_id: string;
  booking_id: string | null;
  room_id: string | null;
  detail: string;
  created_at: string;
};

export function recordAudit(input: {
  action: string;
  actorId: string;
  bookingId?: string | null;
  roomId?: string | null;
  detail?: string;
}): void {
  db.prepare(
    "INSERT INTO audit_events (id, action, actor_id, booking_id, room_id, detail, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
  ).run(
    randomUUID(),
    input.action,
    input.actorId,
    input.bookingId ?? null,
    input.roomId ?? null,
    input.detail ?? "",
    new Date().toISOString()
  );
}

export function listAudit(limit = 100): AuditEvent[] {
  const rows = db
    .prepare("SELECT * FROM audit_events ORDER BY created_at DESC LIMIT ?")
    .all(limit) as AuditRow[];
  return rows.map((row) => ({
    id: row.id,
    action: row.action,
    actorId: row.actor_id,
    bookingId: row.booking_id,
    roomId: row.room_id,
    detail: row.detail,
    createdAt: row.created_at
  }));
}
