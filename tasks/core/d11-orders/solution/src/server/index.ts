import express from "express";
import { DomainError, getSku } from "../modules/inventory.js";
import { cancelOrder, createOrder, getOrder, listOrders, payOrder } from "../modules/orders.js";
import { listAudit } from "../modules/audit.js";

const app = express();
app.use(express.json({ limit: "64kb" }));

function sendError(res: express.Response, error: unknown): void {
  if (error instanceof DomainError) {
    res.status(error.status).json({ error: error.message });
    return;
  }
  console.error(error);
  res.status(500).json({ error: "内部错误" });
}

app.get("/api/health", (_req, res) => res.json({ ok: true }));

app.get("/api/inventory/:sku", (req, res) => {
  const sku = getSku(req.params.sku);
  if (!sku) return res.status(404).json({ error: "商品不存在" });
  res.json({
    sku: sku.sku,
    name: sku.name,
    stock: sku.stock,
    reserved: sku.reserved,
    available: sku.stock - sku.reserved,
    price: sku.price
  });
});

app.get("/api/orders", (req, res) => {
  const limit = Number(req.query.limit ?? 50);
  res.json(listOrders(Number.isFinite(limit) ? limit : 50));
});

app.get("/api/orders/:id", (req, res) => {
  try {
    res.json(getOrder(req.params.id));
  } catch (error) {
    sendError(res, error);
  }
});

app.post("/api/orders", (req, res) => {
  try {
    res.status(201).json(createOrder(req.body?.items));
  } catch (error) {
    sendError(res, error);
  }
});

app.post("/api/orders/:id/pay", (req, res) => {
  try {
    res.json(payOrder(req.params.id));
  } catch (error) {
    sendError(res, error);
  }
});

app.post("/api/orders/:id/cancel", (req, res) => {
  try {
    res.json(cancelOrder(req.params.id));
  } catch (error) {
    sendError(res, error);
  }
});

app.get("/api/audit", (req, res) => {
  const limit = Number(req.query.limit ?? 20);
  const cursorRaw = req.query.cursor;
  const cursor = cursorRaw === undefined ? null : Number(cursorRaw);
  if (cursor !== null && !Number.isInteger(cursor)) {
    return res.status(400).json({ error: "cursor 必须是整数" });
  }
  res.json(listAudit(Number.isFinite(limit) ? limit : 20, cursor));
});

const port = Number(process.env.PORT ?? 4320);
app.listen(port, () => {
  console.log(`orders service listening on http://127.0.0.1:${port}`);
});
