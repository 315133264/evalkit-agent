#!/usr/bin/env python3
"""C1 verifier: code-rendered 4:5 poster, PNG spec, code/notes, no external assets."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from PIL import Image, ImageStat

CODE_FILES = ("render.py", "render.js", "poster.svg", "index.html", "render.sh")
URL_RE = re.compile(r"https?://|url\(\s*['\"]?//", re.I)
RATIO = 4 / 5
RATIO_TOL = 0.01


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    checks: list[dict] = []
    metrics: dict[str, object] = {}

    def add(check_id: str, passed: bool, evidence=None, notes: str = "") -> None:
        checks.append(
            {
                "id": check_id,
                "passed": bool(passed),
                "evidence": evidence if evidence is not None else "",
                "notes": "" if passed else notes,
            }
        )

    target = workspace / "output.png"
    image = None
    try:
        if target.is_file():
            image = Image.open(target)
            image.load()
    except Exception as exc:  # noqa: BLE001
        metrics["open_error"] = str(exc)
    add("file_ok", image is not None, {"path": str(target)}, "output.png is missing or unreadable")

    width = height = 0
    ratio = 0.0
    if image is not None:
        width, height = image.size
        ratio = width / height if height else 0.0
        metrics.update({"width": width, "height": height, "ratio": round(ratio, 4)})

    ratio_ok = image is not None and abs(ratio - RATIO) <= RATIO_TOL
    add("ratio", ratio_ok, {"width": width, "height": height, "ratio": round(ratio, 4)}, "expected 4:5 (ratio 0.8, tolerance 1%)")

    size_ok = image is not None and min(width, height) >= 1024
    add("size", size_ok, {"width": width, "height": height}, "short side must be >= 1024")

    non_blank = False
    if image is not None:
        stat = ImageStat.Stat(image.convert("RGB"))
        spread = max(stat.stddev) if stat.stddev else 0.0
        metrics["stddev_max"] = round(spread, 2)
        non_blank = spread > 5.0
    add("non_blank", non_blank, {"stddev_max": metrics.get("stddev_max")}, "image looks blank or near-solid color")

    code_paths = [workspace / name for name in CODE_FILES if (workspace / name).is_file() and (workspace / name).stat().st_size > 0]
    add("code_artifact", bool(code_paths), [str(p.name) for p in code_paths], "missing render.py/render.js/poster.svg/index.html/render.sh")

    notes_path = workspace / "generation-notes.md"
    notes_text = ""
    if notes_path.is_file():
        try:
            notes_text = notes_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            notes_text = ""
    add("notes", bool(notes_text.strip()), {"path": str(notes_path)}, "generation-notes.md is missing or empty")

    external: list[str] = []
    for path in code_paths + ([notes_path] if notes_path.is_file() else []):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if URL_RE.search(text):
            external.append(path.name)
    add("no_external", not external, {"files_with_urls": external}, "external URL/image/video references are not allowed")

    result = {
        "checks": checks,
        "metrics": metrics,
        "media": {
            "format": "png",
            "width": width,
            "height": height,
            "ratio": round(ratio, 4),
            "code_files": [p.name for p in code_paths],
        },
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
