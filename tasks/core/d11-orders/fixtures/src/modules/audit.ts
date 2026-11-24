import { db } from "../server/db.js";

export function appendAudit(_type: string, _orderId: string | null, _payload: Record<string, unknown>): void {
  // baseline does not persist audit events
}

export function emitOutbox(_topic: string, _payload: Record<string, unknown>): void {
  // baseline does not persist outbox events
}

export function listAudit(_limit: number, _cursor: number | null): { events: unknown[]; nextCursor: number | null } {
  return { events: [], nextCursor: null };
}
