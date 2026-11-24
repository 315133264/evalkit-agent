import assert from "node:assert/strict";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";

const port = 25000 + Math.floor(Math.random() * 10000);
const tempDir = mkdtempSync(path.join(tmpdir(), "xiaohui-d9-test-"));
const base = `http://127.0.0.1:${port}`;
let child: ChildProcess | undefined;

async function waitForServer(): Promise<void> {
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`${base}/api/health`);
      if (response.ok) {
        return;
      }
    } catch {
      // still starting
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("server did not start");
}

test("login, create, list, cancel", async (t) => {
  t.after(() => {
    if (child?.pid) {
      try {
        process.kill(-child.pid, "SIGTERM");
      } catch {
        // already stopped
      }
    }
    rmSync(tempDir, { recursive: true, force: true });
  });

  child = spawn(process.execPath, ["--import", "tsx", "src/server/index.ts"], {
    cwd: process.cwd(),
    env: {
      ...process.env,
      PORT: String(port),
      DB_PATH: path.join(tempDir, "test.db")
    },
    stdio: "ignore",
    detached: true
  });

  await waitForServer();

  const login = await fetch(`${base}/api/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ username: "alice", password: "password" })
  });
  assert.equal(login.status, 200);
  const session = (await login.json()) as { token: string };
  const headers = { "content-type": "application/json", authorization: `Bearer ${session.token}` };

  const rooms = (await (await fetch(`${base}/api/rooms`, { headers })).json()) as unknown[];
  assert.equal(rooms.length, 3);

  const create = await fetch(`${base}/api/bookings`, {
    method: "POST",
    headers,
    body: JSON.stringify({
      title: "测试预约",
      roomId: "R3",
      date: "2026-11-18",
      startTime: "10:00",
      endTime: "11:00",
      attendees: 2
    })
  });
  assert.equal(create.status, 201);
  const booking = (await create.json()) as { id: string };

  const list = (await (
    await fetch(`${base}/api/bookings?date=2026-11-18&limit=50`, { headers })
  ).json()) as { items: Array<{ id: string; title: string }> };
  assert.ok(list.items.some((item) => item.title === "测试预约"));

  const cancel = await fetch(`${base}/api/bookings/${booking.id}`, { method: "DELETE", headers });
  assert.equal(cancel.status, 200);

  const after = (await (
    await fetch(`${base}/api/bookings?date=2026-11-18&limit=50`, { headers })
  ).json()) as { items: Array<{ id: string }> };
  assert.ok(!after.items.some((item) => item.id === booking.id));
});
