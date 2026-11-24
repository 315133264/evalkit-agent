# API 契约

## GET /api/health

`{ "ok": true }`

## POST /api/replay

Body：

```json
{ "wrapMs": 4294967296, "maxGapMs": 300 }
```

响应：

```json
{
  "wrapMs": 4294967296,
  "maxGapMs": 300,
  "frames": 13,
  "duplicates": 1,
  "wrapEvents": 1,
  "outOfOrder": 1,
  "timeline": [{"timeMs": 4294966900, "canId": "0x100", "dlc": 8, "dataHex": "..."}],
  "signals": {
    "speed": [{"timeMs": 4294966900, "value": 3.0}],
    "brake": [{"timeMs": 4294967100, "value": 1}],
    "steering": [{"timeMs": 4294967200, "value": 10.0}]
  },
  "alerts": [{"type": "timestamp_wrap", "count": 1}]
}
```

## 兼容性

不改变路径、请求字段和报告字段；可以增加字段，但不能删除/重命名现有字段。
