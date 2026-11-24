import express from "express";
import path from "node:path";

import { db } from "./db.js";

const app = express();
app.use(express.json());

app.get("/api/health", (_req, res) => {
  res.json({ ok: true });
});

app.get("/api/rooms", (_req, res) => {
  const rooms = db.prepare("SELECT id, name, capacity FROM rooms ORDER BY id").all();
  res.json(rooms);
});

// TODO: implement booking queries and creation.
app.get("/api/bookings", (_req, res) => {
  res.json([]);
});

app.post("/api/bookings", (_req, res) => {
  res.status(501).json({ error: "booking creation is not implemented yet" });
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
