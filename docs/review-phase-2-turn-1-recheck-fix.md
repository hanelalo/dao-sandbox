# Milestone 2（Phase 2）二次复核修复记录

> 复核对象：`docs/review-phase-2-turn-1-recheck.md`（结论 NEEDS FIX：R-B1、R-B2 + R-M1 ~ R-M4）。
>
> 修复日期：2026-12-03。
>
> 结论：**PASS（2 个残留 Blocker + 4 个 Major 已关闭；Minor R-m1 ~ R-m7 均已处理或明确记录）**。

---

## 1. 验证记录

| 项目 | 命令 | 结果 |
| :--- | :--- | :--- |
| 后端测试 | `cd backend && .venv/bin/python -m pytest -v` | **182 passed** |
| Ruff | `.venv/bin/ruff check app tests scripts` | **All checks passed** |
| mypy | `.venv/bin/mypy` | **Success: no issues found in 31 source files** |
| 端到端演示 | `.venv/bin/python -m scripts.demo_flow` | 3 轮演戏 + 1 次注入 + 1 次结算（evolution=2, progression=1）+ 30 天快进；无 `.tmp` 残留 |
| 存档污染 | `git status --porcelain backend/data` | 仅 `world.json` 新增 `secret_keywords`（有意变更） |

---

## 2. Blocker 修复

### R-B1：裁判 `state_diff` 未做输出侧安检 —— ✅ 已修复

- `StageService._validate_referee_output` 现在逐一检查：
  - `character_status[*].hp`
  - `character_status[*].debuffs[*]`
  - `key_items` 的 key 与 value
- 与 `referee_result` 共用同一组 allowlist（本场已触发机缘 + 广播揭示 + 全局公开）。
- 新增测试：
  - `test_state_diff_cannot_carry_hidden_opportunity_name`
  - `test_state_diff_cannot_carry_secret_keyword_in_key_item`
  - `test_triggered_opportunity_allows_name_in_state_diff`

### R-B2：跨场景已公开机缘名被当作新秘密 —— ✅ 已修复

- `ContextBuilder.public_revealed_phrases(world, scene)` 把已出现在 `world.dynamic_state.public_rumors` 中的当前场景秘密短语加入全局 allowlist。
- 该 allowlist 已接入：
  - `_assert_static_no_leak`（系统人设 / 场景设定）
  - `_assert_no_leak`（角色上下文）
  - `assert_text_safe` / `assert_agent_output_safe`（所有模型输出与 Prompt）
  - 余波公开传闻 Prompt 与输出校验
- 新增测试：
  - `test_public_revealed_opportunity_name_does_not_block_new_scene`（场景 B 复用同名机缘）
  - `test_settle_allows_globally_public_opportunity_name`

---

## 3. Major 修复

| 编号 | 状态 | 修复要点与测试 |
| :--- | :--- | :--- |
| R-M1 | ✅ | `InjectRequest` / `SceneEvent` 新增 `reveal_phrases`；`inject` 先做输出侧安检，未声明秘密返回 422，声明后写入事件，并持久化到可见角色的 `Character.revealed_phrases`（跨场景保留）；触发隐藏机缘时其名称同样写入在场角色的 `revealed_phrases`。测试：`test_inject_secret_requires_explicit_reveal`、`test_injected_reveal_allows_next_actor_context`、`test_character_revealed_phrase_persists_across_scenes`、`test_daily_prompt_allows_revealed_secret_in_memory`、API 级注入测试。 |
| R-M2 | ✅ | 新增 `ContextBuilder.assert_agent_output_safe`，在写入状态前校验：`ReflectionOutput` 全部文本字段与关系印象、`DailyBriefOutput.brief`、`EvolutionProposal` 全部字段、`WriterOutput.title/markdown`、`character_notes[*].note`。每日输出额外对所有场景的隐藏机缘名做禁词检查。测试：复盘/日常/蜕变/作家输出泄漏探针。 |
| R-M3 | ✅ | 角色侧禁词改为 `_actor_secret_phrases`：hidden truth + secret keywords + 机缘**名称**；`trigger_condition/reward` 不再作为演员输出/系统人设的禁词，只在裁判输出、公开传闻与静态场景设定中保持严格。测试：短 `trigger_condition` + 自然动作正常开演；机缘名仍拦截。 |
| R-M4 | ✅ | `_assert_no_leak` 拆为两层：① hidden truth/secret keywords 对全文严格检查；② 隐藏机缘名用 allowlist（已触发/显式揭示/全局公开/角色自身字段与记忆）。测试：未公开机缘名进入广播历史后被拦截；角色自身瓶颈中的机缘名不误伤。 |

---

## 4. Minor 修复

| 编号 | 状态 | 说明 |
| :--- | :--- | :--- |
| R-m1 | ✅ | `_deep_merge` 对显式 `{}` 返回空字典，支持清空 `key_items` / `relationships`；新增 `tests/test_patches.py`。 |
| R-m2 | 📌 记录 | `GET /api/world` 与 `writer.render` 不持写锁，V1 单机可接受；已记录为已知限制。 |
| R-m3 | ✅ | `character_notes[*].note` 也经过 `assert_text_safe`；新增测试 `test_aftermath_character_note_blocks_secret`。 |
| R-m4 | ✅ | settle 过滤与已有世界传闻重复的新传闻；`PATCH /api/world` 写入前对 `public_rumors` 去重。新增服务级与 API 级测试。 |
| R-m5 | 📌 记录 | 无 API Key 可启动的前提是 `STRONG_MODEL` / `FAST_MODEL` 已配置；完全空环境仍会因必填模型名启动失败。已在本文档记录。 |
| R-m6 | ✅ | `_raise_if_contains_unless_allowed` 改为“更长的 allowed 短语必须实际出现在文本中”才放行其子串；新增 `test_allowlist_does_not_globally_allow_secret_keyword_substrings`。 |
| R-m7 | ✅ | 角色自身**声明字段**（不含 `private_memory`）作为 `known_phrases` 放行；`private_memory` 不构成授权知识，记忆中的秘密必须通过 `Character.revealed_phrases`、本场揭示或公开机缘名放行。测试 `test_opportunity_name_in_own_progression_is_allowed`、`test_trigger_condition_in_system_prompt_is_allowed`、`test_opportunity_name_in_private_memory_requires_revealed_phrases`。hidden truth/secret keywords 仍对自身字段严格。 |

---

## 5. 已知限制

- 真实 LLM 联调仍需配置 `backend/.env`；当前验证使用确定性 Mock LLM。
- 全局写锁串行化所有写操作（含长 LLM 调用）；`GET /api/world` 与作家读取不持锁，V1 单机场景下可接受。
- 启动仍需配置 `STRONG_MODEL` / `FAST_MODEL`；惰性 LLM 客户端只解决 `OPENAI_API_KEY` 缺失时的启动问题。
- hidden truth / secret keywords 即使在角色自身字段中出现也仍会被拦截；作者应通过 `inject.reveal_phrases` 显式揭示，而不是直接写进人设。

---

## 6. 追加复核修复（2026-12-04）

| 问题 | 状态 | 修复与测试 |
| :--- | :--- | :--- |
| inject 未校验 private_thought | ✅ | `inject` 扫描**所有场景**的 `private_thought` 作为 `forbidden_private_thoughts`；命中返回 422 且不写事件。测试：`test_inject_cannot_copy_private_thought`、`test_inject_cannot_copy_cross_scene_private_thought`。 |
| public rumors 中的 hidden truth / secret keyword 被隐式放行 | ✅ | `public_revealed_phrases` 现在**只放行机缘名**；`PATCH /api/world` 写入前校验公开传闻不得包含 hidden truth / secret keywords，命中返回 422；秘密关键词必须通过 `inject.reveal_phrases` 显式揭示。测试：`test_public_rumor_secret_keyword_is_not_implicitly_allowed`、`test_public_rumor_opportunity_name_is_allowed`、`test_patch_world_rejects_secret_public_rumor`。 |
| `character_known_phrases` 未包含 `private_memory` | ✅（语义修正） | 明确 **`private_memory` 不构成授权知识**；`known_phrases` 只包含角色声明字段，记忆中的秘密必须通过 `Character.revealed_phrases`、本场揭示或公开机缘名授权。测试：`test_opportunity_name_in_private_memory_requires_revealed_phrases`、`test_daily_memory_opportunity_name_requires_revealed_phrases`。 |

> 追加修复后：`pytest -v` **182 passed**，`ruff` / `mypy` / demo 均通过。
