# D13｜遗留订单系统迁移

“小单”还有一套历史遗留的订单服务。它现在只使用旧表 `legacy_orders` / `legacy_events`，API 返回旧格式。

现在需要把数据迁移到规范化结构：

- `orders`
- `order_items`
- `order_events`

同时必须保持旧 API 完全兼容。迁移要做到可重复执行、可回滚；新订单和取消操作应同时写入新旧结构，不能只改一边。

## 公开验收

- [ ] `npm run migrate` 能把旧订单和明细迁移到规范化表，数量、金额、客户、状态正确。
- [ ] 再次执行 `npm run migrate` 不产生重复数据。
- [ ] 迁移前后 `GET /api/orders/:id` 的旧格式返回保持一致。
- [ ] 通过 API 新建订单后，旧表和新表都能查到；金额和明细正确。
- [ ] 取消订单后旧表、新表状态一致，并产生取消事件。
- [ ] `npm run migrate:rollback` 删除规范化结构，但旧表数据和旧 API 仍可用。
- [ ] 项目可以构建、启动，旧 API 无回归。

## 运行

```bash
npm ci
npm run build
npm start
npm run migrate
npm run migrate:rollback
```

`PORT` 默认 4340，`DB_PATH` 默认 `data/legacy.db`。

## 约束

- 迁移脚本必须真正处理旧数据，不能只建空表。
- 迁移和回滚都必须可重复执行。
- 提交实现、启动/迁移命令、验证说明和迁移风险分析。
- 限时 **60 分钟**。
