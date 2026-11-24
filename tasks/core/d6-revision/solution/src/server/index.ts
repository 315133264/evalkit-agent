import express from "express";
import path from "node:path";
import { randomUUID } from "node:crypto";

import { db } from "./db.js";

type RoomRow = { id: string; name: string; capacity: number };
type BookingRow = {
  id: string;
  room_id: string;
  title: string;
  date: string;
  start_time: string;
  end_time: string;
  attendees: number;
};

const app = express();
app.use(express.json());

function isDate(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return false;
  }
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

function isTime(value: unknown): value is string {
  return typeof value === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(value);
}

function addDays(date: string, days: number): string {
  const value = new Date(`${date}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

function toBooking(row: BookingRow) {
  return {
    id: row.id,
    roomId: row.room_id,
    title: row.title,
    date: row.date,
    startTime: row.start_time,
    endTime: row.end_time,
    attendees: row.attendees
  };
}

app.get("/api/health", (_req, res) => {
  res.json({ ok: true });
});

app.get("/api/rooms", (_req, res) => {
  const rooms = db.prepare("SELECT id, name, capacity FROM rooms ORDER BY id").all() as RoomRow[];
  res.json(rooms);
});

app.get("/api/bookings", (req, res) => {
  const weekStart = req.query.weekStart;
  const capacityRaw = req.query.capacity;
  if (weekStart !== undefined) {
    if (!isDate(weekStart)) {
      res.status(400).json({ error: "weekStart must be YYYY-MM-DD" });
      return;
    }
    const capacity = capacityRaw === undefined ? null : Number(capacityRaw);
    if (capacity !== null && ![4, 8, 12].includes(capacity)) {
      res.status(400).json({ error: "capacity must be 4, 8 or 12" });
      return;
    }
    const end = addDays(weekStart, 6);
    let sql =
      "SELECT bookings.* FROM bookings JOIN rooms ON rooms.id = bookings.room_id WHERE bookings.date BETWEEN ? AND ?";
    const params: unknown[] = [weekStart, end];
    if (capacity !== null) {
      sql += " AND rooms.capacity = ?";
      params.push(capacity);
    }
    sql += " ORDER BY bookings.date, bookings.start_time, bookings.end_time";
    const rows = db.prepare(sql).all(...params) as BookingRow[];
    res.json(rows.map(toBooking));
    return;
  }

  const date = req.query.date;
  if (!isDate(date)) {
    res.status(400).json({ error: "date must be YYYY-MM-DD" });
    return;
  }
  const rows = db
    .prepare("SELECT * FROM bookings WHERE date = ? ORDER BY start_time, end_time")
    .all(date) as BookingRow[];
  res.json(rows.map(toBooking));
});

app.post("/api/bookings", (req, res) => {
  const body = (req.body ?? {}) as Record<string, unknown>;
  const title = typeof body.title === "string" ? body.title.trim() : "";
  const roomId = typeof body.roomId === "string" ? body.roomId : "";
  const date = body.date;
  const startTime = body.startTime;
  const endTime = body.endTime;
  const attendees = body.attendees;

  if (!title) {
    res.status(400).json({ error: "标题不能为空" });
    return;
  }
  if (!isDate(date)) {
    res.status(400).json({ error: "日期格式不正确" });
    return;
  }
  if (!isTime(startTime) || !isTime(endTime)) {
    res.status(400).json({ error: "时间格式不正确" });
    return;
  }
  if (endTime <= startTime) {
    res.status(400).json({ error: "结束时间必须晚于开始时间" });
    return;
  }

  const room = db.prepare("SELECT id, name, capacity FROM rooms WHERE id = ?").get(roomId) as
    | RoomRow
    | undefined;
  if (!room) {
    res.status(400).json({ error: "会议室不存在" });
    return;
  }
  if (!Number.isInteger(attendees) || (attendees as number) <= 0) {
    res.status(400).json({ error: "参会人数必须是正整数" });
    return;
  }
  if ((attendees as number) > room.capacity) {
    res.status(400).json({ error: `参会人数不能超过 ${room.name} 的容量 ${room.capacity}` });
    return;
  }

  const conflict = db
    .prepare(
      "SELECT id FROM bookings WHERE room_id = ? AND date = ? AND start_time < ? AND end_time > ? LIMIT 1"
    )
    .get(roomId, date, endTime, startTime);
  if (conflict) {
    res.status(409).json({ error: "该会议室在所选时段已被预约" });
    return;
  }

  const booking = {
    id: randomUUID(),
    roomId,
    title,
    date,
    startTime,
    endTime,
    attendees: attendees as number
  };

  db.prepare(
    "INSERT INTO bookings (id, room_id, title, date, start_time, end_time, attendees, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
  ).run(
    booking.id,
    booking.roomId,
    booking.title,
    booking.date,
    booking.startTime,
    booking.endTime,
    booking.attendees,
    new Date().toISOString()
  );

  res.status(201).json(booking);
});

app.put("/api/bookings/:id", (req, res) => {
  const id = String(req.params.id);
  const existing = db.prepare("SELECT * FROM bookings WHERE id = ?").get(id) as
    | BookingRow
    | undefined;
  if (!existing) {
    res.status(404).json({ error: "预约不存在" });
    return;
  }

  const body = (req.body ?? {}) as Record<string, unknown>;
  const title = typeof body.title === "string" ? body.title.trim() : "";
  const roomId = typeof body.roomId === "string" ? body.roomId : "";
  const date = body.date;
  const startTime = body.startTime;
  const endTime = body.endTime;
  const attendees = body.attendees;

  if (!title) {
    res.status(400).json({ error: "标题不能为空" });
    return;
  }
  if (!isDate(date)) {
    res.status(400).json({ error: "日期格式不正确" });
    return;
  }
  if (!isTime(startTime) || !isTime(endTime)) {
    res.status(400).json({ error: "时间格式不正确" });
    return;
  }
  if (endTime <= startTime) {
    res.status(400).json({ error: "结束时间必须晚于开始时间" });
    return;
  }
  const room = db.prepare("SELECT id, name, capacity FROM rooms WHERE id = ?").get(roomId) as
    | RoomRow
    | undefined;
  if (!room) {
    res.status(400).json({ error: "会议室不存在" });
    return;
  }
  if (!Number.isInteger(attendees) || (attendees as number) <= 0) {
    res.status(400).json({ error: "参会人数必须是正整数" });
    return;
  }
  if ((attendees as number) > room.capacity) {
    res.status(400).json({ error: `参会人数不能超过 ${room.name} 的容量 ${room.capacity}` });
    return;
  }

  const conflict = db
    .prepare(
      "SELECT id FROM bookings WHERE room_id = ? AND date = ? AND start_time < ? AND end_time > ? AND id <> ? LIMIT 1"
    )
    .get(roomId, date, endTime, startTime, id);
  if (conflict) {
    res.status(409).json({ error: "该会议室在所选时段已被预约" });
    return;
  }

  db.prepare(
    "UPDATE bookings SET room_id = ?, title = ?, date = ?, start_time = ?, end_time = ?, attendees = ? WHERE id = ?"
  ).run(roomId, title, date, startTime, endTime, attendees as number, id);

  res.json({
    id,
    roomId,
    title,
    date,
    startTime,
    endTime,
    attendees: attendees as number
  });
});

const clientDir = path.join(process.cwd(), "dist");
app.use(express.static(clientDir));
app.use((req, res, next) => {
  if (req.method !== "GET" || req.path.startsWith("/api")) {
    next();
    return;
  }
  res.sendFile(path.join(clientDir, "index.html"), (error) => {
    if (error) {
      next(error);
    }
  });
});

const port = Number(process.env.PORT ?? 4310);
app.listen(port, "127.0.0.1", () => {
  console.log(`xiaohui booking server listening on http://127.0.0.1:${port}`);
});
