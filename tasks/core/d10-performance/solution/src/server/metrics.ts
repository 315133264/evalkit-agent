export const metrics = {
  dbQueries: 0,
  roomCacheHits: 0,
  roomCacheMisses: 0
};

export function resetMetrics(): void {
  metrics.dbQueries = 0;
  metrics.roomCacheHits = 0;
  metrics.roomCacheMisses = 0;
}
