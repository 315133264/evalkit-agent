"""Local data lifecycle: backup, prune, doctor, storage stats."""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import ServiceConfig

DISPOSABLE = ("workspace", "logs", "node_modules", "dist", ".vite", "tmp", ".cache")
CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _runs_service_dir(config: ServiceConfig) -> Path:
    raw = str((config.worker or {}).get("out_dir") or "runs-service")
    path = Path(raw)
    return path.resolve() if path.is_absolute() else (config.root / path).resolve()


def _logs_dir(config: ServiceConfig) -> Path:
    raw = str((config.logging or {}).get("dir") or "var/logs")
    path = Path(raw)
    return path.resolve() if path.is_absolute() else (config.root / path).resolve()


def _resolve(config: ServiceConfig, value: str | Path) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (config.root / path).resolve()


def tree_size(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


def _disposable_paths(path: Path):
    for name in DISPOSABLE:
        yield path / name
    if path.is_dir():
        for child in path.iterdir():
            if child.is_dir() and child.name.endswith("-home"):
                yield child


def _db_counts(path: Path) -> tuple[int, int]:
    if not path.is_file():
        return 0, 0
    conn = sqlite3.connect(str(path), timeout=10)
    try:
        jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        return int(jobs), int(runs)
    except sqlite3.Error:
        return 0, 0
    finally:
        conn.close()


def backup(config: ServiceConfig, out_dir: Path | str | None = None) -> dict[str, Any]:
    if not config.db_path.is_file():
        raise FileNotFoundError(f"database not found: {config.db_path}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    root = Path(out_dir) if out_dir else config.db_path.parent / "backups"
    if not root.is_absolute():
        root = (config.root / root).resolve()
    target = root / stamp
    target.mkdir(parents=True, exist_ok=False)

    src = sqlite3.connect(str(config.db_path), timeout=30)
    dst = sqlite3.connect(str(target / "evald.db"))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    copied: list[str] = []
    manifests = config.db_path.parent / "manifests"
    if manifests.is_dir():
        shutil.copytree(manifests, target / "manifests")
        copied.append("manifests")
    labels = config.calibration_dir / "labels" if config.calibration_dir else None
    if labels and labels.is_dir():
        shutil.copytree(labels, target / "calibration-labels")
        copied.append("calibration-labels")
    calib_manifest = config.calibration_dir / "manifest.json" if config.calibration_dir else None
    if calib_manifest and calib_manifest.is_file():
        shutil.copy2(calib_manifest, target / "calibration-manifest.json")
        copied.append("calibration-manifest")
    if config.agents_config and config.agents_config.is_file():
        shutil.copy2(config.agents_config, target / "agents.json")
        copied.append("agents.json")

    jobs, runs = _db_counts(target / "evald.db")
    metadata = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "db": str(config.db_path),
        "jobs": jobs,
        "runs": runs,
        "copied": copied,
        "bytes": tree_size(target),
    }
    (target / "backup.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"path": str(target), **metadata}


def prune(
    config: ServiceConfig,
    *,
    keep_days: int | None = None,
    keep_jobs: int | None = None,
    dry_run: bool = True,
    purge_output: bool = False,
) -> dict[str, Any]:
    if keep_days is None and keep_jobs is None:
        keep_days = 30
    conn = sqlite3.connect(str(config.db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT id, state, created_at FROM jobs").fetchall()
        run_rows = conn.execute("SELECT job_id, run_dir FROM runs WHERE run_dir IS NOT NULL").fetchall()
    finally:
        conn.close()

    by_job: dict[str, list[str]] = {}
    for row in run_rows:
        by_job.setdefault(row["job_id"], []).append(row["run_dir"])

    eligible = [row for row in rows if row["state"] in {"completed", "failed", "canceled"}]
    now = datetime.now(timezone.utc)
    keep: set[str] = set()
    if keep_jobs is not None:
        for row in sorted(eligible, key=lambda item: item["created_at"], reverse=True)[: max(0, keep_jobs)]:
            keep.add(row["id"])
    if keep_days is not None:
        cutoff = now - timedelta(days=max(0, keep_days))
        for row in eligible:
            try:
                created = datetime.fromisoformat(row["created_at"])
            except ValueError:
                continue
            if created >= cutoff:
                keep.add(row["id"])

    runs_dir = _runs_service_dir(config)
    details: list[dict[str, Any]] = []
    total_bytes = 0
    for row in eligible:
        if row["id"] in keep:
            continue
        dirs: list[Path] = []
        for value in by_job.get(row["id"], []):
            path = _resolve(config, value)
            if path.is_dir():
                dirs.append(path)
        fallback = runs_dir / row["id"]
        if fallback.is_dir() and fallback not in dirs:
            dirs.append(fallback)
        reclaimable = 0
        for path in dirs:
            for child in _disposable_paths(path):
                reclaimable += tree_size(child)
            if purge_output:
                reclaimable += tree_size(path / "output")
        before = sum(tree_size(path) for path in dirs)
        if not dry_run:
            for path in dirs:
                for child in _disposable_paths(path):
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
                    elif child.is_file():
                        child.unlink(missing_ok=True)
                if purge_output:
                    shutil.rmtree(path / "output", ignore_errors=True)
        after = sum(tree_size(path) for path in dirs)
        freed = reclaimable if dry_run else max(0, before - after)
        total_bytes += freed
        details.append({"job_id": row["id"], "runs": len(by_job.get(row["id"], [])), "dirs": len(dirs), "bytes": freed})

    CACHE.pop(str(config.db_path), None)
    return {
        "dry_run": dry_run,
        "keep_days": keep_days,
        "keep_jobs": keep_jobs,
        "purge_output": purge_output,
        "eligible_jobs": len(eligible),
        "pruned_jobs": len(details),
        "bytes_freed": total_bytes,
        "details": details,
    }


def doctor_report(config: ServiceConfig) -> dict[str, Any]:
    db = config.db_path
    warnings: list[str] = []
    integrity = "missing"
    jobs = runs = 0
    run_rows: list[tuple[str]] = []
    if db.is_file():
        try:
            conn = sqlite3.connect(str(db), timeout=10)
            try:
                integrity = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
                jobs = int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
                runs = int(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0])
                run_rows = conn.execute("SELECT run_dir FROM runs WHERE run_dir IS NOT NULL").fetchall()
            finally:
                conn.close()
        except sqlite3.Error as exc:
            integrity = f"error: {exc}"
    else:
        warnings.append("database missing")

    missing_runs = 0
    if db.is_file():
        for (value,) in run_rows:
            if value and not _resolve(config, value).exists():
                missing_runs += 1
        if missing_runs:
            warnings.append(f"{missing_runs} run directories are missing")

    runs_dir = _runs_service_dir(config)
    known_jobs: set[str] = set()
    if db.is_file():
        try:
            conn = sqlite3.connect(str(db), timeout=10)
            known_jobs = {row[0] for row in conn.execute("SELECT id FROM jobs").fetchall()}
            conn.close()
        except sqlite3.Error:
            pass
    orphan_dirs = 0
    if runs_dir.is_dir():
        for item in runs_dir.iterdir():
            if item.is_dir() and item.name not in known_jobs:
                orphan_dirs += 1
    if orphan_dirs:
        warnings.append(f"{orphan_dirs} orphan job directories")
    if integrity not in {"ok", "missing"}:
        warnings.append(f"database integrity: {integrity}")

    disk = shutil.disk_usage(config.root)
    free_pct = disk.free / disk.total * 100 if disk.total else 0
    if free_pct < 10:
        warnings.append(f"low disk space: {free_pct:.1f}% free")

    labels_dir = config.calibration_dir / "labels" if config.calibration_dir else None
    labels = len(list(labels_dir.glob("*.json"))) if labels_dir and labels_dir.is_dir() else 0
    manifests_dir = config.db_path.parent / "manifests"
    manifests = len(list(manifests_dir.glob("*.json"))) if manifests_dir.is_dir() else 0
    return {
        "ok": not any(item for item in warnings if item.startswith(("database missing", "database integrity"))),
        "db": str(db),
        "db_exists": db.is_file(),
        "integrity": integrity,
        "jobs": jobs,
        "runs": runs,
        "missing_runs": missing_runs,
        "orphan_job_dirs": orphan_dirs,
        "manifests": manifests,
        "calibration_labels": labels,
        "runs_service_bytes": tree_size(runs_dir),
        "var_bytes": tree_size(db.parent),
        "logs_bytes": tree_size(_logs_dir(config)),
        "disk_total": disk.total,
        "disk_free": disk.free,
        "disk_free_pct": round(free_pct, 1),
        "warnings": warnings,
    }


def storage_stats(config: ServiceConfig, *, max_age: float = 60.0) -> dict[str, Any]:
    key = str(config.db_path)
    cached = CACHE.get(key)
    now = time.time()
    if cached and now - cached[0] <= max_age:
        return cached[1]
    data = doctor_report(config)
    CACHE[key] = (now, data)
    return data
