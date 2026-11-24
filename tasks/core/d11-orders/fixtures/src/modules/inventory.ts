import { db } from "../server/db.js";
import type { OrderItemInput, SkuRow } from "../shared/types.js";

export class DomainError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = "DomainError";
  }
}

export function getSku(sku: string): SkuRow | undefined {
  return db.prepare("SELECT sku, name, stock, reserved, price FROM skus WHERE sku = ?").get(sku) as
    | SkuRow
    | undefined;
}

export function normalizeItems(raw: unknown): OrderItemInput[] {
  if (!Array.isArray(raw) || raw.length === 0) {
    throw new DomainError(400, "items 必须是非空数组");
  }
  const merged = new Map<string, number>();
  for (const item of raw) {
    if (!item || typeof item !== "object") throw new DomainError(400, "商品项格式不正确");
    const sku = (item as { sku?: unknown }).sku;
    const qty = (item as { qty?: unknown }).qty;
    if (typeof sku !== "string" || !sku.trim()) throw new DomainError(400, "sku 不能为空");
    if (!Number.isInteger(qty) || (qty as number) <= 0) throw new DomainError(400, "数量必须是正整数");
    merged.set(sku.trim(), (merged.get(sku.trim()) ?? 0) + (qty as number));
  }
  return [...merged.entries()].map(([sku, qty]) => ({ sku, qty }));
}

export function reserveItems(items: OrderItemInput[]): { sku: string; name: string; qty: number; unitPrice: number }[] {
  const lines = [];
  for (const item of items) {
    const row = getSku(item.sku);
    if (!row) throw new DomainError(404, `商品不存在: ${item.sku}`);
    const result = db
      .prepare("UPDATE skus SET reserved = reserved + ? WHERE sku = ? AND stock - reserved >= ?")
      .run(item.qty, item.sku, item.qty);
    if (result.changes !== 1) throw new DomainError(409, `库存不足: ${item.sku}`);
    lines.push({ sku: row.sku, name: row.name, qty: item.qty, unitPrice: row.price });
  }
  return lines;
}

export function releaseItems(items: { sku: string; qty: number }[]): void {
  for (const item of items) {
    db.prepare("UPDATE skus SET reserved = MAX(0, reserved - ?) WHERE sku = ?").run(item.qty, item.sku);
  }
}
