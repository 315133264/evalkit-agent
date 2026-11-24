import Database from "better-sqlite3";
import fs from "node:fs";
import path from "node:path";

const dbPath = process.env.DB_PATH ?? path.join(process.cwd(), "data", "app.db");
fs.mkdirSync(path.dirname(dbPath), { recursive: true });

export const db = new Database(dbPath);
db.pragma("journal_mode = WAL");

db.exec(`
  CREATE TABLE IF NOT EXISTS rooms (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    capacity INTEGER NOT NULL
  );

  CREATE TABLE IF NOT EXISTS bookings (
    id TEXT PRIMARY KEY,
    room_id TEXT NOT NULL,
    title TEXT NOT NULL,
    date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    attendees INTEGER NOT NULL,
    created_at TEXT NOT NULL
  );

  CREATE UNIQUE INDEX IF NOT EXISTS bookings_slot_unique
    ON bookings(room_id, date, start_time, end_time);

  CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL,
    created_at TEXT NOT NULL
  );
`);

const rooms = [
  { id: "R1", name: "青竹", capacity: 4 },
  { id: "R2", name: "白榆", capacity: 8 },
  { id: "R3", name: "星海", capacity: 12 }
];

const insertRoom = db.prepare(
  "INSERT OR IGNORE INTO rooms (id, name, capacity) VALUES (@id, @name, @capacity)"
);
for (const room of rooms) {
  insertRoom.run(room);
}
