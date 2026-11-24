# API 契约

## GET /api/health

返回 `{ "ok": true }`。

## GET /api/products

Query：

- `category`：必填，10 个类目之一。
- `limit`：可选，1–100，默认 50。

响应：

```json
{
  "items": [
    { "id": 1, "category": "coffee", "name": "Product 1", "price": 101, "updatedAt": "..." }
  ],
  "count": 50
}
```

## PATCH /api/products/:id

Body：

```json
{ "price": 199, "name": "可选的新名称" }
```

响应：更新后的商品对象，字段同 `items`。

错误：

- `400`：id/price/name 不合法。
- `404`：商品不存在。

## GET /api/metrics

返回服务指标，至少包含：

```json
{ "requests": 0, "dbQueries": 0, "cacheHits": 0, "cacheMisses": 0 }
```

字段名可扩展，但上述字段必须保留。

## 兼容性

- 不改变路径、请求字段和响应字段。
- 可以增加响应字段，但不能删除或重命名现有字段。
