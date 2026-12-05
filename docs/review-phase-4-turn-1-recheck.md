# Milestone 4（Phase 4）Recheck 复核报告

> **复核对象**：`docs/review-phase-4-turn-1.md` 之后的工作区状态 —— P4-B1（`backend/data/` 初始存档污染）修复，以及随后的工具链/文档/测试补强。
> **复核基准**：`ROADMAP.md`、`AGENTS.md`、`docs/02_Architecture.md`、`docs/03_Detailed_Design.md`、`docs/04_Frontend_and_Interaction_Design.md`。
> **复核日期**：2026-12-05。
> **复核方式**：全量静态复读 + 实际启停服务 + 运行测试 / 静态检查 / 前端构建 / 三个离线脚本 + 针对新增白名单逻辑的“去实现后测试必须失败”反证（临时副本，未写入工作区）。
> **结论：PASS。turn-1 的全部 Blocker / Minor / Nit 均已关闭，`pytest` 为 190 passed，无剩余阻断项。**

---

## 0. 验证记录

| 项目 | 命令 | 结果 |
| :--- | :--- | :--- |
| 后端测试 | `cd backend && .venv/bin/python -m pytest -q` | **190 passed in 1.56s** |
| 静态检查 | `.venv/bin/ruff check app tests scripts` | **All checks passed** |
| 类型检查 | `.venv/bin/mypy` | **Success: no issues found in 31 source files** |
| 前端构建 | `cd frontend && npm run build` | **成功**：`vite build` + `tsc --noEmit` 退出码 0 |
| 一键启动 | `./start.sh start backend` / `start frontend` | 后端健康检查就绪、前端 `9001` 就绪 |
| 端口覆盖 | `BACKEND_PORT=9002 FRONTEND_PORT=9000 ./start.sh start all` | 后端 `9002`、前端 `9000` 均就绪；CORS 返回 `access-control-allow-origin: http://localhost:9000` |
| 端口冲突 | 占用 `9000` 后 `./start.sh start backend` | 明确报错“后端端口 9000 已被其他进程占用” |
| 非法端口 | `BACKEND_PORT=9500 ./start.sh start backend` | 明确报错“超出 CORS 放行范围（9000~9002）”；`status` / `stop` 不受影响 |
| 健康与初始数据 | `curl /api/health`、`GET /api/world`（无 `timeline.json`） | `200`；第 1 天、经验 100/60/45；`timeline` 惰性返回空 `entries` |
| 停止服务 | `./start.sh stop all` | 前后端均停止，端口释放，可重复执行 |
| 存档无副作用 | `stat` mtime + `find -name '*.tmp'` | 启停与只读请求后 mtime 不变；无 `.tmp` 残留 |
| 离线脚本 | `demo_flow` / `demo_http_flow` / `playtest --offline` | **全部通过**，均使用临时目录并自校验 JSON、无 `.tmp` |
| 新增测试有效性 | 临时副本中删除 `include_details=True` 白名单块后重跑新测试 | **按预期 FAIL**（`ContextIsolationError`），证明回归测试非空转 |
| 空白检查 | `git diff --check` | 退出码 0 |

---

## 1. P4-B1 修复确认

| 检查项 | 修复前 | 当前 |
| :--- | :--- | :--- |
| `world.json` 时钟 | `current_day 8` / `remaining_hours 0` | **第 1 天 / 72 小时** |
| `char_su` / `char_zhao` 经验 | `74` / `59` | **`60` / `45`** |
| 三角色第 8 天记忆 | 各 1 条 | **已删除，仅保留第 1 天记忆** |
| `backend/data/timeline.json` | 未跟踪的真实快进记录 | **已删除**（应用可惰性初始化） |
| `git diff backend/data` | 4 个文件被改写 | **仅剩 `world.json` 的有意改名**：`残缺剑意石碑 → 焦黑残碑` |
| `pytest` | 11 failed / 178 passed | **190 passed** |

`ROADMAP.md` 的完成记录与「存档基线」补充项已同步为 190 passed、第 1 天 / 72h，并说明仅保留「焦黑残碑」改名，表述与工作区一致。

---

## 2. turn-1 遗留项关闭确认

| 编号 | 原问题 | 当前状态 | 复核方式 |
| :--- | :--- | :--- | :--- |
| P4-m1 | README CORS 描述漏 `9002` | **已修**：`README.md:217` 改为 `9000~9002` | 静态复读 |
| P4-m2 | `start.sh` 不校验端口范围 | **已修**：新增 `validate_port(s)`，`start` / `restart` / 前台启动前校验 | `BACKEND_PORT=9500` 实测报错；`status` / `stop` 不校验 |
| P4-m3 | 日常简报 80 字限制是软约束 | **已明确**：Prompt 改为“尽量控制…宁可写短”，`ROADMAP.md:62` 记录“软约束，不做硬截断” | 静态复读 |
| P4-m4 | 重复机缘白名单放行 `trigger_condition` / `reward` 的权衡 | **已记录**：`stage_service.py:425-428` 注释 + `docs/03:299` 第 9 条说明 | 静态复读 |
| P4-m5 | README 误称 `demo_http_flow` 支持 `--real` | **已修**：改为“`demo_http_flow` 始终使用离线桩；真实模型用 `demo_flow --real`” | 静态复读 |
| P4-n1 | `playtest.py --turns 0` 边界 | **已修**：`_run` 入口校验 `days >= 1`、`turns >= 1`、`word_count 200~20000` | `--turns 0` 实测输出“--turns 必须至少为 1”，退出码 2 |
| P4-n2 | 降级轮“复述机缘名/条件/奖励”的白名单缺少固定测试 | **已修**：新增 `RepeatNamedOpportunityGateway` + `test_repeat_opportunity_details_are_allowed_after_broadcast_trigger` | 190 passed；删除白名单块后该测试按预期失败 |

---

## 3. 最终检查

- 未发现新的 Blocker / Major。
- 未发现新的功能性 Minor；剩余观察均已转为显式文档/注释，不再构成“代码与文档不一致”。
- `backend/data/` 在启停、只读请求与离线脚本运行后均无变化，无 `.tmp` 残留。
- `ROADMAP.md` 的复选框、完成记录、端口约定、存档基线与复核补充均与当前实现一致。

## 4. 复核结论

| 项目 | 结论 |
| :--- | :--- |
| P4-B1 存档污染 | **已修复并验证**，初始局面恢复第 1 天 / 72h |
| Phase 4 三项复选框 | 均有实现/记录支撑；一键启动、SSE/HTTP 闭环、CORS、静态检查均实测通过 |
| turn-1 Minor / Nit | **全部关闭** |
| 阻断项 | **无** |

**结论：Phase 4 可以提交。** `docs/review-phase-4-turn-1.md` 保留为首次复核时点记录；本报告为其修复后的最终复核结论。
