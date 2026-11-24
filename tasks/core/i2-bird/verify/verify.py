#!/usr/bin/env python3
"""I2 bird triptych verifier: three square PNGs, short side >= 1024."""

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

    files = {name: workspace / f"{name}.png" for name in ("window", "beach", "tree")}
    sizes = {name: read_png_size(path) if path.is_file() else None for name, path in files.items()}
    all_present = all(size is not None for size in sizes.values())
    all_square = all(size and size[0] == size[1] for size in sizes.values())
    all_size = all(size and min(size) >= 1024 for size in sizes.values())

    checks = []
    for name, path in files.items():
        size = sizes[name]
        checks.append(
            {
                "id": f"{name}_file",
                "passed": size is not None,
                "evidence": {"path": str(path), "size": size},
                "notes": "" if size else "missing or invalid PNG",
            }
        )
    checks.append(
        {
            "id": "square",
            "passed": all_square,
            "evidence": {name: sizes[name] for name in sizes},
            "notes": "" if all_square else "all images must be square",
        }
    )
    checks.append(
        {
            "id": "size",
            "passed": all_size,
            "evidence": {name: sizes[name] for name in sizes},
            "notes": "" if all_size else "short side must be >= 1024",
        }
    )

    result = {
        "checks": checks,
        "metrics": {
            "images": {name: sizes[name] for name in sizes},
            "all_present": all_present,
        },
        "media": {
            "format": "png",
            "count": sum(1 for size in sizes.values() if size),
            "images": {name: sizes[name] for name in sizes},
        },
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
