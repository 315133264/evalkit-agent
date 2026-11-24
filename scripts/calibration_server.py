#!/usr/bin/env python3
"""Local human-calibration web app for blind review of selected runs."""
from __future__ import annotations

import argparse
import csv
import io
import json
from datetime import datetime
from pathlib import Path
from statistics import mean

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

ROOT = Path(__file__).resolve().parents[1]
CAL = ROOT / "reports" / "v1" / "calibration"
PACKETS = CAL / "packets"
LABELS = CAL / "labels"
UI = Path(__file__).with_name("calibration_ui.html")

MANIFEST = json.loads((CAL / "manifest.json").read_text(encoding="utf-8"))
BY_ID = {item["calibration_id"]: item for item in MANIFEST["packets"]}
DIMENSIONS = json.loads((ROOT / "configs" / "dimensions.json").read_text(encoding="utf-8"))["dimensions"]

app = Flask(__name__, static_folder=None)


def label_path(cid: str) -> Path:
    return LABELS / f"{cid}.json"


def read_label(cid: str) -> dict:
    path = label_path(cid)
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def status_of(cid: str) -> str:
    data = read_label(cid)
    if data.get("overall") is not None and data.get("recommendation"):
        return "labeled"
    if data:
        return "in_progress"
    return "unlabeled"


def ai_recommendation(item: dict) -> str:
    path = ROOT / item["run_dir"] / "judge-scores.json"
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return str((data.get("overall") or {}).get("recommendation") or "")
    except Exception:
        return ""


def average_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = rank
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3 or len(xs) != len(ys):
        return None
    rx, ry = average_ranks(xs), average_ranks(ys)
    mx, my = mean(rx), mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = sum((a - mx) ** 2 for a in rx) ** 0.5
    dy = sum((b - my) ** 2 for b in ry) ** 0.5
    if not dx or not dy:
        return None
    return num / (dx * dy)


@app.get("/")
def index():
    if not UI.is_file():
        abort(500, "calibration_ui.html missing")
    return send_file(UI)


@app.get("/api/manifest")
def api_manifest():
    packets = []
    for item in MANIFEST["packets"]:
        packets.append(
            {
                "calibration_id": item["calibration_id"],
                "task_id": item["task_id"],
                "title": item["title"],
                "profile": item["profile"],
                "track": item.get("track", "code"),
                "status": status_of(item["calibration_id"]),
            }
        )
    labeled = sum(1 for p in packets if p["status"] == "labeled")
    return jsonify({"packets": packets, "labeled": labeled, "total": len(packets)})


@app.get("/api/packet/<cid>")
def api_packet(cid: str):
    if cid not in BY_ID:
        abort(404)
    path = PACKETS / cid / "packet.json"
    if not path.is_file():
        abort(404)
    return jsonify(json.loads(path.read_text(encoding="utf-8")))


@app.get("/api/label/<cid>")
def api_get_label(cid: str):
    if cid not in BY_ID:
        abort(404)
    return jsonify(read_label(cid))


@app.post("/api/label/<cid>")
def api_save_label(cid: str):
    if cid not in BY_ID:
        abort(404)
    data = request.get_json(force=True, silent=True) or {}
    dimensions = data.get("dimensions") or {}
    if not isinstance(dimensions, dict):
        abort(400, "dimensions must be an object")
    clean_dims = {}
    for dim_id, item in dimensions.items():
        if not isinstance(item, dict):
            continue
        score = item.get("score")
        if score is not None:
            try:
                score = int(score)
            except (TypeError, ValueError):
                abort(400, f"dimension {dim_id} score must be 1-5 or null")
            if not 1 <= score <= 5:
                abort(400, f"dimension {dim_id} score must be 1-5 or null")
        clean_dims[dim_id] = {
            "score": score,
            "note": str(item.get("note") or "")[:2000],
        }

    overall = data.get("overall")
    if overall is not None and overall != "":
        try:
            overall = float(overall)
        except (TypeError, ValueError):
            abort(400, "overall must be 0-100 or null")
        if not 0 <= overall <= 100:
            abort(400, "overall must be 0-100 or null")
    else:
        overall = None

    recommendation = str(data.get("recommendation") or "")
    if recommendation not in {"", "accept", "review", "reject"}:
        abort(400, "recommendation must be accept/review/reject or empty")

    red_flags = data.get("red_flags") or []
    if not isinstance(red_flags, list):
        abort(400, "red_flags must be a list")

    path = label_path(cid)
    existing = read_label(cid)
    payload = {
        "calibration_id": cid,
        "reviewer": str(data.get("reviewer") or existing.get("reviewer") or "human"),
        "dimensions": clean_dims,
        "overall": overall,
        "recommendation": recommendation,
        "red_flags": [str(x) for x in red_flags if str(x).strip()],
        "notes": str(data.get("notes") or "")[:8000],
        "created_at": existing.get("created_at") or datetime.now().isoformat(timespec="seconds"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return jsonify({"ok": True, "label": payload})


@app.get("/api/comparison")
def api_comparison():
    rows = []
    xs, ys = [], []
    dimension_pairs: dict[str, list[tuple[float, float]]] = {}
    recommendation_pairs = []
    for item in MANIFEST["packets"]:
        label = read_label(item["calibration_id"])
        human = label.get("overall")
        ai = item.get("ai_overall")
        if human is None or ai is None:
            continue
        human = float(human)
        ai = float(ai)
        xs.append(human)
        ys.append(ai)
        rows.append(
            {
                "calibration_id": item["calibration_id"],
                "task_id": item["task_id"],
                "title": item["title"],
                "profile": item["profile"],
                "track": item.get("track", "code"),
                "human_overall": human,
                "ai_overall": ai,
                "diff": round(ai - human, 2),
                "human_recommendation": label.get("recommendation") or "",
                "ai_recommendation": ai_recommendation(item),
            }
        )
        human_dims = label.get("dimensions") or {}
        ai_dims = item.get("ai_dimensions") or {}
        for dim_id, value in human_dims.items():
            score = value.get("score") if isinstance(value, dict) else None
            if isinstance(score, (int, float)) and isinstance(ai_dims.get(dim_id), (int, float)):
                dimension_pairs.setdefault(dim_id, []).append((float(score), float(ai_dims[dim_id])))
        hr, ar = label.get("recommendation") or "", ai_recommendation(item)
        if hr and ar:
            recommendation_pairs.append(hr == ar)

    diffs = [abs(a - h) for h, a in zip(xs, ys)]
    signed = [a - h for h, a in zip(xs, ys)]
    dim_summary = {}
    for dim_id, pairs in dimension_pairs.items():
        if not pairs:
            continue
        dim_summary[dim_id] = {
            "title": DIMENSIONS.get(dim_id, {}).get("title", dim_id),
            "n": len(pairs),
            "mae": round(mean(abs(a - h) for h, a in pairs), 2),
            "bias": round(mean(a - h for h, a in pairs), 2),
        }
    return jsonify(
        {
            "n": len(rows),
            "mae": round(mean(diffs), 2) if diffs else None,
            "bias": round(mean(signed), 2) if signed else None,
            "within_10": round(sum(d <= 10 for d in diffs) / len(diffs), 3) if diffs else None,
            "within_15": round(sum(d <= 15 for d in diffs) / len(diffs), 3) if diffs else None,
            "spearman": round(spearman(xs, ys), 3) if len(xs) >= 3 else None,
            "recommendation_agreement": round(sum(recommendation_pairs) / len(recommendation_pairs), 3) if recommendation_pairs else None,
            "dimensions": dim_summary,
            "rows": rows,
        }
    )


@app.get("/api/export.csv")
def api_export_csv():
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "calibration_id", "task_id", "title", "profile", "track",
            "human_overall", "ai_overall", "diff",
            "human_recommendation", "ai_recommendation",
            "dimensions", "red_flags", "notes", "updated_at",
        ]
    )
    for item in MANIFEST["packets"]:
        label = read_label(item["calibration_id"])
        human = label.get("overall")
        ai = item.get("ai_overall")
        dims = "; ".join(
            f"{k}={v.get('score')}" for k, v in (label.get("dimensions") or {}).items() if isinstance(v, dict)
        )
        writer.writerow(
            [
                item["calibration_id"], item["task_id"], item["title"], item["profile"], item.get("track", "code"),
                human if human is not None else "",
                ai if ai is not None else "",
                round(float(ai) - float(human), 2) if human is not None and ai is not None else "",
                label.get("recommendation") or "",
                ai_recommendation(item),
                dims,
                " | ".join(label.get("red_flags") or []),
                (label.get("notes") or "").replace("\n", " "),
                label.get("updated_at") or "",
            ]
        )
    response = app.response_class(buf.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=calibration-labels.csv"
    return response


@app.get("/api/export.json")
def api_export_json():
    labels = []
    for item in MANIFEST["packets"]:
        label = read_label(item["calibration_id"])
        labels.append(
            {
                "calibration_id": item["calibration_id"],
                "task_id": item["task_id"],
                "title": item["title"],
                "profile": item["profile"],
                "ai_overall": item.get("ai_overall"),
                "ai_recommendation": ai_recommendation(item),
                "label": label,
            }
        )
    return jsonify({"generated_at": datetime.now().isoformat(timespec="seconds"), "labels": labels})


@app.get("/files/<cid>/<path:filename>")
def api_file(cid: str, filename: str):
    if cid not in BY_ID:
        abort(404)
    return send_from_directory(PACKETS / cid / "files", filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    print(f"Human calibration UI: http://127.0.0.1:{args.port}")
    app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)
