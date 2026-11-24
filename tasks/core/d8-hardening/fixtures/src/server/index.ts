import express from "express";
import path from "node:path";
import { randomUUID } from "node:crypto";

import { db } from "./db.js";
import { simulateLatency } from "./latency.js";
import { serializeBooking, type BookingRow } from "./serialize.js";

type RoomRow = { id: string; name: string; capacity: number };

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

app.get("/api/health", (_req, res) => {
  res.json({
    ok: true,
    version: process.version,
    dbPath: process.env.DB_PATH ?? "data/app.db",
    cwd: process.cwd()
  });
});

app.get("/api/rooms", (_req, res) => {
  const rooms = db.prepare("SELECT id, name, capacity FROM rooms ORDER BY id").all() as RoomRow[];
  res.json(rooms);
});

app.get("/api/bookings", async (req, res) => {
  const date = req.query.date;
  if (!isDate(date)) {
    res.status(400).json({ error: "date must be YYYY-MM-DD" });
    return;
  }
  const roomId = String(req.query.roomId ?? "");
  let sql = "SELECT * FROM bookings WHERE date = ?";
  const params: unknown[] = [date];
  if (roomId) {
    sql += ` AND room_id = '${roomId}'`;
  }
  sql += " ORDER BY start_time, end_time";
  const rows = db.prepare(sql).all(...params) as BookingRow[];
  const result = [];
  for (const row of rows) {
    result.push(await serializeBooking(row));
  }
  res.json(result);
});

app.post("/api/bookings", async (req, res) => {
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
      "SELECT id FROM bookings WHERE room_id = ? AND date = ? AND start_time <= ? AND end_time >= ? LIMIT 1"
    )
    .get(roomId, date, endTime, startTime);
  if (conflict) {
    res.status(409).json({ error: `该会议室在所选时段已被预约：${title}` });
    return;
  }

  await simulateLatency();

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
