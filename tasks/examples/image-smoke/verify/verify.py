#!/usr/bin/env python3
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
        width, height = struct.unpack(">II", data)
        return width, height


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
    file_ok = bool(exists and size)
    dimensions_ok = size == (512, 512)

    result = {
        "checks": [
            {
                "id": "file_ok",
                "passed": file_ok,
                "evidence": str(target),
                "notes": "" if file_ok else "missing or not a valid PNG",
            },
            {
                "id": "dimensions",
                "passed": dimensions_ok,
                "evidence": f"{size[0]}x{size[1]}" if size else None,
                "notes": "" if dimensions_ok else "expected 512x512",
            },
        ],
        "metrics": {"width": size[0] if size else None, "height": size[1] if size else None},
        "media": {"format": "png", "width": size[0] if size else None, "height": size[1] if size else None},
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
