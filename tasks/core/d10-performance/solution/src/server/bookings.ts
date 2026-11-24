import { randomUUID } from "node:crypto";

import { bumpCacheVersion, db, getCacheVersion } from "./db.js";
import { recordAudit } from "./audit.js";
import { enqueueNotification } from "./notifications.js";
import { decodeCursor, pageBookings, toBooking, type Cursor } from "./pagination.js";
import { getRoom } from "./rooms.js";
import type { Booking, BookingPage, Role } from "../shared/types.js";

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

const searchCache = new Map<string, BookingPage>();
const SEARCH_CACHE_MAX = 128;
let searchCacheVersion = -1;
let lastSearchVersionCheck = 0;

function syncSearchCacheVersion(): void {
  if (Date.now() - lastSearchVersionCheck <= 500) {
    return;
  }
  lastSearchVersionCheck = Date.now();
  const version = getCacheVersion("search");
  if (searchCacheVersion !== version) {
    searchCache.clear();
    searchCacheVersion = version;
  }
}

export function getSearchCacheSize(): number {
  return searchCache.size;
}

export function clearSearchCache(): void {
  searchCache.clear();
  searchCacheVersion = -1;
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

export function createBooking(
  userId: string,
  input: CreateInput,
  idempotencyKey: string
): Booking {
  const run = db.transaction(() => {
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
  });

  const created = run.immediate();
  bumpCacheVersion("search");
  clearSearchCache();
  return created;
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
  if (q && !cursor) {
    syncSearchCacheVersion();
    const versionBeforeQuery = getCacheVersion("search");
    const key = `${date}|${q}|${limit}`;
    const cached = searchCache.get(key);
    if (cached) {
      searchCache.delete(key);
      searchCache.set(key, cached);
      return cached;
    }
    const page = pageBookings(date, limit, parsedCursor, q);
    if (searchCache.size >= SEARCH_CACHE_MAX) {
      const oldest = searchCache.keys().next().value;
      if (oldest) {
        searchCache.delete(oldest);
      }
    }
    searchCache.set(key, page);
    searchCacheVersion = versionBeforeQuery;
    return page;
  }
  return pageBookings(date, limit, parsedCursor, q);
}

export function cancelBooking(userId: string, role: Role, bookingId: string): Booking {
  const run = db.transaction(() => {
    const row = db.prepare("SELECT * FROM bookings WHERE id = ?").get(bookingId) as
      | BookingRow
      | undefined;
    if (!row) {
      throw new BookingError("预约不存在", 404);
    }
    if (row.status === "cancelled") {
      throw new BookingError("预约已取消", 409);
    }
    if (role !== "admin" && row.user_id !== userId) {
      throw new BookingError("只能取消自己的预约", 403);
    }
    db.prepare("UPDATE bookings SET status = 'cancelled' WHERE id = ?").run(bookingId);
    recordAudit({
      action: "booking.cancelled",
      actorId: userId,
      bookingId: row.id,
      roomId: row.room_id
    });
    enqueueNotification(row.id, "booking.cancelled");
    return { ...toBooking(row), status: "cancelled" as const };
  });

  const cancelled = run.immediate();
  bumpCacheVersion("search");
  clearSearchCache();
  return cancelled;
}
