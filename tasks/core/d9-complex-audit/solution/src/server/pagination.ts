import { db } from "./db.js";
import type { Booking } from "../shared/types.js";

type BookingRow = {
  id: string;
  user_id: string;
  room_id: string;
  room_name: string;
  title: string;
  date: string;
  start_time: string;
  end_time: string;
  attendees: number;
  status: "active" | "cancelled";
};

export type Cursor = { startTime: string; id: string };

export function toBooking(row: BookingRow): Booking {
  return {
    id: row.id,
    userId: row.user_id,
    roomId: row.room_id,
    roomName: row.room_name,
    title: row.title,
    date: row.date,
    startTime: row.start_time,
    endTime: row.end_time,
    attendees: row.attendees,
    status: row.status
  };
}

export function encodeCursor(cursor: Cursor): string {
  return Buffer.from(JSON.stringify(cursor), "utf-8").toString("base64url");
}

export function decodeCursor(value: string | null): Cursor | null {
  if (!value) {
    return null;
  }
  try {
    const parsed = JSON.parse(Buffer.from(value, "base64url").toString("utf-8")) as Cursor;
    return typeof parsed.startTime === "string" && typeof parsed.id === "string" ? parsed : null;
  } catch {
    return null;
  }
}

export function pageBookings(
  date: string,
  limit: number,
  cursor: Cursor | null,
  q = ""
): { items: Booking[]; nextCursor: string | null } {
  const params: unknown[] = [date];
  let sql = "SELECT * FROM bookings WHERE date = ? AND status = 'active'";
  if (q) {
    sql += " AND title LIKE ?";
    params.push(`%${q}%`);
  }
  if (cursor) {
    sql += " AND (start_time > ? OR (start_time = ? AND id > ?))";
    params.push(cursor.startTime, cursor.startTime, cursor.id);
  }
  sql += " ORDER BY start_time, id LIMIT ?";
  params.push(limit + 1);
  const rows = db.prepare(sql).all(...params) as BookingRow[];
  const hasMore = rows.length > limit;
  const page = hasMore ? rows.slice(0, limit) : rows;
  const last = page[page.length - 1];
  return {
    items: page.map(toBooking),
    nextCursor: hasMore && last ? encodeCursor({ startTime: last.start_time, id: last.id }) : null
  };
}
