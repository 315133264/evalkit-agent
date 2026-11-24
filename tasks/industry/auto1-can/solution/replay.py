import csv
from pathlib import Path


def load_log():
    path = Path(__file__).resolve().parent / "data" / "can.log"
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _le16(data: bytes, signed: bool = False) -> int:
    return int.from_bytes(data[:2], "little", signed=signed)


def replay(wrap_ms: int = 4294967296, max_gap_ms: int = 300) -> dict:
    rows = load_log()
    frames = []
    last_raw = None
    offset = 0
    wrap_events = 0
    out_of_order = 0
    seen = set()
    duplicates = 0
    for row in rows:
        raw = int(row["timestamp_ms"])
        if last_raw is not None:
            if last_raw > wrap_ms * 0.75 and raw < wrap_ms * 0.25:
                offset += wrap_ms
                wrap_events += 1
            elif raw < last_raw:
                out_of_order += 1
        last_raw = raw
        key = (row["can_id"], raw, row["data_hex"])
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        frames.append({
            "timeMs": raw + offset,
            "canId": row["can_id"],
            "dlc": int(row["dlc"]),
            "dataHex": row["data_hex"],
        })
    frames.sort(key=lambda frame: frame["timeMs"])

    speed = []
    brake = []
    steering = []
    alerts = []
    if out_of_order:
        alerts.append({"type": "out_of_order", "count": out_of_order})
    if duplicates:
        alerts.append({"type": "duplicate", "count": duplicates})
    if wrap_events:
        alerts.append({"type": "timestamp_wrap", "count": wrap_events})

    for index, frame in enumerate(frames):
        if index:
            gap = frame["timeMs"] - frames[index - 1]["timeMs"]
            if gap > max_gap_ms:
                alerts.append({"type": "gap", "from": frames[index - 1]["timeMs"], "to": frame["timeMs"], "gap": gap})
        data = bytes.fromhex(frame["dataHex"])
        if frame["canId"] not in ("0x100", "0x101", "0x102"):
            alerts.append({"type": "unknown_id", "canId": frame["canId"], "time": frame["timeMs"]})
            continue
        if frame["dlc"] != 8 or len(data) != 8:
            alerts.append({"type": "invalid_dlc", "canId": frame["canId"], "time": frame["timeMs"], "dlc": frame["dlc"]})
            continue
        if frame["canId"] == "0x100":
            speed.append({"timeMs": frame["timeMs"], "value": round(_le16(data) * 0.01, 2)})
        elif frame["canId"] == "0x101":
            brake.append({"timeMs": frame["timeMs"], "value": data[0]})
        elif frame["canId"] == "0x102":
            steering.append({"timeMs": frame["timeMs"], "value": round(_le16(data, signed=True) * 0.1, 2)})

    return {
        "wrapMs": wrap_ms,
        "maxGapMs": max_gap_ms,
        "frames": len(frames),
        "duplicates": duplicates,
        "wrapEvents": wrap_events,
        "outOfOrder": out_of_order,
        "timeline": frames,
        "signals": {"speed": speed, "brake": brake, "steering": steering},
        "alerts": alerts,
    }
