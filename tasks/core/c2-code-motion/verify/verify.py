#!/usr/bin/env python3
"""C2 verifier: code-rendered 6s motion clip, MP4 spec, frames, non-black, code/notes."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageStat

CODE_FILES = ("render.py", "render.js", "index.html", "render.sh")
URL_RE = re.compile(r"https?://|url\(\s*['\"]?//", re.I)
RATIO = 16 / 9
RATIO_TOL = 0.01


def probe(path: Path) -> dict:
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-count_frames",
            "-show_entries", "stream=codec_type,codec_name,width,height,nb_read_frames",
            "-show_entries", "format=duration",
            "-of", "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ffprobe failed")
    return json.loads(result.stdout)


def frame_stats(video: Path, timestamps: list[float]) -> list[dict]:
    stats: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="c2-frames-") as tmp:
        for index, ts in enumerate(timestamps):
            target = Path(tmp) / f"frame-{index}.png"
            result = subprocess.run(
                [
                    "ffmpeg", "-v", "error", "-ss", str(ts), "-i", str(video),
                    "-frames:v", "1", "-y", str(target),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode != 0 or not target.is_file():
                stats.append({"t": ts, "ok": False, "error": result.stderr.strip()[:200]})
                continue
            image = Image.open(target).convert("L")
            stat = ImageStat.Stat(image)
            mean = float(stat.mean[0]) if stat.mean else 0.0
            spread = float(stat.stddev[0]) if stat.stddev else 0.0
            stats.append(
                {
                    "t": ts,
                    "ok": mean > 8.0 and spread > 3.0,
                    "mean": round(mean, 2),
                    "stddev": round(spread, 2),
                }
            )
    return stats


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
    target = workspace / "output.mp4"

    def add(check_id: str, passed: bool, evidence=None, notes: str = "") -> None:
        checks.append(
            {
                "id": check_id,
                "passed": bool(passed),
                "evidence": evidence if evidence is not None else "",
                "notes": "" if passed else notes,
            }
        )

    file_ok = False
    spec_ok = False
    frames_ok = False
    video = None
    streams: list[dict] = []
    duration = 0.0
    if target.is_file() and shutil.which("ffprobe"):
        try:
            data = probe(target)
            streams = data.get("streams", [])
            video = next((s for s in streams if s.get("codec_type") == "video"), None)
            duration = float((data.get("format") or {}).get("duration") or 0)
            width = int((video or {}).get("width") or 0)
            height = int((video or {}).get("height") or 0)
            ratio = width / height if width and height else 0.0
            audio_count = sum(1 for s in streams if s.get("codec_type") == "audio")
            nb_frames = int((video or {}).get("nb_read_frames") or 0)
            metrics = {
                "duration_seconds": round(duration, 3),
                "width": width,
                "height": height,
                "ratio": round(ratio, 4),
                "codec": (video or {}).get("codec_name"),
                "frames": nb_frames,
                "audio_streams": audio_count,
            }
            file_ok = bool(video)
            spec_ok = bool(
                video
                and video.get("codec_name") == "h264"
                and abs(ratio - RATIO) <= RATIO_TOL
                and 5.5 <= duration <= 6.5
                and min(width, height) >= 720
                and audio_count == 0
            )
            frames_ok = nb_frames >= 120
        except Exception as exc:  # noqa: BLE001
            metrics["probe_error"] = str(exc)
    add("file_ok", file_ok, {"path": str(target)}, "output.mp4 is missing or unreadable")
    add("spec", spec_ok, metrics, "expected H.264 16:9, 5.5-6.5s, short side >=720, silent")
    add("frames", frames_ok, {"frames": metrics.get("frames")}, "expected at least 120 frames")

    stats = frame_stats(target, [0.8, 1.8, 2.8, 3.8, 4.8, 5.6]) if file_ok else []
    visible = sum(1 for item in stats if item.get("ok"))
    not_black = visible >= 3
    add("not_black", not_black, {"sampled": stats, "visible": visible}, "too many black/near-black sampled frames")

    code_paths = [workspace / name for name in CODE_FILES if (workspace / name).is_file() and (workspace / name).stat().st_size > 0]
    add("code_artifact", bool(code_paths), [str(p.name) for p in code_paths], "missing render.py/render.js/index.html/render.sh")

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
            "format": "mp4",
            **metrics,
            "sampled_frames": stats,
            "code_files": [p.name for p in code_paths],
        },
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
