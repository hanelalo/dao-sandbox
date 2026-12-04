# Milestone 2（Phase 2）Review 二次复核报告

> **复核对象**：`docs/review-phase-2-turn-1-fix.md` 之后的当前工作区。
> **复核基准**：`docs/review-phase-2-turn-1.md`、`ROADMAP.md`、`docs/01~04`、`AGENTS.md`。
> **复核日期**：2026-12-03。
> **复核方式**：重新阅读全部改动 + 全量测试/静态检查 + 针对修复点的探针复现。
> **结论：NEEDS FIX（残留 2 个 Blocker + 4 个 Major）**。原 B-1 已关闭；原 B-2 只关闭了 `referee_result` 一条路径，仍有未覆盖的输出/输入面；修复同时引入了两个新的过度拦截问题。

---

## 0. 验证记录

| 项目 | 命令 | 结果 |
| :--- | :--- | :--- |
| 后端测试 | `cd backend && .venv/bin/python -m pytest -q` | **146 passed in 1.23s** |
| Ruff | `.venv/bin/ruff check app tests scripts` | **All checks passed** |
| mypy | `.venv/bin/mypy` | **Success: no issues found in 31 source files** |
| 端到端演示 | `.venv/bin/python -m scripts.demo_flow` | **通过**：3 轮演戏 + 1 次注入 + 1 次结算（evolution=2, progression=1）+ 30 天快进；无 `.tmp` 残留 |
| 存档污染 | `git status --porcelain backend/data` | 仅 `world.json` 新增 `secret_keywords`（有意变更） |

### 0.1 修复确认（已关闭项）

| 原问题 | 状态 | 证据 |
| :--- | :--- | :--- |
| B-1 PATCH 嵌套字段被默认值清空 | ✅ 已修复 | `_deep_merge` 生效；探针确认 `locations/key_items/ticking_clocks/abilities/traits/debuffs` 均保留 |
| B-2 `referee_result` 泄露秘密 | ✅ 部分修复 | 探针 `"这里其实是养蛊场。"` 被拦截且不落盘；但仍存在 `state_diff` 等未覆盖面，见 R-B1 |
| M-1 裁判缺 `override_rules` | ✅ 已修复 | `referee_resolve.j2` 新增槽位，`_resolve` 传入 |
| M-2 复盘缺 `progression` | ✅ 已修复 | `reflection.j2` 增加认知/境界/瓶颈/状态/关系；测试断言瓶颈文本 |
| M-3 settle 直接改 `progression` | ✅ 已修复 | 不再直接改；返回 `progression_proposals`，测试断言 `progression` 不变 |
| M-4 aftermath 用全知历史生成公开传闻 | ✅ 当前场景已修复 | 拆为 summary（全知）+ rumors（`format_public_history`）；私密事件测试通过 |
| M-5 settle 提前写回余波传闻 | ✅ 已修复 | settle 不写 world；API 测试与 demo 改为确认后 PATCH |
| M-6 长调用期间丢失更新 | ✅ 写路径已修复 | 全局写锁覆盖 `next_turn/settle/timeskip/PATCH/create_scene`；并发测试通过 |
| M-7 新路径绕过 guard | ✅ Prompt 侧已修复 | 复盘/蜕变/日常/作家/选角 Prompt 均接入 `assert_text_safe`；但模型**输出**仍有未覆盖面，见 R-M2 |
| m-1 ~ m-10、m-12 | ✅ 已修复 | 见 `review-phase-2-turn-1-fix.md` |
| m-11 副本 countdown | 📌 明确 V1 不做 | `docs/03` §4.4、`docs/04` 已注明复用 `world.clock.ticking_clocks` |

---

## 1. 残留阻塞问题（Blocker）

### [Blocker] R-B1：裁判 `state_diff` 未做输出侧安检，秘密可从 `hp/debuffs` 进入角色上下文

**位置**

- `backend/app/services/stage_service.py:343-370` `_validate_referee_output`：只对 `referee.referee_result` 调用 `assert_text_safe`。
- `backend/app/services/guards.py:153-171` `apply_referee_state_diff`：把 `character_status.hp / debuffs` 直接写入角色状态。
- `backend/app/core/context_builder.py:109-132` `format_visible_history` / `character_tail.j2`：角色状态会进入后续演员 Prompt。
- `backend/app/core/context_builder.py:406-430` `_assert_no_leak`：只检查 `_never_allowed_phrases`（hidden truth + secret keywords），不检查隐藏机缘名。

**复现**

让裁判返回：

```python
RefereeOutput(
    referee_result="无事发生。",
    state_diff=RefereeStateDiff(
        character_status={"char_lin": CharacterStatusChange(debuffs=["残缺剑意石碑"])}
    ),
)
```

结果：

```text
debuff persisted: ['残缺剑意石碑']
actor context contains opportunity name from state_diff: True
```

即：裁判把隐藏机缘名写进 `debuffs`，绕过 `referee_result` 安检被持久化；下一轮 `character_tail` 的“负面状态”直接把它送进演员上下文。若写入的是 `secret_keywords`（如 `"养蛊场"`），下一轮会在 `_assert_no_leak` 处 fail-closed，场景被卡死（仍需人工改存档/状态）。

**影响**

- 这是 B-2“模型输出中的秘密片段绕过隔离 guard”的直接残留：`referee_result` 修了，`state_diff` 没修。
- 裁判是唯一能看到 `hidden_truth` 与隐藏机缘的 Agent，把秘密写进 `hp/debuffs/key_items` 是现实可能。
- 隐藏机缘名进入角色上下文，违反“隐藏机缘名仅裁判可见”的设计契约。

**修复方案**

1. 在 `_validate_referee_output` 中对 `referee.state_diff` 的**所有字符串**调用 `assert_text_safe`：
   - `character_status[*].hp`
   - `character_status[*].debuffs[*]`
   - `key_items` 的 key 与 value
   使用与 `referee_result` 相同的 `allowed_phrases`（本场已触发机缘）与 `forbidden_private_thoughts`。
2. 同时把 `ContextBuilder._assert_no_leak` 从 `_never_allowed_phrases` 升级为 `_hard_secret_phrases`（含当前场景隐藏机缘名），并传入“本角色已合法获知”的 allowlist；这样即使未来又出现未覆盖的入口，也是 fail-closed 而不是泄漏。
3. 补回归测试：
   - 裁判 `state_diff.debuffs` 含隐藏机缘名 → 不落盘；
   - 裁判 `state_diff.hp`/`key_items` 含 `secret_keywords` → 不落盘；
   - 合法触发机缘时 allowlist 仍放行。

---

### [Blocker] R-B2：跨场景“已公开机缘名”被当作当前场景的新秘密，导致后续场景无法开演

**位置**

- `backend/app/core/context_builder.py:376-404` `_assert_static_no_leak`：`allowed` 只来自**当前场景**的 `revealed_opportunity_names(scene, broadcast_only=True)`。
- `backend/app/core/context_builder.py:343-374` `_format_scene_intro`：`scene_intro` 包含 `world.dynamic_state.public_rumors`。
- `backend/app/services/settle_service.py:300-327` `_aftermath` 的 rumors Prompt：同样只把当前场景的已触发机缘加入 allowlist，却把 `world.dynamic_state.public_rumors` 放进 Prompt。
- `backend/app/schemas/world.py:43-54`：`public_rumors` 是全局世界状态，没有“已公开机缘名”的全局登记。

**复现**

1. 场景 A 触发隐藏机缘 `残缺剑意石碑`；结算时公开传闻写入 `"有人看见残缺剑意石碑。"`（当前场景已触发，`_validate_aftermath` 允许）。
2. 用户确认后，该传闻进入 `world.dynamic_state.public_rumors`。
3. 创建场景 B，再次声明同名隐藏机缘 `残缺剑意石碑`。
4. 场景 B 第一次 `next_turn`：

```text
scene2 next_turn FAILED: ContextIsolationError 场景设定即将泄露秘密片段：残缺剑意石碑…
```

**影响**

- 已经公开的线索，在后续场景中仍被当成“新秘密”，导致 `scene_intro` 静态 guard 直接拒绝开演。
- V1 的核心循环是“多场戏 + 日常快进”；同一个秘境/石碑/人物在后续场景复用是自然玩法。当前实现要求作者为同一实体换名或不再把它声明为隐藏机缘，属于不合理的隐式约束。
- 同一问题也会影响 `reflection/evolution/writer` 的 `assert_text_safe`：角色从公开传闻合法得知的名字，在后续场景中仍会被拦。

**修复方案**

- 增加“全局已公开短语”概念：
  - 方案 A（最小改动）：`_assert_static_no_leak`、`assert_text_safe` 在计算 allowlist 时，把 `world.dynamic_state.public_rumors` 中出现的、属于当前场景 hard secret 的短语加入 allowed。公开传闻本身就是公开信息，不应再次被当作秘密。
  - 方案 B（更显式）：在 `world.dynamic_state` 增加 `revealed_phrases`/`revealed_opportunity_ids`，由 settle 审批/触发时写入；所有 guard 读取该全局 allowlist。
- 同时修正 `_aftermath` 的 rumors Prompt：不要把 `public_rumors` 中已有的公开名再次当作当前场景秘密。
- 补回归测试：场景 A 触发并公开 `残缺剑意石碑` → 场景 B 声明同名机缘 → `next_turn`/`settle` 均能正常进行。

---

## 2. 强烈建议修复（Major）

### [Major] R-M1：天道 `inject` 未纳入秘密/allowlist 体系

**位置**

- `backend/app/services/stage_service.py:76-95` `inject`：直接构造 `SceneEvent` 并落盘，不调用 `assert_text_safe`，也没有 `allowed_phrases`。
- `backend/app/core/context_builder.py:406-430` `_assert_no_leak`：演员输入 guard 只检查 `_never_allowed_phrases`（hidden truth + secret keywords），不检查隐藏机缘名。

**复现**

| Inject 文本 | 结果 |
| :--- | :--- |
| `"这里其实是养蛊场。"` | inject 成功落盘；下一轮演员 `_assert_no_leak` 抛 `ContextIsolationError`，场景此后无法继续演戏/结算（无 API 删除场景事件） |
| `"角落那块残缺剑意石碑似乎有古怪。"` | inject 成功；下一轮**强制演员**上下文中直接出现 `残缺剑意石碑`（泄漏）；自动选角 Prompt 则会因 hard secret 检查失败 |

**影响**

- 天道注入是唯一绕过新 guard 的写入口。作者为了让角色“合法得知某个秘密”而注入时，系统要么把场景卡死，要么把机缘名直接泄漏给角色。
- 目前没有“这次注入是合法揭示”的 allowlist 语义；作者只能改 JSON 或重建场景。

**修复方案**

- 给 `inject` 增加显式语义，例如：
  - `reveal_phrases: list[str] | None`（作者声明本事件合法公开的短语），或
  - `allow_secret: bool = False`（明确“这是一次真相揭示”）。
- 或者对 `inject` 也执行 `assert_text_safe`：命中秘密时返回 422，而不是先落盘再让后续回合失败。
- 补测试：inject 秘密关键词 → 422 或明确 allowlist；inject 机缘名 → 演员上下文中的呈现符合声明。

---

### [Major] R-M2：settle/daily 的模型**输出**未做秘密安检，仍可写入记忆并泄漏

**位置**

- `backend/app/services/settle_service.py:205-242` `_reflect`：只检查 **Prompt**，不检查返回的 `ReflectionOutput`。
- `backend/app/services/settle_service.py:390-406` `_apply_reflections`：把 `memory_summary` 直接 append 到 `private_memory`。
- `backend/app/services/settle_service.py:244-276` `_evolve`：只检查 Prompt，不检查 `EvolutionProposal` 字段。
- `backend/app/services/daily_service.py:135-172` `_brief`：只检查 Prompt，不检查 `DailyBriefOutput.brief`；`:82-90` 直接写入 `private_memory`。

**复现**

让 `ReflectionOutput.memory_summary` 返回 `"我总觉得残缺剑意石碑很关键。"`（未触发的隐藏机缘名）：

```text
memory leak persisted: True
next actor context contains opportunity name: True
```

即：复盘 Prompt 本身是安全的（未含秘密），但模型输出复述了机缘名；settle 未做输出侧检查，直接写入私有记忆；下一次创作新场景时，该记忆进入演员上下文，`_assert_no_leak` 不检查机缘名，于是泄漏。

**影响**

- 与 B-2 同类：B-2 只覆盖了 `actor` 与 `referee_result`，没有覆盖 settle/daily 的**输出**。
- 若输出的是 `secret_keywords`，下一次演员回合会 fail-closed（场景卡死）；若输出的是机缘名，则直接泄漏。
- 模型不需要“看到”机缘名也可能幻觉出它；一旦写入记忆，后续会持续传播。

**修复方案**

- 在每次 `complete_structured` 返回后、写入状态前，对输出字段调用统一的 `assert_text_safe`：
  - `ReflectionOutput`: `memory_summary / updated_worldview / updated_goal / relationship_updates[*].impression`
  - `DailyBriefOutput.brief`
  - `EvolutionProposal`: `identity / temperament / abilities / traits / reason`
  - `WriterOutput.markdown / title`（作者侧可放宽，但至少不得包含 `hidden_truth`/`secret_keywords`）
- 或者把输出安检收口到 `ContextBuilder` 的 `validate_agent_output()`，避免遗漏。
- 补测试：各 Agent 返回含 `secret_keywords` / 隐藏机缘名的输出 → 不落盘。

---

### [Major] R-M3：短 `trigger_condition` 会把角色“说出触发动作”误判为泄漏

**位置**

- `backend/app/services/stage_service.py:313-341` `_validate_actor_output`：对 `thought/action_intent/speech` 使用 `_hard_secret_phrases`。
- `backend/app/core/context_builder.py:449-467` `_hard_secret_phrases`：包含隐藏机缘的 `trigger_condition` 与 `reward`。
- `backend/app/core/context_builder.py:493-507` `_raise_if_contains_unless_allowed`：未触发机缘的 trigger/reward 一律禁止。

**复现**

隐藏机缘：

```python
HiddenOpportunity(
    id="opp_1",
    name="残缺剑意石碑",
    trigger_condition="观察石碑",
    reward="领悟剑意",
)
```

演员输出：

```python
CharacterActionOutput(thought="先看看。", action_intent="观察石碑", speech="")
```

结果：`ContextIsolationError: 林渊 的 action_intent即将泄露秘密片段：观察石碑…`。演员只是在执行自然动作，并没有“知道”触发条件；但系统把 trigger_condition 当成必须保密的台词。

**影响**

- trigger_condition / reward 是**裁判侧规则**，不是角色可能“说漏嘴”的世界真相。角色独立说出同义动作，不应判定为泄漏。
- 种子数据的 trigger_condition 较长（“放弃争夺丹药并观察角落焦黑石碑”），暂时不触发；作者一旦写短条件（很自然），角色就永远无法演出该动作。
- 当前 `allowed` 只在本机缘**已触发**后才放行 trigger/reward，但触发本身需要角色先做出该动作，形成逻辑循环。

**修复方案**

- 对**演员输出**只检查机缘 `name`（以及 `secret_keywords`/hidden truth），不要把 `trigger_condition/reward` 作为演员禁词；trigger/reward 只用于裁判输出与作者侧 allowlist。
- 或者为演员增加“行为意图匹配”的 allowlist：当 `action_intent` 语义上接近 trigger_condition 时允许，而不是字符串全等。
- 补测试：短 trigger_condition + 演员自然动作 → 不拦截；机缘名/秘密关键词仍拦截。

---

### [Major] R-M4：`_assert_no_leak` 的兜底仍只查 hidden truth + secret keywords，不查机缘名

**位置**

- `backend/app/core/context_builder.py:406-430` `_assert_no_leak`，`:417-421` 使用 `_never_allowed_phrases`。
- `backend/app/core/context_builder.py:442-447` `_never_allowed_phrases`：hidden truth + `secret_keywords`，不含隐藏机缘名。
- `backend/app/core/context_builder.py:449-467` `_hard_secret_phrases`：才包含机缘名/trigger/reward。

**影响**

这是 R-B1/R-M1/R-M2 的共同根因：任何未被输出侧安检覆盖的入口（`state_diff`、`inject`、settle/daily 输出、手工编辑）只要把**机缘名**写进历史/记忆，`_assert_no_leak` 就不会拦截。修复时建议：

- 让 `_assert_no_leak` 使用 `_hard_secret_phrases(world, scene)`，并传入“当前角色已合法获知”的 allowlist（本场已触发 + 世界已公开 + 角色自身数据）。
- 或者至少在 `build_character_messages` 中对 `format_visible_history` 的输出单独做 `_hard_secret_phrases` 检查。
- 注意不要把角色自己的瓶颈条件、关系印象等已知字段误伤；allowlist 需要覆盖这些。

---

## 3. 边界与代码质量（Minor）

| 编号 | 位置 | 问题 | 建议 |
| :--- | :--- | :--- | :--- |
| R-m1 | `backend/app/schemas/api.py:43-58` `_deep_merge` | 递归深合并修复了“只改传闻清空地点”，但显式提交 `{}` 也无法清空字典（`key_items={}`、`relationships={}` 被忽略）。 | 若需要清空语义：显式空字典应替换为空；或提供专门的删除指令。补测试固化选择。 |
| R-m2 | `backend/app/services/writer_service.py:33-82`；`backend/app/api/world.py:19-27` | 全局写锁覆盖了写路径，但 `writer.render` 与 `GET /api/world` 不持锁；多文件写入期间可能读到“角色已更新、场景仍未结算”的中间态。 | 作家与 GET 也使用同一把锁，或至少读取时做一致性快照；V1 可接受但建议记录。 |
| R-m3 | `backend/app/services/settle_service.py:348-388` `_validate_aftermath` | 校验了 `summary` 与 `public_rumors`，但没有逐个校验 `character_notes` 是否含秘密片段；备注会进入 `scene.aftermath`，并在作家/前端展示。 | 对 `character_notes[*].note` 也调用 `assert_text_safe`（作者侧可只查 hidden truth/secret keywords）。 |
| R-m4 | `backend/app/schemas/agent_io.py:147-156` `PublicRumorsOutput`；`backend/app/services/settle_service.py:342-346` | 只校验本次输出内部不重复，不校验与 `world.dynamic_state.public_rumors` 已有条目重复；前端 PATCH 时可能累积重复传闻。 | 在 settle 或 PATCH 写入时对世界传闻去重；或让 `PublicRumorsOutput` 接收已有传闻做上下文校验。 |
| R-m5 | `backend/app/core/llm_gateway.py:55`；`backend/app/main.py:34-41`；`backend/app/config.py:31-32` | “无 API Key 可启动”只在 `STRONG_MODEL`/`FAST_MODEL` 已配置时成立；完全空环境仍会在 `get_settings()` 处 `ValidationError`，应用无法启动。 | 在文档/修复记录中写明该前提，或让模型名也可延迟校验。 |
| R-m6 | `backend/app/core/context_builder.py:492-507` `_raise_if_contains_unless_allowed` | allowlist 判定是“secret phrase 是 allowed phrase 的子串”则整体放行。若某个已触发机缘的 reward 包含 `secret_keywords`（如“传送阵”），该关键词会在整段文本中被全局放行。 | 按“出现位置/上下文”精确放行，或至少对 `secret_keywords` 使用更严格的独立 allowlist。 |
| R-m7 | `backend/app/services/settle_service.py:212-236` `_reflect`；`backend/app/core/context_builder.py:449-467` | 复盘 Prompt 包含角色自己的 `progression.bottleneck.requirement` / 关系印象；若作者把这些字段写成含机缘名/trigger 的文本，`assert_text_safe` 会因“角色自己的已知数据”误报。种子数据不触发。 | 将角色自身已知字段加入 allowed，或只对“注入的历史/外部内容”做 hard secret 检查。 |

---

## 4. 建议修复顺序

1. **R-B2（跨场景公开 allowlist）**：先解决“已公开机缘名再次被当秘密”，否则多场景玩法会被静态 guard 卡死。
2. **R-B1（`state_diff` 输出安检）**：补上裁判输出的最后一条泄漏路径，并把 `_assert_no_leak` 升级为 hard secret + allowlist（R-M4）。
3. **R-M1（inject allowlist/安检）**：给天道揭示一个明确入口，避免“注入即卡死/泄漏”。
4. **R-M2（settle/daily 输出安检）**：在写状态前校验 Agent 输出，形成完整闭环。
5. **R-M3（trigger_condition 误伤）**：区分“规则”与“秘密”，避免短条件阻断正常演出。
6. 其余 Minor 可在 M3/M4 处理。

---

## 5. 最终判定

| 维度 | 结果 |
| :--- | :--- |
| 原 B-1 PATCH 数据完整性 | ✅ 已关闭 |
| 原 B-2 输出隔离 | 🟡 部分关闭：`referee_result`/actor 已覆盖；`state_diff`、inject、settle/daily 输出仍有缺口 |
| 原 M-1 ~ M-7 | ✅ 主要路径已关闭；M-4/M-7 仍有跨场景/输出侧边界 |
| 多场景可玩性 | ❌ R-B2：已公开机缘名会让后续同名场景无法开演 |
| 测试/静态检查 | ✅ 146 passed / ruff / mypy / demo 通过，但上述探针场景未被测试覆盖 |

**结论：NEEDS FIX。** 建议至少关闭 R-B1、R-B2，并完成 R-M1 ~ R-M4 的输入/输出面闭环，再进入 Milestone 3。

---

> 备注：本报告只做复核，未修改任何代码。所有探针均在临时目录运行，未污染 `backend/data/`。
