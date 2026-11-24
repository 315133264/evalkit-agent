#!/usr/bin/env python3
"""Template verifier.

Contract:
- Exit 0 even when checks fail (the JSON is the source of truth).
- Write a JSON object to --output:
  {
    "checks": [{"id": "...", "passed": true, "evidence": "...", "notes": ""}],
    "metrics": {},
    "media": {}
  }
"""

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

    target = workspace / "output.txt"
    exists = target.is_file()
    content = target.read_text(encoding="utf-8", errors="replace") if exists else ""

    result = {
        "checks": [
            {
                "id": "check-1",
                "passed": exists,
                "evidence": str(target),
                "notes": "" if exists else "output.txt is missing",
            },
            {
                "id": "check-2",
                "passed": exists and "ok" in content,
                "evidence": content[:200],
                "notes": "",
            },
        ],
        "metrics": {},
        "media": {},
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
