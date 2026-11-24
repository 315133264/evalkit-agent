import express from "express";
import { createEvent, getBatch, getMetrics, importRows, listEvents, searchEvents } from "../modules/events.js";

const app = express();
app.use(express.json({ limit: "32mb" }));

function fail(res: express.Response, error: unknown) {
  const status = typeof (error as { status?: unknown }).status === "number" ? (error as { status: number }).status : 500;
  res.status(status).json({ error: error instanceof Error ? error.message : "内部错误" });
}

app.get("/api/health", (_req, res) => res.json({ ok: true }));

app.post("/api/events", (req, res) => {
  try { res.status(201).json(createEvent(req.body)); } catch (error) { fail(res, error); }
});

app.post("/api/import", (req, res) => {
  const key = typeof req.body?.idempotencyKey === "string" ? req.body.idempotencyKey : null;
  try { res.status(201).json(importRows(req.body?.rows, key)); } catch (error) { fail(res, error); }
});

app.get("/api/import/:key", (req, res) => {
  const batch = getBatch(req.params.key);
  if (!batch) return res.status(404).json({ error: "批次不存在" });
  res.json(batch);
});

app.get("/api/events", (req, res) => {
  const limit = Number(req.query.limit ?? 100);
  const cursorRaw = req.query.cursor;
  const cursor = cursorRaw === undefined ? null : Number(cursorRaw);
  if (cursor !== null && !Number.isInteger(cursor)) return res.status(400).json({ error: "cursor 必须是整数" });
  res.json(listEvents(Number.isFinite(limit) ? limit : 100, cursor));
});

app.get("/api/search", (req, res) => {
  const type = typeof req.query.type === "string" ? req.query.type : "";
  if (!type) return res.status(400).json({ error: "type 不能为空" });
  const limit = Number(req.query.limit ?? 100);
  res.json(searchEvents(type, Number.isFinite(limit) ? limit : 100));
});

app.get("/api/metrics", (_req, res) => res.json(getMetrics()));

const port = Number(process.env.PORT ?? 4330);
app.listen(port, () => console.log(`events service listening on http://127.0.0.1:${port}`));
