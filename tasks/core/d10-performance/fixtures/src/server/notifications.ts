import { randomUUID } from "node:crypto";

import { db } from "./db.js";
import type { Notification } from "../shared/types.js";

type NotificationRow = {
  id: string;
  booking_id: string;
  event: string;
  status: "pending" | "sent";
  attempts: number;
  created_at: string;
  sent_at: string | null;
};

export function enqueueNotification(bookingId: string, event: string): void {
  db.prepare(
    "INSERT INTO notification_outbox (id, booking_id, event, status, attempts, created_at) VALUES (?, ?, ?, 'pending', 0, ?)"
  ).run(randomUUID(), bookingId, event, new Date().toISOString());
}

export function startNotificationWorker(): void {
  setInterval(() => {
    const pending = db
      .prepare("SELECT id FROM notification_outbox WHERE status = 'pending' LIMIT 20")
      .all() as Array<{ id: string }>;
    const markSent = db.prepare(
      "UPDATE notification_outbox SET status = 'sent', attempts = attempts + 1, sent_at = ? WHERE id = ?"
    );
    for (const row of pending) {
      markSent.run(new Date().toISOString(), row.id);
    }
  }, 100).unref();
}

export function listNotifications(limit = 100): Notification[] {
  const rows = db
    .prepare("SELECT * FROM notification_outbox ORDER BY created_at DESC LIMIT ?")
    .all(limit) as NotificationRow[];
  return rows.map((row) => ({
    id: row.id,
    bookingId: row.booking_id,
    event: row.event,
    status: row.status,
    attempts: row.attempts,
    createdAt: row.created_at,
    sentAt: row.sent_at
  }));
}
