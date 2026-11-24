#!/usr/bin/env python3
"""I1 poster verifier: PNG file, 4:5 ratio, short side >= 1024."""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def read_png_size(path: Path) -> tuple[int, int] | None:
    with path.open("rb") as handle:
        if handle.read(8) != PNG_SIGNATURE:
            return None
        length = handle.read(4)
        chunk_type = handle.read(4)
        if length != b"\x00\x00\x00\x0d" or chunk_type != b"IHDR":
            return None
        data = handle.read(8)
        if len(data) != 8:
            return None
        return struct.unpack(">II", data)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    target = workspace / "output.png"
    exists = target.is_file()
    size = read_png_size(target) if exists else None
    width, height = size if size else (0, 0)
    ratio = width / height if width and height else 0.0
    ratio_ok = bool(size) and abs((ratio / 0.8) - 1) <= 0.01
    size_ok = bool(size) and min(width, height) >= 1024
    png_count = len(list(workspace.rglob("*.png")))

    result = {
        "checks": [
            {
                "id": "file_ok",
                "passed": bool(size),
                "evidence": str(target),
                "notes": "" if size else "missing or invalid PNG",
            },
            {
                "id": "ratio",
                "passed": ratio_ok,
                "evidence": {"width": width, "height": height, "ratio": round(ratio, 4)},
                "notes": "" if ratio_ok else "expected 4:5 within 1%",
            },
            {
                "id": "size",
                "passed": size_ok,
                "evidence": {"width": width, "height": height},
                "notes": "" if size_ok else "short side must be >= 1024",
            },
        ],
        "metrics": {
            "width": width,
            "height": height,
            "ratio": round(ratio, 4),
            "png_files": png_count,
        },
        "media": {
            "format": "png",
            "width": width,
            "height": height,
            "ratio": round(ratio, 4),
            "generated_image_files": png_count,
        },
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
