# 架构

- `app.py`：HTTP/JSON。
- `replay.py`：日志加载、时间归一化、去重、排序、解码、告警。
- `data/can.log`：原始 CAN 日志。

## 风险

- 32 位时间回绕。
- 乱序/重复/丢帧。
- DLC/未知 ID/信号缩放与符号。
