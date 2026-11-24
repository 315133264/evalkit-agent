from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .util import ensure_dir, write_json


def _tree_stats(path: Path) -> tuple[int, int]:
    files = 0
    size = 0
    if path.is_file():
        return 1, path.stat().st_size
    for item in path.rglob("*"):
        if item.is_file():
            files += 1
            try:
                size += item.stat().st_size
            except OSError:
                pass
    return files, size


def archive_paths(paths: list[Path], out_root: Path, *, copy: bool = False) -> dict[str, Any]:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = ensure_dir(out_root / timestamp)
    entries: list[dict[str, Any]] = []
    for raw in paths:
        source = raw.resolve()
        if not source.exists():
            entries.append({"source": str(source), "status": "missing"})
            continue
        target = destination / source.name
        if target.exists():
            target = destination / f"{source.name}-{len(entries)}"
        files, size = _tree_stats(source)
        if copy:
            if source.is_dir():
                shutil.copytree(source, target)
            else:
                shutil.copy2(source, target)
            status = "copied"
        else:
            shutil.move(str(source), str(target))
            status = "moved"
        entries.append(
            {
                "source": str(source),
                "target": str(target),
                "status": status,
                "files": files,
                "bytes": size,
            }
        )
    manifest = {
        "schema_version": "0.1",
        "archived_at": timestamp,
        "copy": copy,
        "entries": entries,
    }
    write_json(destination / "manifest.json", manifest)
    return manifest
