#!/usr/bin/env python3
"""V2 brand-film verifier: MP4 duration, 9:16 ratio, resolution, codec."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path


def probe(path: Path) -> dict:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_name,codec_type,width,height",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ffprobe failed")
    return json.loads(result.stdout)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    target = workspace / "output.mp4"
    metrics: dict[str, object] = {}
    note = ""
    file_ok = False
    spec_ok = False

    if target.is_file() and shutil.which("ffprobe"):
        try:
            data = probe(target)
            streams = data.get("streams", [])
            video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
            duration = float(data.get("format", {}).get("duration", 0) or 0)
            width = int((video or {}).get("width") or 0)
            height = int((video or {}).get("height") or 0)
            ratio = width / height if width and height else 0.0
            ratio_ok = ratio > 0 and abs((ratio / (9 / 16)) - 1) <= 0.01
            size_ok = min(width, height) >= 720 if width and height else False
            duration_ok = 11.5 <= duration <= 12.5
            codec_ok = bool(video and video.get("codec_name") == "h264")
            file_ok = bool(video)
            spec_ok = bool(duration_ok and ratio_ok and size_ok and codec_ok)
            metrics = {
                "duration_seconds": round(duration, 3),
                "width": width,
                "height": height,
                "ratio": round(ratio, 4),
                "codec": (video or {}).get("codec_name"),
            }
            if not spec_ok:
                note = "expected h264 9:16, 11.5-12.5s, short side >=720"
        except Exception as exc:  # noqa: BLE001
            note = f"ffprobe failed: {exc}"
    elif target.is_file():
        note = "ffprobe is not available"
    else:
        note = "output.mp4 is missing"

    result = {
        "checks": [
            {
                "id": "file_ok",
                "passed": file_ok,
                "evidence": str(target),
                "notes": "" if file_ok else "missing or invalid MP4",
            },
            {
                "id": "spec",
                "passed": spec_ok,
                "evidence": metrics or None,
                "notes": "" if spec_ok else note,
            },
        ],
        "metrics": metrics,
        "media": {"format": "mp4", **metrics},
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
