import { db } from "./db.js";
import type { Room } from "../shared/types.js";

type RoomRow = { id: string; name: string; capacity: number };

export function listRooms(): Room[] {
  return db.prepare("SELECT id, name, capacity FROM rooms ORDER BY id").all() as RoomRow[];
}

export function getRoom(id: string): RoomRow | undefined {
  return db.prepare("SELECT id, name, capacity FROM rooms WHERE id = ?").get(id) as
    | RoomRow
    | undefined;
}

export function renameRoom(id: string, name: string): RoomRow | null {
  const room = getRoom(id);
  if (!room) {
    return null;
  }
  db.prepare("UPDATE rooms SET name = ? WHERE id = ?").run(name, id);
  return { ...room, name };
}
