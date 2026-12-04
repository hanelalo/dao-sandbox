# Milestone 2（Phase 2）Review 修复记录

> 复核对象：`docs/review-phase-2-turn-1.md`（2026-12-03，结论 NEEDS FIX）。
>
> 修复日期：2026-12-03。
>
> 结论：**PASS（2 个 Blocker + 7 个 Major 已关闭；Minor 除 m-11 外均已修复，m-11 已明确为 V1 不做）**。

---

## 1. 验证记录

| 项目 | 命令 | 结果 |
| :--- | :--- | :--- |
| 后端测试 | `cd backend && .venv/bin/python -m pytest -v` | **146 passed** |
| Ruff | `.venv/bin/ruff check app tests scripts` | **All checks passed** |
| mypy | `.venv/bin/mypy` | **Success: no issues found in 31 source files** |
| 端到端演示 | `.venv/bin/python -m scripts.demo_flow` | 3 轮演戏 + 1 次注入 + 1 次结算 + 30 天快进；4 个事件；timeline 1→31 天；无 `.tmp` 残留 |
| 无 API Key 启动 | 手动 lifespan + `GET /api/world` | **200**；LLM 客户端保持惰性，首次 LLM 调用才校验 Key |
| 存档污染 | `git status --porcelain backend/data` | 仅 `world.json` 新增 `secret_keywords`（有意变更），测试/演示未写入运行态 |

---

## 2. Blocker 修复

### B-1：PATCH 局部更新清空嵌套字段 —— ✅ 已修复

- `backend/app/schemas/api.py` 新增 `_deep_merge`，`WorldPatch.apply` 与 `CharacterPatch.apply` 改为递归深合并。
- 新增回归测试：
  - `tests/test_api.py::test_world_overview_and_patches`：只改 `dynamic_state.public_rumors` 保留 `locations/key_items`；只改 `clock` 保留 `ticking_clocks`；只改 `evolving_profile.identity/temperament` 保留 `abilities/traits`；只改 `status.hp/alive` 保留 `debuffs`。
- 手工探针确认：locations / key_items / ticking_clocks / abilities / traits / debuffs 全部保留。

### B-2：模型输出中的秘密片段绕过隔离 guard —— ✅ 已修复

- `ObjectiveWorld` 新增 `secret_keywords`（初始剧本：`养蛊场`、`散功毒`、`传送阵`），`ContextBuilder._never_allowed_phrases` 将其纳入禁词。
- `ContextBuilder.assert_text_safe` 成为统一输出侧安检：
  - 角色 `thought / action_intent / speech` 在写入 `SceneEvent` 前检查；
  - 裁判 `referee_result` 在落盘前检查；
  - 命中 `hidden_truth` / `secret_keywords` / 他人 `private_thought` 时抛出 `ContextIsolationError`，本轮不落盘。
- 已触发机缘的**名称/触发条件/奖励**通过 allowlist 放行，避免合法揭示被误杀；私密触发的机缘不会进入广播/公开传闻 allowlist。
- 新增回归测试：
  - `test_referee_output_leaking_secret_is_not_persisted`
  - `test_actor_output_leaking_secret_is_not_persisted`
  - `test_referee_can_reveal_triggered_opportunity_name`
  - `test_referee_output_cannot_echo_private_thought`
  - `test_pick_prompt_cannot_contain_leaked_secret`

---

## 3. Major 修复

| 编号 | 状态 | 修复要点与测试 |
| :--- | :--- | :--- |
| M-1 | ✅ | `referee_resolve.j2` 增加 `override_rules` 槽位，`_resolve` 传入本场临时规则；`test_referee_prompt_sees_hidden_truth_and_opportunities` 断言规则文本。 |
| M-2 | ✅ | `reflection.j2` 增加当前认知、境界/经验、瓶颈条件、身体状态、关系网；`_reflect` 传入 `cognitive/progression/status/rels/known_names`；`test_progression_prompt_is_fed_to_reflection` 断言瓶颈与经验。 |
| M-3 | ✅ | 删除 settle 对 `progression` 的直接修改；新增 `ProgressionProposal` 与 `SettlePayload.progression_proposals`，由作者审批后 `PATCH /api/characters` 落盘；测试断言 settle 后 `progression` 不变且返回建议单。 |
| M-4 | ✅ | 余波拆成两次调用：`aftermath_summary.j2` 使用裁判全知历史（作者侧），`aftermath_rumors.j2` 仅使用 `format_public_history`；落盘前校验 `public_rumors` 不得包含秘密片段或私密事件正文（含足够长的片段式引用）；新增私密传闻泄漏测试。 |
| M-5 | ✅ | settle 不再写 `world.dynamic_state.public_rumors`；前端确认后通过 `PATCH /api/world` 写入。API 测试与 demo 已同步。 |
| M-6 | ✅ | `SceneLocks` 改为全局异步写锁，覆盖 `next_turn / settle / timeskip / PATCH / 创建场景`；新增 `test_patch_during_turn_is_not_overwritten`，在角色 LLM 调用暂停期间发起 PATCH，恢复后修改仍保留。 |
| M-7 | ✅ | 统一接入 `assert_text_safe`：选角 Prompt、复盘/蜕变 Prompt、日常简报 Prompt、作家角色 POV 素材；公开传闻 Prompt 也使用公开历史。新增各路径探针测试。 |

---

## 4. Minor 修复

| 编号 | 状态 | 说明 |
| :--- | :--- | :--- |
| m-1 | ✅ | 删除未使用的 `UpstreamLLMError`。 |
| m-2 | ✅ | `timeskip` 服务层限制 `1 ≤ days ≤ 365`；`locked=True` 时将经验修复为 100；新增测试。 |
| m-3 | ✅ | 新增 `PovId` 类型显式声明 `omniscient`；`_pov_label` 不再输出哨兵；角色 POV 只使用自己的余波备注与已确认公开传闻；上帝视角包含全局 summary 与全部备注；新增测试。 |
| m-4 | ✅ | `Scene` 校验 `events.turn` 严格递增/唯一；服务层与 Schema 双重禁止同一机缘重复触发；新增测试。 |
| m-5 | ✅ | `AftermathOutput` / `PublicRumorsOutput` 校验 `public_rumors` 不重复；新增测试。 |
| m-6 | ✅ | `LLMGateway` 改为首次调用时惰性创建 `AsyncOpenAI`；无 API Key 时应用仍可启动并提供非 LLM 接口。 |
| m-7 | ✅ | SSE `error` 事件返回稳定用户消息；详细异常只写日志；新增 `test_sse_error_message_is_sanitized`。 |
| m-8 | ✅ | 移除按场景无限增长的锁字典，改为单一全局写锁。 |
| m-9 | ✅ | 日常简报加入最近 3 条私有记忆与关系网；新增测试断言。 |
| m-10 | ✅ | 日常简报 Prompt 改为「第 start_day 天 → 第 end_day 天」并传入结束时间；新增测试断言。 |
| m-11 | 📌 V1 明确不做 | 副本倒计时继续复用 `world.clock.ticking_clocks`；`docs/03` §4.4、`docs/04` 创建场景表单已注明不新增场景级 countdown 字段。 |
| m-12 | ✅ | `ContextBuilder._resolve_names` docstring 明确 `immutable_core.name` 视为公开真名的假设。 |

---

## 5. 已知限制

- 真实 LLM 联调仍需配置 `backend/.env`；当前验证使用确定性 Mock LLM（`scripts/demo_flow.py`）。
- 全局写锁会串行化所有写操作（含长 LLM 调用），这是 V1 单机单用户下用确定性换并发安全的有意取舍；前端仍应按 `docs/04` 等待当前轮 `turn_done` 后再发下一条写指令。
