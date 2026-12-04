# Milestone 2（Phase 2）Review 三次复核报告

> **复核对象**：`docs/review-phase-2-turn-1-recheck-fix.md` 之后的当前工作区。
> **复核基准**：`docs/review-phase-2-turn-1-recheck.md`、`ROADMAP.md`、`docs/01~04`、`AGENTS.md`。
> **复核日期**：2026-12-03。
> **复核方式**：全量测试/静态检查 + 逐项探针复现（全部在临时目录）。
> **结论：PASS（原 2 个 Blocker 已关闭；仍有 3 个 Major 边角与若干 Minor，建议在 Milestone 3 前处理）。**

---

## 0. 验证记录

| 项目 | 命令 | 结果 |
| :--- | :--- | :--- |
| 后端测试 | `cd backend && .venv/bin/python -m pytest -q` | **175 passed in 1.39s** |
| Ruff | `.venv/bin/ruff check app tests scripts` | **All checks passed** |
| mypy | `.venv/bin/mypy` | **Success: no issues found in 31 source files** |
| 端到端演示 | `.venv/bin/python -m scripts.demo_flow` | **通过**：3 轮演戏 + 1 次注入 + 1 次结算（evolution=2, progression=1）+ 30 天快进；无 `.tmp` 残留 |
| 存档污染 | `git status --porcelain backend/data` | 仅 `world.json` 新增 `secret_keywords`（有意变更） |

### 0.1 上轮 Blocker / Major 复核

| 编号 | 状态 | 探针证据 |
| :--- | :--- | :--- |
| R-B1 裁判 `state_diff` 未安检 | ✅ 已关闭 | 当前场景声明 `残缺剑意石碑`，裁判把同名 debuff 写入 `state_diff` → `ContextIsolationError`，0 事件落盘 |
| R-B2 跨场景已公开机缘名被当新秘密 | ✅ 已关闭 | 场景 A 公开 `残缺剑意石碑` → 场景 B 复用同名机缘 → `next_turn` 正常 |
| R-M1 inject 未纳入秘密/allowlist | ✅ 主路径关闭 | `inject` 未声明 `reveal_phrases` 的 `"养蛊场"` → 422；显式声明后可持久化到 `Character.revealed_phrases` |
| R-M2 settle/daily 输出未安检 | ✅ 已关闭 | `ReflectionOutput.memory_summary` / `DailyBriefOutput.brief` / `EvolutionProposal.reason` 含秘密 → 抛错且不落盘 |
| R-M3 短 `trigger_condition` 误伤 | ✅ 已关闭 | trigger=`观察石碑`，演员 `action_intent=观察石碑` → `next_turn` 正常 |
| R-M4 `_assert_no_leak` 不查机缘名 | ✅ 主路径关闭 | 未公开机缘名进入广播历史 → `ContextIsolationError`；角色自身 progression 中的机缘名不误伤 |
| R-m1 显式 `{}` 清空 | ✅ 已关闭 | `tests/test_patches.py` 通过 |
| R-m3 `character_notes` 安检 | ✅ 已关闭 | 备注含 `"养蛊场"` → 不落盘 |
| R-m4 传闻去重 | ✅ 已关闭 | settle 过滤已有传闻；PATCH world 去重 |
| R-m6 allowlist 子串过度放行 | ✅ 已关闭 | 更长的 allowed 短语必须实际出现在文本中才放行 |
| R-m7 角色自身字段误伤 | ✅ 主路径关闭 | progression 中的机缘名不误伤；trigger 在 System 中不误伤 |

---

## 1. 残留问题（Major）

### [Major] R2-1：`inject` 仍未校验其他角色的 `private_thought`

**位置**

- `backend/app/services/stage_service.py:76-120` `inject`
- `backend/app/services/stage_service.py:463-494` `_validate_inject_event`
- `backend/app/core/context_builder.py:152-188` `assert_text_safe`（支持 `forbidden_private_thoughts`，但 inject 未传入）

**探针**

1. 场景内已存在 `char_lin` 的 `CHARACTER_TURN` 私有内心 `"我其实想杀了他们。"`。
2. 调用 `inject(scene_id, "我其实想杀了他们。")`：

```text
inject private thought (current scene) -> inject OK
```

即：inject 把其他角色的私有内心写成广播 `DIVINE_INJECT` 并落盘。下一次 `next_turn` 会在 `_assert_no_leak` 处抛 `ContextIsolationError`（fail-closed），场景被卡死；如果复制的是**其他场景**角色的内心，则当前场景的 `other_private_thoughts(scene)` 看不到，下一轮会真正进入演员上下文。

**影响**

- 违反红线“严禁注入其他角色的 private_thought”。
- 当前场景的情况是“落盘后卡死”，跨场景复制则是“实际泄漏”。
- `inject` 是唯一未接入 `forbidden_private_thoughts` 的 Agent 入口。

**修复方案**

- 在 `_validate_inject_event` 中传入：

```python
forbidden_private_thoughts=self._context.other_private_thoughts(scene)
```

- 若要覆盖跨场景复制，可扫描所有场景的 `private_thought` 与所有角色的 `private_memory`，命中则 422；至少先覆盖当前场景。
- 补测试：inject 当前场景内心 → 422；inject 历史场景内心 → 422 或明确 allowlist。

---

### [Major] R2-2：`public_revealed_phrases` 会把 public rumors 中的 hidden truth / secret keyword 当成全局 allowlist

**位置**

- `backend/app/core/context_builder.py:248-272` `public_revealed_phrases`
  - `:262-265`：`scene` 非空时取 `_hard_secret_phrases`，为空时取 `_never_allowed_phrases`。
- `backend/app/core/context_builder.py:173-176` `assert_text_safe` 自动加入 public allowlist。
- `backend/app/core/context_builder.py:578-588` `_assert_no_leak` 的 strict allowlist 也包含 public。
- `backend/app/api/world.py:30-39` `PATCH /api/world` 只去重，不校验 `public_rumors` 是否包含 hidden truth / secret keywords。

**探针**

把 `"石室其实是养蛊场。"` 写入 `world.dynamic_state.public_rumors`，然后创建场景并推进：

```text
public secret keyword -> next turn OK; leaked? True
```

即：public rumor 中的 `"养蛊场"` 被 `public_revealed_phrases` 认定为已公开，`_assert_no_leak` 放行，演员上下文直接包含该 secret keyword。

**影响**

- 上一版本 `test_daily_prompt_blocks_secret_in_public_rumor` 期望“public rumor 中的秘密会拦截”；现在被 `public_revealed_phrases` 放行，语义发生了反转。
- 设计上 `inject.reveal_phrases` 是显式揭示入口；`PATCH /api/world` 写入 public rumor 属于隐式揭示，容易因笔误/误操作把 hidden truth 广播给所有角色。
- 对于**机缘名**（R-B2 的目标）这是合理修复；但对于 hidden truth / secret keywords，应只允许显式 `reveal_phrases`，而不是任意 public rumor。

**修复方案**

- `public_revealed_phrases` 只纳入“隐藏机缘名”（可选 trigger/reward），不要纳入 `_never_allowed_phrases`（hidden truth + secret keywords）。
- 或在 `PATCH /api/world` 写入 `public_rumors` 时校验：包含 hidden truth/secret keyword → 422，要求先通过 `inject.reveal_phrases` 显式揭示。
- 保留 `test_daily_prompt_blocks_secret_in_public_rumor` 的语义，并另加一条“public rumor 中的机缘名可放行”的测试。

---

### [Major] R2-3：`character_known_phrases` 未包含 `private_memory`，与修复记录 R-m7 不一致

**位置**

- `backend/app/core/context_builder.py:303-324` `character_known_phrases`
  - docstring 写“角色自身已声明的字段与记忆”。
  - 实际 `values` 包含 `immutable_core`、`evolving_profile`、`progression`、`cognitive_card`、`relationships`、`location`、`status`、`revealed_phrases`，**没有 `private_memory`**。
- `backend/app/core/context_builder.py:590-611` `_assert_no_leak` 用该列表作为机缘名 allowlist。

**探针**

角色 `private_memory` 含 `"我记得残缺剑意石碑。"`，当前场景也声明同名隐藏机缘：

```text
own memory opportunity name -> next turn FAILED: ContextIsolationError 角色上下文（隐藏机缘）...
```

即：角色自己的记忆被当成未授权泄漏拦下；而修复记录 R-m7 声称“角色自身字段/记忆作为 known_phrases 放行”。

**影响**

- 修复记录与实现不一致；测试 `test_daily_prompt_allows_revealed_secret_in_memory` 同时追加了 `revealed_phrases`，没有覆盖“仅 memory”的情况。
- 如果作者的 private_memory 是合法来源（例如旧存档、天道编辑），角色会在后续同名场景中被误拦。
- 反过来，如果把 memory 全部放行，也可能让一条历史泄漏的机缘名“自我豁免”；需要产品决策。

**修复方案（二选一，并补测试）**

- 方案 A：把 `*character.private_memory` 加入 `character_known_phrases`，与修复记录一致；接受“记忆即已知”的语义。
- 方案 B：保持现状，但修正 docstring / 修复记录，明确“只有 `revealed_phrases` 才是授权知识，private_memory 不自动放行”。
- 补测试：`memory` 含当前机缘名且无 `revealed_phrases` → 明确期望（放行或拦截）。

---

## 2. 边界与代码质量（Minor）

| 编号 | 位置 | 问题 | 建议 |
| :--- | :--- | :--- | :--- |
| R2-4 | `backend/app/schemas/api.py:50-61` `_deep_merge`；`:79-83`、`:99-103` `apply` | 显式 `{}` 清空语义对**嵌套**字典正确；但顶层空 PATCH `{}` 也会被 `_deep_merge(base, {})` 变成 `{}`，`World.model_validate({})`/`Character.model_validate({})` 直接 422。 | `apply` 在 `updates == {}` 时直接返回原对象（或 `model_copy`）；只让嵌套显式 `{}` 清空。补一条空 PATCH 测试。 |
| R2-5 | `backend/app/services/writer_service.py:92-103` | 作家最终 `WriterOutput.title/markdown` 用 `assert_text_safe(..., scene=None)`，只查 hidden truth/secret keywords，不查机缘名；角色 POV 的成文可能包含未公开机缘名。 | 用 `assert_agent_output_safe` 并传入所选场景/POV 的 allowlist；至少对角色 POV 做机缘名检查。 |
| R2-6 | `backend/app/services/stage_service.py:197-208` | 触发机缘时把机缘名写入**所有参与者**的 `revealed_phrases`，即使裁判 `referee_result` 没有实际提到该名称。 | 只有名称实际出现在可见事件正文时才写入 `revealed_phrases`；或接受“触发即揭示名称”的产品语义并记录。 |
| R2-7 | `backend/app/schemas/api.py:97`；`backend/app/api/world.py:30-39` | `CharacterPatch.revealed_phrases` 与 `PATCH /api/world` 的 `public_rumors` 都是作者可直接授予的 allowlist，可绕过 `inject.reveal_phrases` 的显式流程。 | 明确 god-mode 语义：要么允许（作者即上帝），要么在 PATCH 时校验并要求显式 reveal 字段；至少写进文档。 |
| R2-8 | `backend/app/services/settle_service.py:434-490` `_validate_aftermath` | 余波 `summary` / `character_notes` 用 `scene=None` 检查，只拦 hidden truth/secret keywords，不拦机缘名/私密事件正文；作者侧可接受，但 writer 与前端会展示。 | 若希望作者侧也严格，传入场景 allowlist；否则在文档中明确“作者侧允许全知”。 |
| R2-9 | `backend/app/services/daily_service.py:54-57` | `hidden_names` 扫描所有场景的隐藏机缘名；如果场景数量增长，日常 Prompt 安检线性变慢。V1 规模很小。 | 可缓存/去重；V2 再优化。 |
| R2-10 | `backend/app/api/world.py:19-27`；`backend/app/services/writer_service.py:33-114` | 仍不持全局写锁（已在修复记录中记录为已知限制）；多文件写入期间 GET/作家可能读到中间态。 | V1 可接受；M3 联调后若出现可见闪烁，再让读取也持锁或做一致性快照。 |

---

## 3. 建议修复顺序

1. **R2-1**：inject 的 `forbidden_private_thoughts`，一行接入 + 测试，优先。
2. **R2-2**：收窄 `public_revealed_phrases` 到机缘名，或校验 PATCH world；决定 hidden truth/secret keywords 只能通过 `reveal_phrases` 揭示。
3. **R2-3**：决定 private_memory 是否算“已知”，修正实现或文档/修复记录。
4. R2-4 ~ R2-9 可在 M3/M4 处理。

---

## 4. 最终判定

| 维度 | 结果 |
| :--- | :--- |
| 原 R-B1 / R-B2 Blocker | ✅ 已关闭 |
| 原 R-M1 ~ R-M4 | ✅ 主路径已关闭 |
| 测试/静态检查/Demo | ✅ 175 passed / ruff / mypy / demo 通过 |
| 剩余隔离边角 | ⚠️ R2-1 inject 私心、R2-2 public rumor 隐式揭示、R2-3 memory allowlist |
| 是否阻塞进入 Milestone 3 | ❌ 不阻塞；建议先处理 R2-1/R2-2 |

**结论：PASS。** 原 2 个 Blocker 与 4 个 Major 主路径均已关闭；剩余 3 个 Major 属于边角/作者侧语义，建议在 M3 前后处理，不影响进入 Milestone 3。

---

> 备注：本报告只做复核，未修改任何代码。所有探针均在临时目录运行，未污染 `backend/data/`。
