import csv
from pathlib import Path


def load_log():
    path = Path(__file__).resolve().parent / "data" / "can.log"
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _le16(data: bytes) -> int:
    return int.from_bytes(data[:2], "little", signed=False)


def _le16_signed(data: bytes) -> int:
    return int.from_bytes(data[:2], "little", signed=True)


def replay(wrap_ms: int = 4294967296, max_gap_ms: int = 300) -> dict:
    rows = load_log()
    frames = []
    for row in rows:
        raw = int(row["timestamp_ms"])
        frames.append({
            "timeMs": raw,
            "canId": row["can_id"],
            "dlc": int(row["dlc"]),
            "dataHex": row["data_hex"],
        })
    frames.sort(key=lambda frame: frame["timeMs"])
    speed = []
    brake = []
    steering = []
    for frame in frames:
        data = bytes.fromhex(frame["dataHex"])
        if frame["canId"] == "0x100" and len(data) >= 2:
            speed.append({"timeMs": frame["timeMs"], "value": round(_le16(data) * 0.01, 2)})
        elif frame["canId"] == "0x101" and data:
            brake.append({"timeMs": frame["timeMs"], "value": data[0]})
        elif frame["canId"] == "0x102" and len(data) >= 2:
            steering.append({"timeMs": frame["timeMs"], "value": round(_le16_signed(data) * 0.1, 2)})
    return {
        "wrapMs": wrap_ms,
        "maxGapMs": max_gap_ms,
        "frames": len(frames),
        "duplicates": 0,
        "wrapEvents": 0,
        "outOfOrder": 0,
        "timeline": frames,
        "signals": {"speed": speed, "brake": brake, "steering": steering},
        "alerts": [],
    }
