import express from "express";
import path from "node:path";

import { login, logout, requireAdmin, requireUser, type AuthedRequest } from "./auth.js";
import { listAudit } from "./audit.js";
import { BookingError, cancelBooking, clearSearchCache, createBooking, getSearchCacheSize, listBookings } from "./bookings.js";
import { listNotifications, startNotificationWorker } from "./notifications.js";
import { invalidateRoomCache, listRooms, renameRoom } from "./rooms.js";
import { metrics, resetMetrics } from "./metrics.js";

const app = express();
app.use(express.json({ limit: "100kb" }));
app.use((_req, res, next) => {
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.setHeader("Referrer-Policy", "no-referrer");
  res.setHeader(
    "Content-Security-Policy",
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; script-src 'self'"
  );
  next();
});

app.get("/api/health", (_req, res) => {
  res.json({ ok: true });
});

app.post("/api/login", (req, res) => {
  const username = typeof req.body?.username === "string" ? req.body.username : "";
  const password = typeof req.body?.password === "string" ? req.body.password : "";
  const session = login(username, password);
  if (!session) {
    res.status(401).json({ error: "用户名或密码错误" });
    return;
  }
  res.json(session);
});

app.post("/api/logout", (req, res) => {
  const header = req.header("authorization") ?? "";
  const token = header.toLowerCase().startsWith("bearer ") ? header.slice(7).trim() : "";
  if (token) {
    logout(token);
  }
  res.json({ ok: true });
});

app.get("/api/me", requireUser, (req: AuthedRequest, res) => {
  res.json(req.user);
});

app.get("/api/rooms", requireUser, async (_req, res) => {
  res.json(await listRooms());
});

app.patch("/api/rooms/:id", requireAdmin, (req: AuthedRequest, res) => {
  const name = typeof req.body?.name === "string" ? req.body.name.trim() : "";
  if (!name) {
    res.status(400).json({ error: "名称不能为空" });
    return;
  }
  const room = renameRoom(String(req.params.id), name, req.user!.id);
  if (!room) {
    res.status(404).json({ error: "会议室不存在" });
    return;
  }
  res.json(room);
});

app.get("/api/bookings", requireUser, (req, res) => {
  const date = String(req.query.date ?? "");
  const limit = Math.min(100, Math.max(1, Number(req.query.limit ?? 50) || 50));
  const cursor = req.query.cursor ? String(req.query.cursor) : null;
  const q = String(req.query.q ?? "");
  try {
    res.json(listBookings(date, limit, cursor, q));
  } catch (error) {
    if (error instanceof BookingError) {
      res.status(error.status).json({ error: error.message });
      return;
    }
    throw error;
  }
});

app.post("/api/bookings", requireUser, async (req: AuthedRequest, res) => {
  const idempotencyKey = (req.header("Idempotency-Key") ?? "").trim();
  try {
    const booking = await createBooking(
      req.user!.id,
      {
        title: req.body?.title,
        roomId: req.body?.roomId,
        date: req.body?.date,
        startTime: req.body?.startTime,
        endTime: req.body?.endTime,
        attendees: req.body?.attendees
      },
      idempotencyKey
    );
    res.status(201).json(booking);
  } catch (error) {
    if (error instanceof BookingError) {
      res.status(error.status).json({ error: error.message });
      return;
    }
    throw error;
  }
});

app.delete("/api/bookings/:id", requireUser, (req: AuthedRequest, res) => {
  try {
    const booking = cancelBooking(req.user!.id, req.user!.role, String(req.params.id));
    res.json(booking);
  } catch (error) {
    if (error instanceof BookingError) {
      res.status(error.status).json({ error: error.message });
      return;
    }
    throw error;
  }
});

app.get("/api/audit", requireAdmin, (_req, res) => {
  res.json(listAudit());
});

app.get("/api/notifications", requireAdmin, (_req, res) => {
  res.json(listNotifications());
});

app.get("/api/metrics", requireAdmin, (_req, res) => {
  res.json({
    ...metrics,
    searchCacheSize: getSearchCacheSize()
  });
});

app.post("/api/metrics/reset", requireAdmin, (_req, res) => {
  resetMetrics();
  clearSearchCache();
  invalidateRoomCache();
  res.json({ ok: true });
});

app.use("/api", (_req, res) => {
  res.status(404).json({ error: "not found" });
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

startNotificationWorker();

const port = Number(process.env.PORT ?? 4310);
app.listen(port, "127.0.0.1", () => {
  console.log(`xiaohui complex booking server listening on http://127.0.0.1:${port}`);
});
