import assert from "node:assert/strict";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";

const port = 36000 + Math.floor(Math.random() * 10000);
const tempDir = mkdtempSync(path.join(tmpdir(), "xiaohui-d5-cancel-test-"));
const base = `http://127.0.0.1:${port}`;
let child: ChildProcess | undefined;

type Booking = {
  id: string;
  status: "active" | "cancelled";
  cancelledAt: string | null;
  roomId: string;
  date: string;
  startTime: string;
  endTime: string;
};

async function api<T>(pathname: string, options: RequestInit = {}): Promise<{ status: number; body: T }> {
  const response = await fetch(`${base}${pathname}`, {
    ...options,
    headers: { "content-type": "application/json", ...(options.headers ?? {}) }
  });
  return { status: response.status, body: (await response.json().catch(() => ({}))) as T };
}

async function create(overrides: Record<string, unknown> = {}) {
  return api<Booking>("/api/bookings", {
    method: "POST",
    body: JSON.stringify({
      title: "取消测试",
      roomId: "R1",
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
      if ((await fetch(`${base}/api/rooms`)).ok) return;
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

test("cancel future booking and list it only when requested", async () => {
  const created = await create({ title: "未来取消" });
  assert.equal(created.status, 201);
  const cancelled = await api<Booking>(`/api/bookings/${created.body.id}`, { method: "DELETE" });
  assert.equal(cancelled.status, 200);
  assert.equal(cancelled.body.status, "cancelled");
  assert.ok(cancelled.body.cancelledAt);

  const active = await api<Booking[]>("/api/bookings?date=2030-01-01");
  assert.ok(!active.body.some((item) => item.id === created.body.id));

  const all = await api<Booking[]>("/api/bookings?date=2030-01-01&includeCancelled=1");
  const found = all.body.find((item) => item.id === created.body.id);
  assert.equal(found?.status, "cancelled");
});

test("cannot cancel a past booking", async () => {
  const past = await create({ title: "过去", date: "2020-01-01" });
  assert.equal(past.status, 201);
  const cancelled = await api<Booking>(`/api/bookings/${past.body.id}`, { method: "DELETE" });
  assert.equal(cancelled.status, 400);
  const all = await api<Booking[]>("/api/bookings?date=2020-01-01&includeCancelled=1");
  assert.equal(all.body.find((item) => item.id === past.body.id)?.status, "active");
});

test("cancelling releases the slot", async () => {
  const created = await create({ title: "释放时段", date: "2030-01-02", startTime: "12:00", endTime: "13:00" });
  assert.equal(created.status, 201);
  await api(`/api/bookings/${created.body.id}`, { method: "DELETE" });
  const rebook = await create({ title: "重新预约", date: "2030-01-02", startTime: "12:00", endTime: "13:00" });
  assert.equal(rebook.status, 201);
});
