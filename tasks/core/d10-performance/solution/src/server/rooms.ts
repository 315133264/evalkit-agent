import { bumpCacheVersion, db, getCacheVersion } from "./db.js";
import { recordAudit } from "./audit.js";
import { metrics } from "./metrics.js";
import type { Room } from "../shared/types.js";

type RoomRow = { id: string; name: string; capacity: number };

const ROOM_CACHE_TTL_MS = 1000;
let cachedRooms: Room[] | null = null;
let cachedAt = 0;
let cachedVersion = -1;
let lastVersionCheck = 0;
let pendingRooms: Promise<Room[]> | null = null;
let pendingVersion = -1;
let pendingToken: object | null = null;

export async function listRooms(): Promise<Room[]> {
  let version = cachedVersion;
  if (Date.now() - lastVersionCheck > 500) {
    version = getCacheVersion("rooms");
    lastVersionCheck = Date.now();
    if (cachedRooms && cachedVersion !== version) {
      cachedRooms = null;
      cachedAt = 0;
    }
  }
  if (cachedRooms && Date.now() - cachedAt < ROOM_CACHE_TTL_MS) {
    metrics.roomCacheHits += 1;
    return cachedRooms;
  }
  if (pendingRooms) {
    if (pendingVersion === version) {
      metrics.roomCacheHits += 1;
      return pendingRooms;
    }
    // A fetch started before a cross-process write. Wait for it, then fetch
    // again so this request cannot return the pre-write snapshot.
    await pendingRooms.catch(() => undefined);
  }
  metrics.roomCacheMisses += 1;
  const versionBeforeQuery = version >= 0 ? version : getCacheVersion("rooms");
  const token = {};
  const promise = (async () => {
    metrics.dbQueries += 1;
    const rows = db.prepare("SELECT id, name, capacity FROM rooms ORDER BY id").all() as Room[];
    if (getCacheVersion("rooms") === versionBeforeQuery) {
      cachedRooms = rows;
      cachedAt = Date.now();
      cachedVersion = versionBeforeQuery;
      lastVersionCheck = Date.now();
    }
    if (pendingToken === token) {
      pendingRooms = null;
      pendingToken = null;
    }
    return rows;
  })();
  pendingRooms = promise;
  pendingVersion = versionBeforeQuery;
  pendingToken = token;
  return promise;
}

export function invalidateRoomCache(): void {
  cachedRooms = null;
  cachedAt = 0;
  cachedVersion = -1;
  pendingRooms = null;
  pendingVersion = -1;
  pendingToken = null;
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
  const result = run.immediate();
  if (result) {
    bumpCacheVersion("rooms");
    bumpCacheVersion("search");
    invalidateRoomCache();
  }
  return result;
}
