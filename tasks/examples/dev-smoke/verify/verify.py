#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    target = workspace / "hello.txt"
    exists = target.is_file()
    content = target.read_text(encoding="utf-8", errors="replace").strip() if exists else ""

    result = {
        "checks": [
            {
                "id": "file_exists",
                "passed": exists,
                "evidence": str(target),
                "notes": "" if exists else "hello.txt is missing",
            },
            {
                "id": "content",
                "passed": exists and content == "hello eval",
                "evidence": content[:200],
                "notes": "" if content == "hello eval" else "content does not match",
            },
        ],
        "metrics": {},
        "media": {},
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
