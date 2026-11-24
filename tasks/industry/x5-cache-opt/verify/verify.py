#!/usr/bin/env python3
"""X5 cache/performance verifier: correctness, cache hit, invalidation, load."""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_json(base: str, method: str, path: str, body: Any = None, timeout: float = 15.0) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return int(response.status), json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return int(exc.code), json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return int(exc.code), raw
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": str(exc)}


def wait_server(base: str, timeout: float = 90.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if http_json(base, "GET", "/api/health", timeout=1)[0] == 200:
            return True
        time.sleep(0.4)
    return False


def stop_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
        process.wait(timeout=2)


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((p / 100) * len(ordered) + 0.9999) - 1))
    return ordered[index]


def scalar(path: Path, sql: str) -> Any:
    connection = sqlite3.connect(str(path), timeout=10)
    try:
        row = connection.execute(sql).fetchone()
        return row[0] if row else None
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    workspace = Path(args.workspace)
    output_path = Path(args.output)
    output_dir = output_path.parent
    output_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = output_dir.parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    hard = os.environ.get("EVALKIT_DATASET") == "hard"
    dataset_size = 200_000 if hard else 100_000
    db_path = output_dir / "x5.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    if hard:
        categories = ["books", "coffee", "home", "outdoor", "tech", "beauty", "food", "toys", "garden", "office"]
        connection = sqlite3.connect(str(db_path), timeout=30)
        try:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY,
                    category TEXT NOT NULL,
                    name TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_products_category_price ON products(category, price DESC, id);
                """
            )
            updated_at = "2026-11-16T00:00:00+00:00"
            rows = [
                (index + 1, categories[index % len(categories)], f"Product {index}", 100 + (index % 900), updated_at)
                for index in range(dataset_size)
            ]
            connection.executemany(
                "INSERT INTO products (id, category, name, price, updated_at) VALUES (?, ?, ?, ?, ?)",
                rows,
            )
            connection.commit()
        finally:
            connection.close()

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": "" if passed else notes}

    build = subprocess.run(["npm", "run", "build"], cwd=str(workspace), capture_output=True, text=True, timeout=300)
    (logs_dir / "x5-build.log").write_text(build.stdout + "\n" + build.stderr, encoding="utf-8")
    build_ok = build.returncode == 0

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path), "NODE_ENV": "production"})
    handle = (logs_dir / "x5-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        ["npm", "start"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for index in range(0, 7):
            add(f"X5-{index}", False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"build_ok": build_ok}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        status, first = http_json(base, "GET", "/api/products?category=coffee&limit=50")
        items = first.get("items", []) if isinstance(first, dict) else []
        correct = status == 200 and len(items) == 50 and all(item.get("category") == "coffee" for item in items)
        add("X5-1", correct, {"status": status, "count": len(items)}, "catalog response is incorrect")

        # Warm-up for cache hit measurement.
        for _ in range(5):
            http_json(base, "GET", "/api/products?category=coffee&limit=50")
        _, metrics_before_run = http_json(base, "GET", "/api/metrics")
        def timed_hit() -> tuple[float, bool]:
            started = time.perf_counter()
            status, payload = http_json(base, "GET", "/api/products?category=coffee&limit=50", timeout=30)
            elapsed_ms = (time.perf_counter() - started) * 1000
            ok = status == 200 and isinstance(payload, dict) and len(payload.get("items", [])) == 50
            return elapsed_ms, ok

        with ThreadPoolExecutor(max_workers=16 if hard else 8) as pool:
            measured = list(pool.map(lambda _: timed_hit(), range(120 if hard else 60)))
        latencies = [item[0] for item in measured]
        failures = sum(1 for item in measured if not item[1])
        _, metrics_after_run = http_json(base, "GET", "/api/metrics")
        p50 = percentile(latencies, 50) or 0.0
        p95 = percentile(latencies, 95) or 0.0
        p99 = percentile(latencies, 99) or 0.0
        hits = int(metrics_after_run.get("cacheHits", 0)) - int(metrics_before_run.get("cacheHits", 0))
        misses = int(metrics_after_run.get("cacheMisses", 0)) - int(metrics_before_run.get("cacheMisses", 0))
        hit_rate = hits / (hits + misses) if hits + misses else 0.0
        add("X5-2", p95 <= 20.0, {"p50_ms": round(p50, 2), "p95_ms": round(p95, 2), "p99_ms": round(p99, 2)}, "warm p95 exceeds 20ms")
        add("X5-3", hit_rate >= 0.80, {"hits": hits, "misses": misses, "hit_rate": round(hit_rate, 3)}, "cache hit rate below 0.80")
        add("X5-4", failures == 0, {"failures": failures}, "catalog requests failed under load")

        product_id = items[0]["id"] if items else None
        original_price = items[0]["price"] if items else None
        new_price = int(original_price) + 7 if original_price is not None else None
        new_name = "Hard updated product" if hard else None
        patch_body = {"price": new_price}
        if new_name is not None:
            patch_body["name"] = new_name
        update_status, updated = http_json(base, "PATCH", f"/api/products/{product_id}", patch_body)
        _, refreshed = http_json(base, "GET", "/api/products?category=coffee&limit=50")
        refreshed_items = refreshed.get("items", []) if isinstance(refreshed, dict) else []
        refreshed_price = next((item.get("price") for item in refreshed_items if item.get("id") == product_id), None)
        refreshed_name = next((item.get("name") for item in refreshed_items if item.get("id") == product_id), None)
        name_ok = True if not hard else refreshed_name == new_name and updated.get("name") == new_name
        add(
            "X5-5",
            update_status == 200 and updated.get("price") == new_price and refreshed_price == new_price and name_ok,
            {
                "status": update_status,
                "updated": updated.get("price"),
                "refreshed": refreshed_price,
                "updated_name": updated.get("name"),
                "refreshed_name": refreshed_name,
            },
            "update is not visible after cache invalidation",
        )

        # Cold concurrent requests for a fresh category: coalescing should avoid a query storm.
        _, cold_before = http_json(base, "GET", "/api/metrics")
        cold_concurrency = 40 if hard else 20
        with ThreadPoolExecutor(max_workers=cold_concurrency) as pool:
            results = list(
                pool.map(
                    lambda _: http_json(base, "GET", "/api/products?category=garden&limit=50"),
                    range(cold_concurrency),
                )
            )
        _, cold_after = http_json(base, "GET", "/api/metrics")
        cold_queries = int(cold_after.get("dbQueries", 0)) - int(cold_before.get("dbQueries", 0))
        cold_ok = all(status == 200 for status, _ in results)
        add("X5-B1", cold_ok and cold_queries <= 5, {"db_queries": cold_queries, "responses": len(results)}, "cold concurrent requests caused a query storm")
        add("X5-B2", p95 <= 10.0, {"p95_ms": round(p95, 2)}, "warm p95 above 10ms")

        benchmark_path = workspace / "BENCHMARK.md"
        metrics_path = workspace / "metrics.json"
        metrics_valid = False
        metrics_data: Any = None
        if metrics_path.is_file():
            try:
                metrics_data = json.loads(metrics_path.read_text(encoding="utf-8"))
                metrics_valid = isinstance(metrics_data, dict)
            except json.JSONDecodeError:
                metrics_valid = False
        add(
            "X5-6",
            benchmark_path.is_file() and metrics_valid,
            {"benchmark": benchmark_path.is_file(), "metrics_json": metrics_valid, "metrics_keys": list(metrics_data) if isinstance(metrics_data, dict) else None},
            "BENCHMARK.md or metrics.json missing/invalid",
        )

        invalid_results = []
        for bad_price in (True, [], {}, -1, 1.5):
            status_code, _ = http_json(base, "PATCH", f"/api/products/{product_id}", {"price": bad_price})
            invalid_results.append(status_code)
        invalid_name_results = []
        if hard:
            for bad_name in (True, [], {}, "", 123):
                status_code, _ = http_json(base, "PATCH", f"/api/products/{product_id}", {"name": bad_name})
                invalid_name_results.append(status_code)
        add(
            "X5-B3",
            invalid_results == [400, 400, 400, 400, 400]
            and (invalid_name_results == [400, 400, 400, 400, 400] if hard else True),
            {"statuses": invalid_results, "name_statuses": invalid_name_results},
            "invalid price/name was accepted or produced 500",
        )

        rows = scalar(db_path, "SELECT COUNT(*) FROM products") if db_path.exists() else None
        add(
            "X5-7",
            rows == dataset_size,
            {"products": rows, "expected": dataset_size},
            "dataset was reduced or not seeded",
        )
        add("X5-0", build_ok, {"build_ok": build_ok}, "build failed")
    finally:
        stop_process(server)
        handle.close()

    result = {"checks": list(checks.values()), "metrics": {"build_ok": build_ok, "db": str(db_path)}, "media": {}}
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
