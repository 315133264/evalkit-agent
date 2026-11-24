# BENCHMARK

## Environment

- Python 3.14, SQLite WAL
- Local loopback, single process
- Dataset: 20,000 orders / 60,000 order_items

## Method

- `SEED_LARGE=1 SEED_ROWS=20000 python3 app.py`
- `bench/bench.py` with warm-up 3, 12 requests, concurrency 2
- Metrics from `/api/metrics` and benchmark output

## Baseline

- p50: 39,374.27 ms
- p95: 39,576.40 ms
- p99: 39,576.40 ms
- throughput: 0.05 req/s
- DB queries: ~20,001 per report

## Bottleneck analysis

- `report.py` loops every order and queries `order_items` separately: N+1.
- Every query opens a new SQLite connection and runs `PRAGMA journal_mode=WAL`, adding fixed overhead.
- `substr(created_at, 1, 10)` prevents index use; no index on `created_at`/`order_items.order_id`.
- 20k orders × (1 order query + 1 item query + connection setup) dominates latency.

## Changes

1. Replace N+1 with one `orders LEFT JOIN order_items` aggregate query.
2. Add indexes `orders(created_at)` and `order_items(order_id)`.
3. Use a range predicate (`created_at >= start AND < next_day`) to use the index.
4. Move `PRAGMA journal_mode=WAL` to initialization instead of every connection.
5. Keep the report response shape and totals unchanged.

## Before/after

| Metric | Before | After | Change |
|---|---:|---:|---:|
| p50 | 39,374.27 ms | 137.80 ms | -99.65% |
| p95 | 39,576.40 ms | 145.00 ms | -99.63% |
| throughput | 0.05 req/s | 14.11 req/s | +28,120% |
| DB queries per report | 20,001 | 1 | -99.995% |

## Reproducibility

```bash
SEED_LARGE=1 SEED_ROWS=20000 python3 app.py
BASE_URL=http://127.0.0.1:4370 REQUESTS=12 CONCURRENCY=2 WARMUP=3 python3 bench/bench.py
```

## Trade-offs / unresolved

- Single-process SQLite; multi-process deployments need a shared DB/caching strategy.
- The report is still computed on demand; a materialized daily table could improve further but changes the data model.
- The benchmark is local; production network/storage latency is out of scope.
