import assert from "node:assert/strict";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";

const port = 46000 + Math.floor(Math.random() * 10000);
const tempDir = mkdtempSync(path.join(tmpdir(), "xiaohui-d6-test-"));
const base = `http://127.0.0.1:${port}`;
let child: ChildProcess | undefined;

type Booking = { id: string; title: string; roomId: string; date: string };

async function api<T>(pathname: string, options: RequestInit = {}): Promise<{ status: number; body: T }> {
  const response = await fetch(`${base}${pathname}`, {
    ...options,
    headers: { "content-type": "application/json", ...(options.headers ?? {}) }
  });
  return { status: response.status, body: (await response.json().catch(() => ({}))) as T };
}

async function create(payload: Record<string, unknown>) {
  return api<Booking>("/api/bookings", { method: "POST", body: JSON.stringify(payload) });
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

test("week view returns only the current week", async () => {
  await create({ title: "本周 A", roomId: "R1", date: "2026-11-16", startTime: "10:00", endTime: "11:00", attendees: 2 });
  await create({ title: "本周 B", roomId: "R2", date: "2026-11-17", startTime: "10:00", endTime: "11:00", attendees: 2 });
  await create({ title: "下周 C", roomId: "R3", date: "2026-11-23", startTime: "10:00", endTime: "11:00", attendees: 2 });
  const result = await api<Booking[]>("/api/bookings?weekStart=2026-11-16");
  assert.equal(result.status, 200);
  assert.deepEqual(result.body.map((item) => item.title), ["本周 A", "本周 B"]);
});

test("next week view", async () => {
  const result = await api<Booking[]>("/api/bookings?weekStart=2026-11-23");
  assert.deepEqual(result.body.map((item) => item.title), ["下周 C"]);
});

test("capacity filter", async () => {
  const result = await api<Booking[]>("/api/bookings?weekStart=2026-11-16&capacity=8");
  assert.deepEqual(result.body.map((item) => item.title), ["本周 B"]);
});
