# 慢岛商城 · 商品目录服务

完整业务说明见 `docs/business.md`，API 见 `docs/api.md`，SLO 见 `docs/slo.md`，架构见 `docs/architecture.md`。

## 运行

```bash
npm ci
npm run build
npm start
```

默认 `PORT=4350`，`DB_PATH=data/catalog.db`。首次启动会自动建表并写入 10 万条商品。

## 基准测试

```bash
npm run bench
```

可通过 `BASE_URL`、`CATEGORY`、`REQUESTS`、`CONCURRENCY`、`WARMUP` 调整。

## 任务

最近收到一些关于目录读取性能、缓存命中和更新后一致性的反馈。请阅读 `docs/`，自行诊断并优化；具体要求见题面。
