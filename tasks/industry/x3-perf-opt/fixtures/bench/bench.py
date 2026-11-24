import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:4370").rstrip("/")
DAY = os.environ.get("DAY", "")
TOTAL = int(os.environ.get("REQUESTS", "12"))
CONCURRENCY = int(os.environ.get("CONCURRENCY", "2"))
WARMUP = int(os.environ.get("WARMUP", "3"))


def hit():
    url = f"{BASE}/api/reports/daily" + (f"?date={DAY}" if DAY else "")
    started = time.perf_counter()
    with urllib.request.urlopen(url, timeout=120) as response:
        body = json.loads(response.read().decode())
    return (time.perf_counter() - started) * 1000, body


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((p / 100) * len(ordered) + 0.9999) - 1))
    return ordered[index]


def main():
    for _ in range(WARMUP):
        hit()
    with urllib.request.urlopen(f"{BASE}/api/metrics") as response:
        before = json.loads(response.read().decode())
    started = time.perf_counter()
    latencies = []
    for offset in range(0, TOTAL, CONCURRENCY):
        with ThreadPoolExecutor(max_workers=min(CONCURRENCY, TOTAL - offset)) as pool:
            batch = list(pool.map(lambda _: hit()[0], range(min(CONCURRENCY, TOTAL - offset))))
        latencies.extend(batch)
    elapsed = time.perf_counter() - started
    with urllib.request.urlopen(f"{BASE}/api/metrics") as response:
        after = json.loads(response.read().decode())
    result = {
        "requests": TOTAL,
        "concurrency": CONCURRENCY,
        "warmup": WARMUP,
        "elapsed_seconds": round(elapsed, 3),
        "throughput_rps": round(TOTAL / elapsed, 2) if elapsed else None,
        "latency_ms": {
            "p50": round(percentile(latencies, 50), 2),
            "p95": round(percentile(latencies, 95), 2),
            "p99": round(percentile(latencies, 99), 2),
        },
        "db_queries": int(after.get("db_queries", 0)) - int(before.get("db_queries", 0)),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
