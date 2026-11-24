#!/usr/bin/env python3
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
        timeout=30,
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
    exists = target.is_file()

    file_ok = exists
    spec_ok = False
    metrics = {}
    note = ""

    if exists and shutil.which("ffprobe"):
        try:
            data = probe(target)
            streams = data.get("streams", [])
            video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
            audio = [stream for stream in streams if stream.get("codec_type") == "audio"]
            duration = float(data.get("format", {}).get("duration", 0) or 0)
            metrics = {
                "duration_seconds": round(duration, 3),
                "width": (video or {}).get("width"),
                "height": (video or {}).get("height"),
                "codec": (video or {}).get("codec_name"),
                "audio_streams": len(audio),
            }
            spec_ok = bool(
                video
                and video.get("codec_name") == "h264"
                and video.get("width") == 640
                and video.get("height") == 360
                and 1.5 <= duration <= 2.5
                and not audio
            )
            if not spec_ok:
                note = "expected h264 640x360, 1.5-2.5s, no audio"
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
                "notes": "" if file_ok else "output.mp4 is missing",
            },
            {
                "id": "spec",
                "passed": spec_ok,
                "evidence": json.dumps(metrics, ensure_ascii=False) if metrics else None,
                "notes": note,
            },
        ],
        "metrics": metrics,
        "media": {"format": "mp4", **metrics},
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
