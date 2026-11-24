import assert from "node:assert/strict";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";

const port = 24000 + Math.floor(Math.random() * 10000);
const tempDir = mkdtempSync(path.join(tmpdir(), "xiaohui-d8-test-"));
const base = `http://127.0.0.1:${port}`;
let child: ChildProcess | undefined;

async function waitForServer(): Promise<void> {
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`${base}/api/rooms`);
      if (response.ok) {
        return;
      }
    } catch {
      // server is still starting
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("server did not start");
}

test("normal create/list flow", async (t) => {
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

  const rooms = (await (await fetch(`${base}/api/rooms`)).json()) as Array<{ name: string }>;
  assert.equal(rooms.length, 3);

  const create = await fetch(`${base}/api/bookings`, {
    method: "POST",
    headers: { "content-type": "application/json" },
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

  const list = (await (await fetch(`${base}/api/bookings?date=2026-11-18`)).json()) as Array<{
    title: string;
  }>;
  assert.ok(list.some((booking) => booking.title === "测试预约"));
});
