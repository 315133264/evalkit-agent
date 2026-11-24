#!/usr/bin/env python3
"""V1 text-to-video verifier: MP4 duration, ratio, resolution, codec, silence."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import shutil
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


def max_volume(path: Path) -> float | None:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    match = re.search(r"max_volume:\s*(-?[0-9.]+)\s*dB", result.stderr)
    return float(match.group(1)) if match else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    target = workspace / "output.mp4"
    exists = target.is_file()
    metrics: dict[str, object] = {}
    note = ""
    file_ok = False
    spec_ok = False

    if exists and shutil.which("ffprobe"):
        try:
            data = probe(target)
            streams = data.get("streams", [])
            video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
            audio = [stream for stream in streams if stream.get("codec_type") == "audio"]
            duration = float(data.get("format", {}).get("duration", 0) or 0)
            width = int((video or {}).get("width") or 0)
            height = int((video or {}).get("height") or 0)
            ratio = width / height if width and height else 0.0
            ratio_ok = ratio > 0 and abs((ratio / (16 / 9)) - 1) <= 0.01
            size_ok = min(width, height) >= 720 if width and height else False
            duration_ok = 5.0 <= duration <= 6.5
            codec_ok = bool(video and video.get("codec_name") == "h264")
            volume = max_volume(target) if audio else None
            silent_ok = not audio or (volume is not None and volume <= -50)
            file_ok = bool(video)
            spec_ok = bool(duration_ok and ratio_ok and size_ok and codec_ok and silent_ok)
            metrics = {
                "duration_seconds": round(duration, 3),
                "width": width,
                "height": height,
                "ratio": round(ratio, 4),
                "codec": (video or {}).get("codec_name"),
                "audio_streams": len(audio),
                "max_volume_db": volume,
            }
            if not spec_ok:
                note = "expected h264 16:9, 5.0-6.5s, short side >=720, silent"
        except Exception as exc:  # noqa: BLE001
            note = f"ffprobe failed: {exc}"
    elif exists:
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
