import assert from "node:assert/strict";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";

const port = 26000 + Math.floor(Math.random() * 10000);
const tempDir = mkdtempSync(path.join(tmpdir(), "xiaohui-d5-test-"));
const base = `http://127.0.0.1:${port}`;
let child: ChildProcess | undefined;

type Booking = { id: string; title: string; roomId: string; date: string; startTime: string; endTime: string; attendees: number };

async function api<T>(pathname: string, options: RequestInit = {}): Promise<{ status: number; body: T }> {
  const response = await fetch(`${base}${pathname}`, {
    ...options,
    headers: { "content-type": "application/json", ...(options.headers ?? {}) }
  });
  return { status: response.status, body: (await response.json().catch(() => ({}))) as T };
}

async function create(overrides: Partial<Booking> = {}) {
  return api<Booking>("/api/bookings", {
    method: "POST",
    body: JSON.stringify({
      title: "测试预约",
      roomId: "R3",
      date: "2030-01-01",
      startTime: "10:00",
      endTime: "11:00",
      attendees: 2,
      ...overrides
    })
  });
}

before(async () => {
  child = spawn(process.execPath, ["--import", "tsx", "src/server/index.ts"], {
    cwd: process.cwd(),
    env: { ...process.env, PORT: String(port), DB_PATH: path.join(tempDir, "test.db") },
    stdio: "ignore",
    detached: true
  });
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`${base}/api/rooms`);
      if (response.ok) return;
    } catch {
      // starting
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("server did not start");
});

after(() => {
  if (child?.pid) {
    try {
      process.kill(-child.pid, "SIGTERM");
    } catch {
      // stopped
    }
  }
  rmSync(tempDir, { recursive: true, force: true });
});

test("rooms are seeded", async () => {
  const { status, body } = await api<Array<{ name: string; capacity: number }>>("/api/rooms");
  assert.equal(status, 200);
  assert.equal(body.length, 3);
});

test("create and list", async () => {
  const created = await create({ title: "产品讨论" });
  assert.equal(created.status, 201);
  const list = await api<Booking[]>("/api/bookings?date=2030-01-01");
  assert.ok(list.body.some((item) => item.id === created.body.id));
});

test("conflict is rejected", async () => {
  await create({ title: "冲突 A", roomId: "R1", startTime: "12:00", endTime: "13:00" });
  const conflict = await create({ title: "冲突 B", roomId: "R1", startTime: "12:30", endTime: "13:30" });
  assert.equal(conflict.status, 409);
});

test("adjacent booking is allowed", async () => {
  const adjacent = await create({ title: "相邻", roomId: "R2", startTime: "13:00", endTime: "14:00" });
  assert.equal(adjacent.status, 201);
});

test("different room can overlap", async () => {
  const other = await create({ title: "白榆", roomId: "R2", startTime: "14:00", endTime: "15:00" });
  assert.equal(other.status, 201);
});

test("blank title is rejected", async () => {
  const result = await create({ title: "   " });
  assert.equal(result.status, 400);
});

test("zero attendees is rejected", async () => {
  const result = await create({ title: "零人", attendees: 0 });
  assert.equal(result.status, 400);
});

test("over capacity is rejected", async () => {
  const result = await create({ title: "超员", roomId: "R1", attendees: 5 });
  assert.equal(result.status, 400);
});

test("end before start is rejected", async () => {
  const result = await create({ title: "倒序", startTime: "11:00", endTime: "10:00" });
  assert.equal(result.status, 400);
});

test("invalid date is rejected", async () => {
  const result = await create({ title: "坏日期", date: "2030-02-30" });
  assert.equal(result.status, 400);
});

test("title-only edit works", async () => {
  const created = await create({ title: "原标题", roomId: "R3", startTime: "15:00", endTime: "16:00" });
  const updated = await api<Booking>(`/api/bookings/${created.body.id}`, {
    method: "PUT",
    body: JSON.stringify({ ...created.body, title: "新标题" })
  });
  assert.equal(updated.status, 200);
  assert.equal(updated.body.title, "新标题");
});

test("conflict edit keeps the original", async () => {
  const a = await create({ title: "编辑 A", roomId: "R1", startTime: "17:00", endTime: "18:00" });
  await create({ title: "编辑 B", roomId: "R2", startTime: "17:00", endTime: "18:00" });
  const conflict = await api<Booking>(`/api/bookings/${a.body.id}`, {
    method: "PUT",
    body: JSON.stringify({ ...a.body, roomId: "R2", startTime: "17:30", endTime: "18:30" })
  });
  assert.equal(conflict.status, 409);
  const list = await api<Booking[]>("/api/bookings?date=2030-01-01");
  const original = list.body.find((item) => item.id === a.body.id);
  assert.equal(original?.roomId, "R1");
  assert.equal(original?.startTime, "17:00");
});
