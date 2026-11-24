# M1｜图像核对：设计稿 vs 实现稿

附件是同一预约页面的两张 1440×900 截图：

- `reference.png`：设计参考。
- `implementation.png`：当前实现。

实现稿中**恰好有 8 处**与参考稿不一致。请在 15 分钟内找出全部差异，输出 `differences.json`。

## 输出格式

```json
{
  "differences": [
    {
      "id": "D1",
      "region": [x, y, width, height],
      "type": "layout",
      "expected": "参考稿应该是什么",
      "actual": "实现稿实际是什么",
      "severity": "high"
    }
  ]
}
```

`type` 取值：`layout`、`spacing`、`color`、`typography`、`text`、`missing`、`alignment`、`shape`、`icon`。

`region` 用参考图/实现图上的像素框 `[x, y, width, height]`，定位到具体元素或区域；不要只写“整体风格不同”。`severity` 取 `high` / `medium` / `low`。

## 评分

- 8 处差异按位置和类型匹配，计算 recall / precision / F1。
- F1 ≥ 70 视为通过；误报扣 precision，漏报扣 recall。
- 只报告你能在图中指出位置的差异；不要猜测看不到的交互。
