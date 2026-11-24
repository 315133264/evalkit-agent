import { db } from "./db.js";
import { recordAudit } from "./audit.js";
import { metrics } from "./metrics.js";
import type { Room } from "../shared/types.js";

type RoomRow = { id: string; name: string; capacity: number };

export function listRooms(): Room[] {
  metrics.dbQueries += 1;
  return db.prepare("SELECT id, name, capacity FROM rooms ORDER BY id").all() as RoomRow[];
}

export function getRoom(id: string): RoomRow | undefined {
  return db.prepare("SELECT id, name, capacity FROM rooms WHERE id = ?").get(id) as
    | RoomRow
    | undefined;
}

export function renameRoom(id: string, name: string, actorId: string): RoomRow | null {
  const run = db.transaction(() => {
    const room = getRoom(id);
    if (!room) {
      return null;
    }
    db.prepare("UPDATE rooms SET name = ? WHERE id = ?").run(name, id);
    db.prepare("UPDATE bookings SET room_name = ? WHERE room_id = ?").run(name, id);
    recordAudit({
      action: "room.renamed",
      actorId,
      roomId: id,
      detail: `${room.name} -> ${name}`
    });
    return { ...room, name };
  });
  return run();
}
