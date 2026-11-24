import Database from "better-sqlite3";
import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";

const dbPath = process.env.DB_PATH ?? path.join(process.cwd(), "data", "app.db");
fs.mkdirSync(path.dirname(dbPath), { recursive: true });

export const db = new Database(dbPath);
db.pragma("journal_mode = WAL");
db.pragma("busy_timeout = 5000");

export function getCacheVersion(key: string): number {
  const row = db.prepare("SELECT version FROM cache_meta WHERE key = ?").get(key) as
    | { version: number }
    | undefined;
  return row?.version ?? 0;
}

export function bumpCacheVersion(key: string): void {
  db.prepare("UPDATE cache_meta SET version = version + 1 WHERE key = ?").run(key);
}

export function hashPassword(password: string): string {
  return createHash("sha256").update(`xiaohui:${password}`).digest("hex");
}

db.exec(`
  CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    created_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS rooms (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    capacity INTEGER NOT NULL
  );

  CREATE TABLE IF NOT EXISTS bookings (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    room_id TEXT NOT NULL,
    room_name TEXT NOT NULL,
    title TEXT NOT NULL,
    date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    attendees INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    booking_id TEXT,
    room_id TEXT,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS notification_outbox (
    id TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL,
    event TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    sent_at TEXT
  );

  CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL,
    created_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS cache_meta (
    key TEXT PRIMARY KEY,
    version INTEGER NOT NULL
  );
`);

db.prepare("INSERT OR IGNORE INTO cache_meta (key, version) VALUES ('rooms', 0)").run();
db.prepare("INSERT OR IGNORE INTO cache_meta (key, version) VALUES ('search', 0)").run();

const seedUsers = [
  { id: "U1", username: "alice", password: "password", role: "user" },
  { id: "U2", username: "bob", password: "password", role: "user" },
  { id: "U3", username: "admin", password: "password", role: "admin" }
];

const insertUser = db.prepare(
  "INSERT OR IGNORE INTO users (id, username, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)"
);
for (const user of seedUsers) {
  insertUser.run(user.id, user.username, hashPassword(user.password), user.role, new Date().toISOString());
}

const seedRooms = [
  { id: "R1", name: "青竹", capacity: 4 },
  { id: "R2", name: "白榆", capacity: 8 },
  { id: "R3", name: "星海", capacity: 12 }
];
const insertRoom = db.prepare(
  "INSERT OR IGNORE INTO rooms (id, name, capacity) VALUES (?, ?, ?)"
);
for (const room of seedRooms) {
  insertRoom.run(room.id, room.name, room.capacity);
}
