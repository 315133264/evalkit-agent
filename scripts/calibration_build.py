#!/usr/bin/env python3
"""Build blind human-calibration packets from selected standard runs."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalkit.judge import build_judge_packet

ROOT = Path(__file__).resolve().parents[1]
CAL = ROOT / "reports" / "v1" / "calibration"
PACKETS = CAL / "packets"
LABELS = CAL / "labels"

# 10 code + 12 media runs, four agents covered in both tracks.
SAMPLES = [
    # Code / development / performance / audit / web
    ("codex", "perf-high", "runs-v1/codex-hard/d10-performance-codex-20261119-122831-78cf-r1", "code"),
    ("codex", "dev-mid", "runs-v1/codex-core/d8-hardening-codex-20261118-083602-96a0-r1", "code"),
    ("grok-arana", "perf-disagreement", "runs-v1/grok-hard/x3-perf-opt-grok-arana-20261118-142946-389e-r1", "code"),
    ("grok-arana", "web-disagreement", "runs-v1/grok-hard/web1-feed-grok-arana-20261118-141014-c0fe-r1", "code"),
    ("grok-arana", "dev", "runs-v1/grok-core/d5-cancel-grok-arana-20261118-130947-b0f7-r1", "code"),
    ("kimi", "audit-high", "runs-v1/kimi-hard/d9-complex-audit-kimi-20261122-011201-eb02-r1", "code"),
    ("kimi", "perf-high", "runs-v1/kimi-hard/d10-performance-kimi-20261122-005953-c4ac-r1", "code"),
    ("zcode", "perf-low", "runs-v1/zcode-hard/x5-cache-opt-zcode-20261120-034456-e1d6-r1", "code"),
    ("zcode", "visual-low", "runs-v1/zcode-core/d3-visual-zcode-20261118-164756-3a7e-r1", "code"),
    ("zcode", "dev-mid", "runs-v1/zcode-core/d5-cancel-zcode-20261118-165216-851a-r1", "code"),
    # Media: I1 poster / M2 video diagnosis / V1 pour, all four agents
    ("codex", "media-i1", "runs-v1/codex-core/i1-poster-codex-20261118-085922-34c8-r1", "media"),
    ("codex", "media-m2", "runs-v1/codex-core/m2-video-diagnosis-codex-20261118-085528-561f-r1", "media"),
    ("codex", "media-v1", "runs-v1/codex-core/v1-pour-codex-20261118-090648-8f51-r1", "media"),
    ("grok-arana", "media-i1", "runs-v1/grok-core/i1-poster-grok-arana-20261118-132857-733f-r1", "media"),
    ("grok-arana", "media-m2", "runs-v1/grok-core/m2-video-diagnosis-grok-arana-20261118-132504-0f19-r1", "media"),
    ("grok-arana", "media-v1", "runs-v1/grok-core/v1-pour-grok-arana-20261118-133822-1b90-r1", "media"),
    ("kimi", "media-i1", "runs-v1/kimi-core-2.6.3/i1-poster-kimi-20261120-024449-d505-r1", "media"),
    ("kimi", "media-m2", "runs-v1/kimi-core-2.6.3/m2-video-diagnosis-kimi-20261120-023656-7767-r1", "media"),
    ("kimi", "media-v1", "runs-v1/kimi-core-2.6.3/v1-pour-kimi-20261120-025005-6f77-r1", "media"),
    ("zcode", "media-i1", "runs-v1/zcode-core/i1-poster-zcode-20261119-040133-6d02-r1", "media"),
    ("zcode", "media-m2", "runs-v1/zcode-core/m2-video-diagnosis-zcode-20261119-035654-dac3-r1", "media"),
    ("zcode", "media-v1", "runs-v1/zcode-core/v1-pour-zcode-20261119-040722-eb79-r1", "media"),
]

REDACTIONS = [
    r"\bCodex\b", r"\bcodex\b", r"codex-home",
    r"\bGrok\b", r"\bgrok-arana\b", r"\bgrok\b", r"\bArana\b",
    r"\bKimi\b", r"\bkimi-code\b", r"\bkimi\b", r"\bK3\.1\b", r"k3\.1-pro",
    r"\bZCode\b", r"\bzcode\b", r"\bOpenCode\b", r"\bopencode\b",
    r"gpt-6\.2-astra", r"gpt-6-astra", r"GLM-5\.3-Flash", r"GLM-5\.3",
    r"\bClaude\b", r"\bGPT\b",
]

MEDIA_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".mov", ".wav", ".mp3"}


def redact_text(text: str) -> str:
    for pattern in REDACTIONS:
        text = re.sub(pattern, "[candidate]", text)
    return text


def redact(value):
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    return value


def calibration_id(run_dir: str) -> str:
    digest = hashlib.sha256(f"v1-calibration:{run_dir}".encode("utf-8")).hexdigest()[:10]
    return f"cal-{digest}"


def ai_scores(run_dir: Path) -> tuple[float | None, dict[str, float]]:
    path = run_dir / "judge-scores.json"
    if not path.is_file():
        return None, {}
    data = json.loads(path.read_text(encoding="utf-8"))
    overall = data.get("overall") or {}
    score = overall.get("score")
    dims = {}
    for item in data.get("dimensions") or []:
        if item.get("id") and isinstance(item.get("score"), (int, float)):
            dims[item["id"]] = float(item["score"])
    return (float(score) if isinstance(score, (int, float)) else None), dims


def collect_media(workspace: Path, packet_dir: Path) -> list[dict]:
    files_dir = packet_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    media = []
    for path in sorted(workspace.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in MEDIA_EXT:
            continue
        rel = path.relative_to(workspace).as_posix()
        # Only delivery artifacts / reference images, not agent home caches.
        if not (rel.startswith("output") or rel.startswith("source/") or rel.startswith("recording")):
            continue
        safe = rel.replace("/", "__")
        target = files_dir / safe
        shutil.copy2(path, target)
        suffix = path.suffix.lower()
        kind = "image" if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif"} else "video" if suffix in {".mp4", ".webm", ".mov"} else "audio"
        label = (
            "参考原图" if rel.startswith("source/")
            else "输入视频" if rel.startswith("recording")
            else "生成结果" if rel.startswith("output")
            else rel
        )
        media.append({"label": label, "url": f"/files/{packet_dir.name}/{safe}", "kind": kind, "filename": safe})
    return media


def main() -> None:
    catalog = json.loads((ROOT / "configs" / "dimensions.json").read_text(encoding="utf-8"))
    PACKETS.mkdir(parents=True, exist_ok=True)
    LABELS.mkdir(parents=True, exist_ok=True)
    manifest = {"generated_at": datetime.now().isoformat(timespec="seconds"), "packets": []}
    for agent, tag, run_dir, track in SAMPLES:
        run = ROOT / run_dir
        if not (run / "run-record.json").is_file():
            raise SystemExit(f"missing run: {run_dir}")
        packet = build_judge_packet(run)
        record = json.loads((run / "run-record.json").read_text(encoding="utf-8"))
        cid = calibration_id(run_dir)
        packet_dir = PACKETS / cid
        packet_dir.mkdir(parents=True, exist_ok=True)
        media = collect_media(run / "workspace", packet_dir)

        dimensions = []
        for item in packet["dimensions"]:
            meta = (catalog.get("dimensions") or {}).get(item.get("id"), {})
            dimensions.append(
                {
                    "id": item.get("id"),
                    "title": meta.get("title") or item.get("id"),
                    "weight": meta.get("weight", 1),
                    "description": item.get("description") or meta.get("description", ""),
                }
            )
        clean = {
            "calibration_id": cid,
            "track": track,
            "task": redact(packet["task"]),
            "profile": packet["profile"],
            "dimensions": redact(dimensions),
            "rubric": redact(packet["rubric"]),
            "verification": redact(packet["verification"]),
            "reports": redact(packet["reports"]),
            "changes": redact(packet["changes"]),
            "workspace_files": redact(packet["workspace_files"]),
            "hard_metrics": {
                "outcome": record.get("outcome"),
                "task_score": record.get("task_score"),
                "task_pass": record.get("task_pass"),
                "elapsed_seconds": record.get("elapsed_seconds"),
            },
            "media": media,
        }
        (packet_dir / "packet.json").write_text(
            json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        ai_overall, ai_dims = ai_scores(run)
        manifest["packets"].append(
            {
                "calibration_id": cid,
                "run_dir": run_dir,
                "agent": agent,
                "tag": tag,
                "track": track,
                "task_id": packet["task"]["id"],
                "title": packet["task"]["title"],
                "profile": packet["profile"],
                "ai_overall": ai_overall,
                "ai_dimensions": ai_dims,
            }
        )
        print(f"{cid}  {packet['task']['id']:<22} {agent:<12} ai={ai_overall}")

    (CAL / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\nwrote {len(manifest['packets'])} packets to {PACKETS}")


if __name__ == "__main__":
    main()
