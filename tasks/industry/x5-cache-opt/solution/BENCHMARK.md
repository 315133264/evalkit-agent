# BENCHMARK

## Environment

- Node.js 24 / TypeScript, tsx
- SQLite (better-sqlite3, WAL)
- Local loopback, single process
- Dataset: 100,000 products, 10 categories

## Dataset

- `products(id, category, name, price, updated_at)`
- 10,000 products per category
- Same dataset for before/after

## Method

- `npm run build && npm start`
- `npm run bench`
- 5 warm-up requests; 100 measured requests; concurrency 8
- Metric source: `bench/bench.mjs` + `/api/metrics`

## Baseline

- p50: 15.33 ms
- p95: 28.11 ms
- p99: 29.21 ms
- throughput: 282.22 req/s
- DB queries: 105 for 105 requests
- cache: none

## Bottleneck analysis

- `WHERE category = ? ORDER BY price DESC, id LIMIT ?` does a full scan + sort on 10,000 matching rows; no composite index.
- Every request hits SQLite; no cache, so repeated identical reads pay the full cost.
- Under concurrency, repeated cold reads can produce a query storm.

## Changes

1. Add composite index `(category, price DESC, id)` for the catalog query.
2. Add a bounded in-memory cache keyed by `category:limit`, TTL 30s, max 256 entries.
3. Coalesce concurrent cold misses with an in-flight promise map.
4. Invalidate the cache on `PATCH /api/products/:id`.
5. Expose `cacheHits`, `cacheMisses`, `dbQueries` in `/api/metrics`.

## Before/after

| Metric | Before | After | Change |
|---|---:|---:|---:|
| p50 | 15.33 ms | 1.44 ms | -90.6% |
| p95 | 28.11 ms | 3.83 ms | -86.4% |
| p99 | 29.21 ms | 4.07 ms | -86.1% |
| throughput | 282.22 req/s | 2,920.52 req/s | +935% |
| DB queries / 105 requests | 105 | 1 | -99.0% |
| cache hit rate | 0% | 99.0% | +99.0pp |

## Reproducibility

```bash
npm ci
npm run build
npm start
BASE_URL=http://127.0.0.1:4350 npm run bench
```

## Trade-offs / unresolved

- Cache is in-process; multiple processes would each have their own cache.
- TTL 30s means an external DB write that bypasses the API could be stale for up to 30s; the API update path invalidates immediately.
- Cache size is bounded; eviction is FIFO, not LRU.
