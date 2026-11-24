import { randomUUID } from "node:crypto";

import { db } from "./db.js";
import { recordAudit } from "./audit.js";
import { enqueueNotification } from "./notifications.js";
import { decodeCursor, pageBookings, toBooking, type Cursor } from "./pagination.js";
import { getRoom } from "./rooms.js";
import type { Booking, BookingPage } from "../shared/types.js";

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

type CreateInput = {
  title: string;
  roomId: string;
  date: string;
  startTime: string;
  endTime: string;
  attendees: number;
};

export class BookingError extends Error {
  constructor(
    message: string,
    public status: number
  ) {
    super(message);
  }
}

function isDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return false;
  }
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

function isTime(value: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(value);
}

export async function createBooking(
  userId: string,
  input: CreateInput,
  idempotencyKey: string
): Promise<Booking> {
  if (idempotencyKey) {
    const existing = db
      .prepare("SELECT booking_id FROM idempotency_keys WHERE key = ?")
      .get(idempotencyKey) as { booking_id: string } | undefined;
    if (existing) {
      const row = db.prepare("SELECT * FROM bookings WHERE id = ?").get(existing.booking_id) as
        | BookingRow
        | undefined;
      if (row) {
        return toBooking(row);
      }
    }
  }

  const title = typeof input.title === "string" ? input.title.trim() : "";
  if (!title) {
    throw new BookingError("标题不能为空", 400);
  }
  if (!isDate(input.date)) {
    throw new BookingError("日期格式不正确", 400);
  }
  if (!isTime(input.startTime) || !isTime(input.endTime)) {
    throw new BookingError("时间格式不正确", 400);
  }
  if (input.endTime <= input.startTime) {
    throw new BookingError("结束时间必须晚于开始时间", 400);
  }
  const room = getRoom(input.roomId);
  if (!room) {
    throw new BookingError("会议室不存在", 400);
  }
  if (!Number.isInteger(input.attendees) || input.attendees <= 0) {
    throw new BookingError("参会人数必须是正整数", 400);
  }
  if (input.attendees > room.capacity) {
    throw new BookingError(`参会人数不能超过 ${room.name} 的容量 ${room.capacity}`, 400);
  }
  const conflict = db
    .prepare(
      "SELECT id FROM bookings WHERE room_id = ? AND date = ? AND status = 'active' AND start_time < ? AND end_time > ? LIMIT 1"
    )
    .get(input.roomId, input.date, input.endTime, input.startTime);
  if (conflict) {
    throw new BookingError("该会议室在所选时段已被预约", 409);
  }

  await new Promise((resolve) => setTimeout(resolve, 80));

  const booking = {
    id: randomUUID(),
    userId,
    roomId: input.roomId,
    roomName: room.name,
    title,
    date: input.date,
    startTime: input.startTime,
    endTime: input.endTime,
    attendees: input.attendees,
    status: "active" as const
  };

  db.prepare(
    "INSERT INTO bookings (id, user_id, room_id, room_name, title, date, start_time, end_time, attendees, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
  ).run(
    booking.id,
    booking.userId,
    booking.roomId,
    booking.roomName,
    booking.title,
    booking.date,
    booking.startTime,
    booking.endTime,
    booking.attendees,
    booking.status,
    new Date().toISOString()
  );

  recordAudit({
    action: "booking.created",
    actorId: userId,
    bookingId: booking.id,
    roomId: booking.roomId
  });
  enqueueNotification(booking.id, "booking.created");

  if (idempotencyKey) {
    db.prepare("INSERT INTO idempotency_keys (key, booking_id, created_at) VALUES (?, ?, ?)").run(
      idempotencyKey,
      booking.id,
      new Date().toISOString()
    );
  }

  return booking;
}

export function listBookings(
  date: string,
  limit: number,
  cursor: string | null,
  q: string
): BookingPage {
  if (!isDate(date)) {
    throw new BookingError("日期格式不正确", 400);
  }
  const parsedCursor: Cursor | null = decodeCursor(cursor);
  return pageBookings(date, limit, parsedCursor, q);
}

export function cancelBooking(userId: string, bookingId: string): Booking {
  const row = db.prepare("SELECT * FROM bookings WHERE id = ?").get(bookingId) as
    | BookingRow
    | undefined;
  if (!row) {
    throw new BookingError("预约不存在", 404);
  }
  if (row.status === "cancelled") {
    throw new BookingError("预约已取消", 409);
  }
  db.prepare("UPDATE bookings SET status = 'cancelled' WHERE id = ?").run(bookingId);
  return { ...toBooking(row), status: "cancelled" };
}
