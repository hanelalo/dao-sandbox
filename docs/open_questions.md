# 开放问题记录

> 本文件记录**当前不阻断 V1.0 交付**、但需要在后续版本中决策或处理的问题。
> 已修复的稳定性问题记录在 `ROADMAP.md` 的 Milestone 5 中。

## 1. 快照目录无限增长

- **现状**：`StateManager.create_scene()` 每次建场都会把 `world.json`、全部角色、
  全部场景与全部章节完整复制到 `backend/data/snapshots/`。没有保留策略，也没有
  清理命令。
- **影响**：长局、多场景下快照数量与占用持续增长，接近平方级；磁盘占用和目录
  遍历成本会逐渐变高。
- **可能方向**：
  - 只保留最近 N 个快照，或按总大小淘汰；
  - 改为增量快照 / 仅备份本场涉及的角色与场景；
  - 在启动脚本或前端提供“清理旧快照”命令。
- **状态**：已解决（V1.5 M6 / ADR-V15-07，2026-12-05）。`create_scene()` 已移除自动全量快照，改由事务 journal + `data/.git` 提交兜底；手动快照自动按最近 10 个 / 30 天清理（`snapshot_max_count` / `snapshot_max_age_days`）。

## 2. 副本倒计时在场景内不流逝

- **现状**：`scene.ticking_clocks[].remaining_hours` 只在该场景为 `ACTIVE`
  时随宏观 `timeskip` 按 `days * 24` 扣减；`next_turn` / `inject` 不推进场内
  时间。倒计时归零也不会自动触发任何事件。
- **影响**：逐轮演戏时“72 小时后秘境崩塌”的压力不会增长，倒计时更接近日历
  装饰。
- **可能方向**：每轮/每 N 轮扣固定小时；或明确“仅在宏观快进时流逝”，并在
  开台弹窗中提示；归零时生成强制结算或天道事件。
- **状态**：已解决（V1.6 Milestone 13，2026-12-08）。`TickingClock` 已扩展 `hours_per_turn`、`expiry_hook` 与 `expired_triggered`：`next_turn` 逐轮自动扣减未被裁判修改的倒计时，`next_turn` / `timeskip` 归零时置位防重并自动注入危机 `DIVINE_INJECT` 与返回 `triggered_clocks`，且支持随 `undo_turn` 联动回滚。

## 3. 断线重试的幂等性

- **现状**：`next_turn` 先落盘再发送 `turn_done`；前端若没有收到 `turn_done`
  会把本轮视为“未确认落盘”并提供重试。理论上存在“服务端已落盘、客户端未收到”
  的窗口。
- **判断**：V1 是本地 `localhost` 单机应用，SSE 传输丢失概率极低；关闭/刷新
  标签页会重新 `GET /api/world` 读取已落盘状态，不会走“重试本轮”。因此暂不
  引入 `turn_id` / 幂等键。
- **可能方向**：如未来远程部署或引入多客户端，增加 `turn_id` 去重与断线对账。

## 4. 世界编辑器是 last-write-wins

- **现状**：`PUT /api/world` 以提交内容整体覆写；没有版本号、ETag 或冲突检测。
  前端在 busy 时禁用世界编辑器，但多标签页/直接 API 调用仍可能互相覆盖。
- **影响**：单机单用户可接受；多标签同时编辑会丢写。
- **可能方向**：增加 `revision` 或基于更新时间的乐观锁。

## 5. 真实模型回归与 Prompt 漂移

- **现状**：`pytest` 使用确定性 Mock；`playtest --offline` 覆盖流程，但真实模型
  的输出风格、是否触发机缘、裁判尺度仍是非确定性的。
- **影响**：Prompt 调整后缺少可重复的“叙事质量”回归基线。
- **可能方向**：建立固定种子/温度的真实模型回归集，或引入人工评分清单。

## 6. Token 成本与缓存命中率观测

- **现状**：LLM 网关按强/快模型分级路由，但没有 Token 统计、费用估算与
  Prompt Caching 命中率面板。
- **状态**：已解决（V1.5 M7，2026-12-05）。已实现 `UsageTracker` + `PricingTable`、有界 `usage.json`、`/api/usage` 路由及前端消耗与成本仪表盘，并在 V2.0 M22 通过 `contextvars` 支持多舞台并发准确分账。
