# Milestone 4（Phase 4）端到端联调与首次试玩 Review 报告

> **复核对象**：当前工作区未提交内容（Phase 4）—— `README.md`、`start.sh`、`backend/scripts/playtest.py`、`backend/tests/test_phase4_integration.py`、SSE 并发/失败不落盘测试、三份 Prompt 校准、端口迁移，以及 `backend/data/` 与 `ROADMAP.md` 的完成记录。
> **复核基准**：`ROADMAP.md`、`AGENTS.md`、`docs/02_Architecture.md`、`docs/03_Detailed_Design.md`、`docs/04_Frontend_and_Interaction_Design.md`。
> **复核日期**：2026-12-05。
> **复核方式**：逐文件静态审查 + 实际运行后端测试 / `ruff` / `mypy` / 前端构建 / 离线 playtest；另用临时副本验证“恢复 HEAD 初始存档后测试转绿”，未修改任何工作区文件。
> **结论：FAIL（代码改动本身无阻断缺陷，但 `backend/data/` 初始存档被一次真实试玩污染：开局从第 1 天变成第 8 天、毒瘴时钟归零、角色经验与记忆被改写，导致 11 项测试失败。修复存档后可转 PASS）。**
> **后续状态**：上述问题及本文 Minor/Nit 均已修复，最终结论见 [`docs/review-phase-4-turn-1-recheck.md`](./review-phase-4-turn-1-recheck.md)（190 passed，PASS）。

---

## 0. 验证记录

| 项目 | 命令 | 结果 |
| :--- | :--- | :--- |
| 后端测试（当前工作区） | `cd backend && .venv/bin/python -m pytest -q` | **11 failed, 178 passed in 1.59s** |
| 后端测试（临时副本 + HEAD 初始存档） | 同上 | **189 passed in 1.73s** |
| 静态检查 | `cd backend && .venv/bin/ruff check app tests scripts` | **All checks passed** |
| 类型检查 | `cd backend && .venv/bin/mypy` | **Success: no issues found in 31 source files** |
| 前端构建 | `cd frontend && npm run build` | **成功**：`vite build` + `tsc --noEmit` 退出码 0 |
| 离线完整试玩 | `cd backend && .venv/bin/python -m scripts.playtest --offline --data-dir /tmp/... --turns 4` | **退出码 0**：日常 → 秘境 4 轮 → 注入 → 结算/蜕变 → 成文 → 校验通过 |
| 存档污染检查 | `git status --short backend/data`、`stat` mtime | tracked 4 个文件被修改 + `timeline.json` 未跟踪；mtime 均为 `12-05 08:02` |

当前工作区的 11 项失败全部集中在依赖初始存档的测试：

```text
tests/test_api.py::test_world_overview_and_patches
tests/test_api.py::test_inject_settle_and_timeskip_flow
tests/test_phase4_integration.py::test_full_loop_timeskip_stage_settle_writer
tests/test_schemas.py::test_initial_world_json_is_valid
tests/test_services_daily.py::test_timeskip_updates_clock_experience_and_timeline
tests/test_services_daily.py::test_timeskip_prompts_never_include_hidden_truth_or_secret_items
tests/test_services_daily.py::test_daily_prompt_allows_revealed_secret_in_memory
tests/test_services_daily.py::test_daily_allows_globally_public_hidden_opportunity_name
tests/test_services_daily.py::test_daily_memory_opportunity_name_requires_revealed_phrases
tests/test_services_daily.py::test_short_timeskip_accumulates_without_premature_lock
tests/test_services_daily.py::test_timeskip_skips_dead_characters_and_appends_entries
```

典型断言：

```text
E  assert 8 == 1          # test_initial_world_json_is_valid: world.clock.current_day
E  assert 38 == 31        # daily timeskip 30 天后应为第 31 天
```

---

## 1. 结论摘要

| 严重度 | 数量 | 说明 |
| :--- | :--- | :--- |
| Blocker | 1 | `backend/data/` 初始存档被真实试玩写入，导致 11 项测试失败、初始局面不可用 |
| Minor | 4 | README CORS 范围描述、`start.sh` 端口范围未校验、日常简报 80 字约束未生效、重复机缘白名单放宽的权衡 |
| 文档一致性 | 1 | `ROADMAP.md` 完成记录“所有改动均未污染 `backend/data/` 初始存档”与当前工作区不符 |

Phase 4 的三项复选框（并发锁联调、README、真实试玩与 Prompt 校准）均有对应实现或记录；代码与测试本身未发现阻断性缺陷。唯一阻断项是存档污染，属于**提交前必须清理**的工作区状态问题。

---

## 2. Blocker 问题

### [Blocker] P4-B1：`backend/data/` 初始存档被一次真实试玩覆盖，初始局面与测试基线失效

**位置**

- `backend/data/world.json:17-23`：`current_day` 变为 `8`，`time_desc` 变为 `第8天 戌时`，`clk_realm_collapse.remaining_hours` 变为 `0`
- `backend/data/characters/char_su.json:27`：`exp_progress` 由 `60` 变为 `74`
- `backend/data/characters/char_zhao.json:26`：`exp_progress` 由 `45` 变为 `59`
- `backend/data/characters/char_lin.json:48`、`char_su.json:50`、`char_zhao.json:49`：各新增一条「第8天·日常」记忆
- `backend/data/timeline.json`（未跟踪）：包含一条 `start_day: 1 / end_day: 8` 的真实模型日常快进记录，`created_at: 2026-12-05T00:02:06Z`

**证据**

- 上述 5 个文件的 mtime 均为 `12-05 08:02`，与 `timeline.json` 的 `created_at`（本地 08:02）吻合，说明是同一次 7 天快进造成的写入。
- 测试夹具 `backend/tests/conftest.py:39-55` 的 `temp_state` 直接复制 `backend/data/`；因此污染会直接放大为 11 项测试失败。
- 在临时副本中仅把 `world.json` / `characters/*.json` 恢复为 HEAD 版本并删除 `timeline.json` 后，同一份代码 **189 passed**，证明失败与代码无关，纯属存档污染。

**影响**

1. **DoD 不成立**：`ROADMAP.md` Milestone 4 记录“`pytest -v` 189 passed”，当前工作区实际为 178 passed / 11 failed。
2. **初始剧本不可玩**：若直接提交，新克隆的存档开局即为第 8 天、毒瘴时钟已归零、角色经验与记忆已被改写；README §3「第一次试玩」与 §6「重开一局」都会从错误基线开始。
3. **重置指引失效**：`README.md:185` 建议 `git checkout -- backend/data` 重置，但若污染被提交，该命令只会恢复到被污染的“初始存档”。

**根因**

`scripts/playtest.py` 本身有保护：`--data-dir` 指向非空目录时直接拒绝（`playtest.py:113-114`），默认还使用临时目录。因此污染不是该脚本直接写入 `backend/data/`，而最可能是**通过默认数据目录启动的后端**执行了一次 7 天快进（浏览器联调或另一次真实运行）。这与 `ROADMAP.md` 完成记录中“所有改动均未污染 `backend/data/` 初始存档”的声明矛盾。

**建议修复**

保留本 Phase 有意为之的内容（世界物品名 `残缺剑意石碑 → 焦黑残碑`，见 `ROADMAP.md` 联调修复记录），其余回滚：

1. `backend/data/world.json`
   - `clock.current_day` → `1`
   - `clock.time_desc` → `第1天 戌时`
   - `ticking_clocks[0].remaining_hours` → `72`
   - 保留 `key_items` 中的「焦黑残碑」改名（以及可选的 `secret_keywords` 格式化）。
2. `backend/data/characters/char_lin.json`：删除「第8天·日常」记忆（`exp_progress` 保持 `100`）。
3. `backend/data/characters/char_su.json`：删除「第8天·日常」记忆，`exp_progress` → `60`。
4. `backend/data/characters/char_zhao.json`：删除「第8天·日常」记忆，`exp_progress` → `45`。
5. 删除未跟踪的 `backend/data/timeline.json`（或重置为无条目的初始文件）。
6. `revealed_phrases: []` 是 schema 默认值（`backend/app/schemas/character.py:81`），可保留也可删除，无行为差异。
7. 修复后重跑 `cd backend && .venv/bin/python -m pytest -q`，确认 **189 passed** 再提交；同时更新 `ROADMAP.md` 完成记录，避免“未污染”表述继续与事实不符。

> 若确实想把这次真实试玩结果作为演示存档保留，应放到 `backend/data/` 之外的独立目录（并加入 `.gitignore`），不要覆盖唯一初始剧本。

---

## 3. Minor 问题

### [Minor] P4-m1：README 的 CORS 描述漏掉 `9002`

**位置**：`README.md:217`

正文写“后端 CORS 放行 `localhost` / `127.0.0.1` 的 `9000` 与 `9001`”，但 `backend/app/main.py:24-29` 实际放行 `9000`、`9001`、`9002`。补上 `9002` 即可，与 `ROADMAP.md` 端口约定保持一致。

### [Minor] P4-m2：`start.sh` 不校验 `9000~9002` 端口范围

**位置**：`start.sh:10-12`、`README.md:30-34`

文档约定覆盖范围是 `9000~9002`，但脚本接受任意 `BACKEND_PORT` / `FRONTEND_PORT`。若用户把前端设到范围外（例如 `FRONTEND_PORT=8080`），浏览器 Origin 不在 CORS 白名单内，请求会被浏览器拦截，而错误信息只会表现为“无法连接后端”，排查成本较高。建议在启动入口校验：

- `BACKEND_PORT` / `FRONTEND_PORT` 必须在 `9000~9002`；
- 或明确报错“超出 CORS 放行范围，请同步修改 `ALLOWED_ORIGINS`”。

### [Minor] P4-m3：`daily_brief.j2` 的「80 字以内」约束未被实际遵守

**位置**：`backend/app/prompts/daily_brief.j2:45`，对照 `backend/data/timeline.json`

本轮新增“严格控制在 1~2 句、80 字以内”，但真实模型产出（例如赵无极的简报）约 90~110 字，且 `DailyBriefOutput` 没有长度校验，约束只是弱提示。建议二选一：

- 接受它只是软约束，并在文档中不要把它描述为已生效的限制；或
- 在 schema / `DailyService` 落盘前增加长度校验与重试（注意不要让超长直接导致整次快进失败）。

### [Minor] P4-m4：重复机缘降级放宽了裁判白名单到 `trigger_condition` / `reward`

**位置**：`backend/app/services/stage_service.py:425-447`（`include_details=True`）

为了让“重复触发”降级后的裁判叙事不会因信息隔离安检再次整轮失败，白名单现在放行已触发机缘的名称、触发条件与奖励原文。触发轮本身已经允许这些细节，逻辑上自洽；但 `trigger_condition` / `reward` 是偏“规则文案”的文本，若在意裁判复述规则腔调，可考虑只放行 `opportunity.name`，并把细节改写交给 Prompt 约束。非阻断，记录权衡即可。

### [Nit] P4-n1：`playtest.py` 对 `--turns 0` 的边界处理

**位置**：`backend/scripts/playtest.py:275-283`、`playtest.py:299`

`--turns 0` 时 `_run_turns` 不执行，但 `_verify` 仍断言场景中存在 `DIVINE_INJECT`，脚本会以失败收尾。建议给 `--turns` 加 `choices`/最小值约束（至少 1），或在 `turns == 0` 时跳过注入断言。默认值 4 不受影响。

---

## 4. 已确认正确的部分

- **重复机缘降级**：`stage_service.py:185-193` 先 `_normalize_repeat_opportunity` 再 `validate_triggered_opportunity`；未知 ID 仍硬性 422，已触发 ID 降级为普通叙事并记 warning，`test_hidden_opportunity_cannot_trigger_twice` 与新集成测试覆盖到位。
- **Prompt 校准**：`character_system.j2` 的“禁止主动让步 / 每轮必须改变局势”、`referee_resolve.j2` 的“无主角光环 / 伤势持续 / 机缘名仅在触发后出现”、`daily_brief.j2` 的长度提示均与 `ROADMAP.md` 记录一致；`triggered_opportunity_ids` 只传入唯一渲染点，`test_prompts.py` 已断言。
- **端口迁移完整**：前端默认值、`frontend/.env.example`、`vite.config.ts`、CORS、错误提示、README / AGENTS 均已从 `8000/3000` 切到 `9000/9001`；全仓库仅历史评审文档 `docs/review-phase-3.md:20` 仍提 `8000`，属时点记录，无需修改。
- **`start.sh` 逻辑**：前后台启停、健康检查、`start all` 失败回滚、`--reload` 子进程清理（`pkill -P`）未发现实质问题；`.run/` 已加入 `.gitignore`。
- **Phase 4 测试覆盖**：`test_phase4_integration.py` 覆盖 SSE 三事件契约、`turn_done` 载荷结构、全局写锁等待、裁判失败不落盘且释放锁、重复机缘降级、幂等完整闭环，断言方向正确。
- **离线可复现**：`scripts/playtest.py --offline` 在临时目录完整跑通并校验“全部 JSON 可解析、无 `.tmp` 残留”。

---

## 5. 验收结论

| Phase 4 DoD / 复选框 | 结论 |
| :--- | :--- |
| SSE 流式渲染与自动播放防并发锁 | 通过（服务层测试覆盖；浏览器行为沿用 M3 人工联调记录） |
| 根目录 `README.md` | 通过（需顺带修 P4-m1） |
| “落日残碑”完整试玩 + Prompt 微调 | 通过（离线脚本可复跑；真实模型记录见 ROADMAP） |
| `pytest -v` 全绿 | **当前失败** → 修复 P4-B1 后为 189 passed |
| `npm run build` | 通过 |

**结论**：Phase 4 的代码与测试质量达标；在清理 `backend/data/` 存档污染后即可提交。提交前建议按 §2 的步骤恢复初始存档并重跑测试，同时修正 `ROADMAP.md` 中“未污染”的表述。
