# 天道沙盒 Milestone 2（Phase 2）代码 Review 报告

> **复核对象**：当前工作区中 Milestone 2 的未提交改动（`git status` 中的 `M` + `??`）。
> **复核基准**：`ROADMAP.md`、`docs/01_PRD.md`、`docs/02_Architecture.md`、`docs/03_Detailed_Design.md`、`docs/04_Frontend_and_Interaction_Design.md`、`AGENTS.md`、`backend/data/`。
> **复核日期**：2026-12-03。
> **复核方式**：静态阅读 + 全量测试/静态检查 + 针对性探针复现。
> **结论：NEEDS FIX**。存在 2 个阻塞问题（PATCH 局部更新导致数据丢失、模型输出中的秘密片段绕过隔离 guard），建议修复后再进入 Milestone 3。

---

## 0. 验证记录

### 0.1 命令结果

| 项目 | 命令 | 结果 |
| :--- | :--- | :--- |
| 后端测试 | `cd backend && .venv/bin/python -m pytest -q` | **124 passed in 0.93s** |
| Ruff | `.venv/bin/ruff check app tests scripts` | **All checks passed** |
| mypy | `.venv/bin/mypy` | **Success: no issues found in 31 source files** |
| 端到端演示 | `.venv/bin/python -m scripts.demo_flow` | **通过**：3 轮演戏 + 1 次注入 + 1 次结算 + 30 天快进；4 个事件；timeline 1→31 天；无 `.tmp` 残留 |
| 存档污染 | `git status --porcelain backend/data` | **干净**，测试/演示未写入 `backend/data/` |

### 0.2 针对性探针

| 探针 | 结果 |
| :--- | :--- |
| `PATCH /api/world` 仅提交 `dynamic_state.public_rumors` | `locations`、`key_items` 被清空；`clock.ticking_clocks` 在只提交 `clock.current_day/time_desc` 时也被清空 |
| `PATCH /api/characters/{id}` 仅提交 `evolving_profile.identity/temperament` | `abilities`、`traits` 被清空 |
| 同上，仅提交 `status.hp/alive`，角色原有 `debuffs=["左臂剑伤"]` | `debuffs` 被清空 |
| 让裁判返回 `referee_result="这里其实是养蛊场。"`，再推进第二轮 | 第二轮演员上下文中出现 **“养蛊场”**；`_assert_no_leak` 未拦截 |

### 0.3 M2 已完成部分（正向确认）

- `StageService`：`next_turn` 依次产出 `actor_picked -> char_acted -> turn_done`；`inject` 直写 `DIVINE_INJECT`。
- `SettleService`：并发 `reflect`（fast）、手动/自动触发 `evolution_proposals`（strong）、生成 aftermath、卸载 `override_rules`、标记 `SETTLED`。
- `DailyService`：并发简报（fast）、经验累加、瓶颈锁定、`timeline.json` 落盘。
- `WriterService`：按 POV 渲染多场已结算场景，Markdown 原子落盘。
- 服务层硬性校验：`state_diff` 仅本场参与者、不得复活死者；`pick_actor` 仅在场且存活；`relationship_updates` 不含自己/非在场；`triggered_opportunity_id` 属于本场机缘。
- ContextBuilder 契约：演戏传入 `known_names`；裁判用 `format_referee_history` + `character_status`；选角用 `format_pick_history`；复盘/蜕变复用 `format_visible_history`。
- FastAPI lifespan 管理 `AsyncOpenAI.aclose()`；全部 REST/SSE 路由已挂载；错误映射完整。
- 上一轮 Review 2 的 R-2（`format_pick_history` 排除非广播事件）、R-3（`scene_intro` 拦截隐藏机缘名）、R-4（`aclose`）均已落实。

---

## 1. 阻塞问题（Blocker）

### [Blocker] B-1：`WorldPatch` / `CharacterPatch` 的“局部更新”会静默清空嵌套字段

**位置**

- `backend/app/schemas/api.py:51-53` `WorldPatch.apply`
- `backend/app/schemas/api.py:68-72` `CharacterPatch.apply`
- 嵌套默认值来源：
  - `backend/app/schemas/world.py:22-32` `WorldClock.ticking_clocks = []`
  - `backend/app/schemas/world.py:40-43` `DynamicState.locations/key_items = {}`
  - `backend/app/schemas/character.py:15-19` `CharacterStatus.debuffs = []`
  - `backend/app/schemas/character.py:39-45` `EvolvingProfile.abilities/traits = []`

**问题**

`apply()` 使用一层字典展开合并：

```python
updates = self.model_dump(exclude_unset=True, exclude_none=True)
return World.model_validate({**world.model_dump(mode="python"), **updates})
```

`exclude_unset=True` 在 Pydantic v2 中会递归剔除未显式提交的嵌套字段（已实测），但顶层展开仍会用“只含提交字段的嵌套 dict”整体替换原嵌套对象。Pydantic 随后为未提交的嵌套字段填入默认值：

1. `PATCH /api/world {"dynamic_state": {"public_rumors": ["确认后的传闻"]}}`
   → `dynamic_state.locations` 与 `dynamic_state.key_items` 变为 `{}`，直接丢失“玉瓶（带毒筑基丹）”“残缺剑意石碑”“蚀骨粉”等核心世界状态。
2. `PATCH /api/world {"clock": {"current_day": 5, "time_desc": "第5天 戌时"}}`
   → `clock.ticking_clocks` 变为 `[]`，秘境倒计时丢失。
3. `PATCH /api/characters/char_lin {"evolving_profile": {"identity": "...", "temperament": "..."}}`
   → `abilities`、`traits` 变为 `[]`。
4. `PATCH /api/characters/char_lin {"status": {"hp": "轻伤", "alive": true}}`
   → 原有 `debuffs` 被清空。

`docs/04_Frontend_and_Interaction_Design.md` 的结算审批流程明确要求前端在用户确认后调用 `PATCH /api/world` 写入“确认后的余波传闻”。按当前实现，前端只要只提交 `public_rumors`，就会把世界地点和关键物品一起清空。这是 M2 API 契约中的数据丢失问题，属于必须修复项。

**修复方案**

实现递归深合并，而不是一层展开。例如：

```python
def _deep_merge(base: Any, patch: Any) -> Any:
    if isinstance(base, dict) and isinstance(patch, dict):
        merged = dict(base)
        for key, value in patch.items():
            if key in merged:
                merged[key] = _deep_merge(merged[key], value)
            else:
                merged[key] = value
        return merged
    return patch
```

然后：

```python
updates = self.model_dump(exclude_unset=True, exclude_none=True)
return World.model_validate(
    _deep_merge(world.model_dump(mode="python"), updates)
)
```

`CharacterPatch.apply` 同样处理。也可以改为为嵌套模型定义“全字段可选”的 Patch 子模型，并在 `apply` 中逐字段合并；但递归深合并改动更小、覆盖更完整。

**必须补充的回归测试**

- `WorldPatch` 只提交 `dynamic_state.public_rumors`：断言 `locations/key_items` 保持原值。
- `WorldPatch` 只提交 `clock.current_day/time_desc`：断言 `ticking_clocks` 保持原值。
- `CharacterPatch` 只提交 `evolving_profile.identity/temperament`：断言 `abilities/traits` 保持原值。
- `CharacterPatch` 只提交 `status.hp/alive`：断言 `debuffs` 保持原值。
- 最好再补一条 API 级测试：`PATCH /api/world` 只改传闻后，`GET /api/world` 仍能看到原有关键物品。

---

### [Blocker] B-2：裁判/角色输出中的“秘密片段”可绕过 ContextBuilder 隔离 guard

**位置**

- `backend/app/services/stage_service.py:141-165`：裁判结果 `referee_result`、角色 `private_thought/action_intent/speech` 被直接写入 `SceneEvent` 并落盘，未做输出侧安检。
- `backend/app/core/context_builder.py:109-132` `format_visible_history`：下一轮会把上一条 `referee_result` 注入角色上下文。
- `backend/app/core/context_builder.py:255-278` `_assert_no_leak`：只检查“完整 hidden_truth 子句”和“其他角色 private_thought 的完整字符串”。
- `backend/app/core/context_builder.py:280-288` `_hidden_truth_phrases`：把 hidden truth 按标点切分后只保留长度 ≥ 6 的子句。
- `backend/app/core/context_builder.py:134-140` `format_referee_history/format_pick_history`：广播事件也会进入裁判/选角/结算上下文。

**复现**

用一个脚本化裁判返回：

```python
RefereeOutput(referee_result="这里其实是养蛊场。", ...)
```

第一轮正常落盘；第二轮同一角色的 `CharacterActionOutput` 调用上下文中出现：

```text
养蛊场 in 2nd actor context: True
```

原因：`_hidden_truth_phrases` 生成的是完整子句 `"而是上古剑修设下的养蛊场"`，而不是短关键词 `"养蛊场"`；裁判用短关键词复述秘密时，子串检查无法命中。于是：

1. 秘密从裁判输出进入 `scene.events[].referee_result`；
2. 下一轮被 `format_visible_history` 注入角色上下文；
3. `_assert_no_leak` 因只做“完整子句”匹配而放行；
4. 同一广播事件还会进入 `pick_actor`、`aftermath` 等上下文。

这违反 `AGENTS.md` 的“绝对信息隔离（防上帝视角穿帮）”：角色上下文中出现了 `world.objective_world.hidden_truth` 的内容片段。虽然当前实现没有直接把 `hidden_truth` 字段传给角色，但“模型转述片段”同样构成穿帮。

**修复方案**

建议做两层修复：

1. **输出侧安检（核心）**
   - 在 `StageService.next_turn` 中，把 `action.thought/action_intent/speech` 和 `referee.referee_result` 写入 `SceneEvent` 之前，调用统一的 `ContextBuilder` 安检方法。
   - 命中 hard secret 时**不要落盘**，抛出 `ContextIsolationError` 或触发一次带“不得泄露世界真相”提示的 LLM 重试。
   - 如果 `triggered_opportunity_id` 明确触发了某机缘，可通过 allowlist 放行“该机缘自然引出的线索”，而不是放宽全局检查。
2. **扩展秘密词表**
   - 在 `WorldMeta` 增加可选 `secret_keywords: list[NonEmptyStr]`（或单独的 `world_secrets.json` 配置），把 `"养蛊场"`、`"散功毒"`、`"传送阵"` 等短关键词纳入 `_hard_secret_phrases`。
   - 注意 `"筑基丹"` 等公开物品名不应盲目加入全局禁词，否则角色自己的目标/记忆会误触发。建议由作者在 world 配置中显式维护 secret keywords，并对“可公开线索”使用 allowlist。
3. **覆盖所有角色 Agent 路径**
   - 复盘/蜕变/日常简报/作家角色 POV 也要走同一安检（见 M-7）。

**必须补充的回归测试**

- 裁判输出 `"养蛊场"`：第二轮演员上下文不得出现该词；若选择重试/失败，则场景不应落盘半轮事件。
- 裁判输出完整子句 `"而是上古剑修设下的养蛊场"`：必须被拦截（当前应已能拦截，需固化）。
- 角色自己输出 `"养蛊场"`：不得落盘并进入下一轮上下文。
- 触发合法机缘时，allowlist 行为符合预期。

---

## 2. 强烈建议修复（Major）

### [Major] M-1：裁判 Prompt 缺少本场临时规则 `override_rules`

**位置**

- `backend/app/services/stage_service.py:255-288` `_resolve`：传给裁判的上下文只有 `static_rules/hidden_truth/dynamic_state/hidden_opportunities/character_status/visible_history/actor_*`。
- `backend/app/prompts/referee_resolve.j2:1-35`：模板中没有任何 `override_rules` 槽位。

**问题**

副本的“临时规则覆写”（如“秘境内传音符失效；灵力消耗加倍”）会进入演员的 `scene_intro`（`backend/app/core/context_builder.py:226-234`），但裁判完全看不到。裁判是“绝对中立的物理与规则裁判”，缺少本场临时规则会导致裁决与副本设定冲突，例如角色遵守了禁通讯规则，裁判却按常规世界规则放行/惩罚。

**修复方案**

在 `referee_resolve.j2` 增加：

```jinja
【本场临时规则】
{{ override_rules or '无' }}
```

并在 `_resolve` 传入 `override_rules=scene.override_rules`。补一条测试，断言裁判 Prompt 中包含某个自定义规则文本。

---

### [Major] M-2：复盘 Prompt 缺少 `progression`，`bottleneck_unlocked` 与 `updated_goal` 不可靠

**位置**

- `backend/app/services/settle_service.py:161-176` `_reflect`：只传 `core` 与 `visible_log`。
- `backend/app/prompts/reflection.j2:1-20`：要求模型输出 `updated_goal`（“结合新认知、修为瓶颈与当前处境”）和 `bottleneck_unlocked`（“仅在明确满足突破条件时为 true”），但没有提供 `progression` / `bottleneck.requirement` / 当前 `cognitive_card` / `relationships` / `status`。

**问题**

模型不知道角色的瓶颈条件，却要判断“是否满足突破条件”；`bottleneck_unlocked` 直接决定是否生成 `evolution_proposals`，并触发 M-3 中的 progression 变更。这不是提示词优化问题，而是关键输入缺失。

**修复方案**

在 `reflection.j2` 增加当前状态区，并由 `_reflect` 传入：

```jinja
【你当前的认知与处境】
- 主观世界观：{{ cognitive.subjective_worldview }}
- 当前目标：{{ cognitive.current_goal }}
- 境界与经验：{{ progression.tier }}（{{ progression.exp_progress }}/100）
- 瓶颈：{% if progression.bottleneck.locked %}已锁定——{{ progression.bottleneck.requirement }}{% else %}尚未锁定{% endif %}
- 身体状态：{{ status.hp }}{% if status.debuffs %}（{{ status.debuffs | join('、') }}）{% endif %}
- 当前关系：{% for other_id, rel in rels.items() %}...{% endfor %}
```

至少必须传 `progression`；`cognitive` / `rels` / `status` 用于保持复盘连续性。补一条测试断言 `bottleneck.requirement` 文本出现在复盘 Prompt 中。

---

### [Major] M-3：`SettleService` 直接在未审批情况下修改 `progression`，与红线字面冲突且留下半升级状态

**位置**

- `backend/app/services/settle_service.py:239-264` `_apply_reflections`，尤其 `:257-264`：

```python
if reflection.bottleneck_unlocked and character.progression.bottleneck.locked:
    character.progression.bottleneck.locked = False
    character.progression.exp_progress = 0
```

**问题**

1. `AGENTS.md` 红线 3 的原文是：“普通场景结算（reflect）只更新记忆、认知卡与关系网，严禁直接修改 `evolving_profile`”。当前实现额外修改了 `progression.bottleneck.locked` 与 `exp_progress`，超出了“只更新记忆、认知卡与关系网”的字面范围。
2. `docs/03_Detailed_Design.md` §4.2 的伪代码只追加 memory、覆盖 cognitive/relationships，并在 `bottleneck_unlocked` 时生成 proposal，并没有直接解锁 progression。
3. 解锁后 `progression.tier` 和 `bottleneck.requirement` 保持不变，只把 `exp_progress` 归零；角色会处于“已破境但仍是旧境界、旧瓶颈条件”的不一致状态。代码注释也承认“具体境界名的跃迁交给作者在 X 光面板或蜕变审批中确认”，但 `EvolutionProposal` 并不包含 progression/tier，前端无法在同一个审批单里确认境界跃迁。

**修复方案（二选一，建议 A）**

- **A（推荐，与防漂移一致）**：移除 settle 中对 `progression` 的直接修改，把“瓶颈解锁”作为待审批变更返回（例如在 `SettlePayload` 增加 `progression_proposals`，或扩展 `EvolutionProposal` 包含 `progression_patch`），由前端审批后通过 `PATCH /api/characters` 落盘。
- **B（保留自动结算）**：在 `AGENTS.md` / `docs/03` 明确“progression 是确定性结算字段，不受 reflect 只更新三项的限制”，并同时决定 `tier`/`requirement` 如何推进（自动或作者确认），补齐测试。

无论选哪种，都要补一条测试固化“破境后 tier/requirement/exp_progress 的预期组合”。

---

### [Major] M-4：aftermath 使用“裁判全知历史”生成公开传闻，私密事件可能被广播

**位置**

- `backend/app/services/settle_service.py:196-225` `_aftermath`，`:211`：

```python
visible_history=self._context.format_referee_history(scene),
```

- `backend/app/core/context_builder.py:134-140` `format_referee_history`：包含 `visible_to=[]` 与私有子集事件。
- `backend/app/prompts/aftermath.j2:21-35`：要求模型输出 `public_rumors`。
- `backend/app/services/settle_service.py:227-237` `_triggered_opportunities`：把“本场已触发的机缘名”传给模型。
- `backend/app/services/settle_service.py:126-129`：将 `public_rumors` 追加到 `world.dynamic_state.public_rumors`。

**问题**

1. `format_referee_history` 是“裁判全知视图”，包含只有部分角色看见、甚至 `visible_to=[]` 无人看见的事件。aftermath 是一个“作家团队结算员”，但它的 `public_rumors` 会被写入世界并广播给所有角色；模型完全可能把私密事件写进公开传闻。Prompt 里“不得泄露任何角色未曾公开的内心”只覆盖 `private_thought`，不覆盖“私密事件”。
2. `triggered_opportunities` 把隐藏机缘名传给模型；如果模型把机缘名写进 `public_rumors`，就会进入 `scene_intro` 并触发 `_hard_secret_phrases` 的静态检查（虽然会 fail-closed，但会让下一轮角色行动 500，场景卡死）。
3. 当前没有对 `aftermath.public_rumors` 做“是否来自私密事件/是否包含机缘名”的代码级校验。

**修复方案**

- 新增 `format_public_history(scene)`（复用 `_is_broadcast`）：只包含 `visible_to is None` 或 `set(visible_to) == set(participants)` 的客观事件。
- `public_rumors` 生成只使用 `format_public_history`；`summary` / `character_notes` 可以继续使用全知历史（作者侧）。
- 不要向 public-rumor 生成段传入隐藏机缘名；如果确实需要提及已触发的机缘，使用 allowlist 且只放在作者侧 summary 中。
- 在 settle 落盘前校验 `aftermath.public_rumors`：不得包含任一私密事件的正文片段，不得包含未允许的机缘名。
- 补测试：场景含一条 `visible_to=["char_su"]` 的私密事件，断言 aftermath 的 public-rumor Prompt 中不出现该事件正文。

---

### [Major] M-5：settle 在用户确认前就把余波传闻写入世界，与 PRD/前端审批流冲突

**位置**

- `backend/app/services/settle_service.py:126-129`：settle 内直接 `append` 并 `save_world`。

**问题**

- `docs/01_PRD.md` §4.4：“战后余波单（Aftermath）……世界公开传闻（写入传闻池），支持用户人工增删确认。”
- `docs/04_Frontend_and_Interaction_Design.md` 流程三：前端弹窗让用户审阅、删除传闻，点击确认后才 `PATCH /api/world` 写入确认后的列表。
- 当前实现对“用户确认前”的传闻已经落盘；用户如果取消弹窗，传闻无法撤销（只能再 PATCH 全量列表，而 B-1 会让这个 PATCH 有数据丢失风险）。

**修复方案**

- 推荐：settle 只返回 `aftermath`，不写 `world` 传闻；由前端 `PATCH /api/world` 写入用户确认后的列表。
- 或者：`SettleRequest` 增加 `apply_aftermath: bool = False`，默认“待审批”；用户确认后再调用 `PATCH /api/world`。
- 若坚持自动写入，需要明确文档、提供撤销/编辑路径，并修正 `docs/04` 的流程描述。
- 同步更新 `test_services_settle` 与 `scripts/demo_flow.py` 中“settle 后传闻已在 world”的断言。

---

### [Major] M-6：长 LLM 调用期间存在“陈旧快照覆盖”，X 光面板/PATCH 修改会被静默回滚

**位置**

- `backend/app/services/stage_service.py:104-113` 读取 world/participants；`:167-171` 无条件保存**所有参与者**和 world。
- `backend/app/services/settle_service.py:55-59` 读取；`:122-129` 无条件保存所有参与者与 world。
- `backend/app/services/daily_service.py:39-49` 读取；`:100-103` 无条件保存所有存活角色与 world。
- `backend/app/api/characters.py:15-31`、`backend/app/api/world.py:30-34` 的 PATCH 没有使用 `SceneLocks` 或任何共享写锁。
- `backend/app/services/scene_locks.py:14-19` 只按 `scene_id` 串行化，不覆盖 `characters/world` 的实体级并发。

**问题**

`next_turn`/`settle`/`timeskip` 在加载角色与世界后，会经历数秒的 LLM 调用；期间如果用户通过右侧 X 光面板 `PATCH /api/characters/{id}`，或通过 `PATCH /api/world` 修改世界，服务结束时仍会用**开始时的旧副本**覆盖这些修改。`docs/04` 明确支持“X 光面板即时微调，下一轮推演立即生效”，因此这是用户可触发的丢失更新。

**修复方案**

- 至少：只保存真正发生变化的实体（比较 `model_dump` 前后差异），不要无条件重写所有参与者/世界。
- 更稳妥：引入与 `SceneLocks` 同级的“数据目录写锁”或实体级写锁，让 `PATCH` 与 `next_turn/settle/timeskip` 共享；或者写前重新读取并在锁内做字段级合并。
- 补一条并发测试：用可暂停的 FakeGateway 卡住 `next_turn`，期间调用 `PATCH /api/characters`，恢复后断言 PATCH 的修改仍存在。

---

### [Major] M-7：复盘/蜕变/日常/作家角色 POV 绕过 `_assert_no_leak` 安检

**位置**

- `backend/app/services/settle_service.py:161-194` `_reflect` / `_evolve`：直接 `self._context.render(...)`。
- `backend/app/services/daily_service.py:117-141` `_brief`：直接 `render`，并携带 `public_rumors`。
- `backend/app/services/writer_service.py:103-135` `_scene_block`：角色 POV 直接使用 `format_visible_history`。
- `backend/app/core/context_builder.py:105-106`：`_assert_no_leak` 只在 `build_character_messages` 内调用。

**问题**

`_assert_no_leak` 是 M1 建立的“兜底安检”，但 M2 新增的多个角色 Agent 路径没有复用它。只要场景日志/世界传闻中已经存在泄露（例如 B-2 的裁判输出、作者手动编辑、aftermath 写入），这些路径会把秘密直接送进复盘/蜕变/日常/作家 Prompt，而且不会 fail-closed。

**修复方案**

- 把 `_assert_no_leak` 提升为公开的 `ContextBuilder.assert_no_leak(...)` / `validate_character_messages(...)`。
- 在 `SettleService._reflect/_evolve`、`DailyService._brief`、`WriterService._scene_block`（角色 POV）组装完 Prompt 后调用同一安检。
- 或者把角色 Prompt 组装统一收口到 `ContextBuilder` 的方法中，避免新服务再绕过。
- 为每条路径补一条“秘密探针”测试。

---

## 3. 边界与代码质量（Minor）

| 编号 | 位置 | 问题 | 建议 |
| :--- | :--- | :--- | :--- |
| m-1 | `backend/app/services/errors.py:24-25` | `UpstreamLLMError` 已定义但未被使用，错误映射实际走 `APIError` / `LLMStructuredOutputError`。 | 要么在网关/路由中使用它，要么删除，避免死代码。 |
| m-2 | `backend/app/services/daily_service.py:34-36`、`:144-154` | `timeskip` 服务层只校验 `days < 1`，无上限；`_grow_experience` 对 `locked=True` 直接返回 0，若手工把 `exp_progress` 设成 <100 且 locked，会永久卡在低经验。 | 服务层补 `days <= 365`；明确“locked 时是否应补齐到 100”的产品语义并补测试。 |
| m-3 | `backend/app/services/writer_service.py:78-101`、`:133-135`；`backend/app/schemas/api.py:113-116`；`backend/app/prompts/writer_render.j2` | `"omniscient"` 作为 POV 哨兵未在 API Schema/文档中声明；`_pov_label` 会把哨兵字样写进 Prompt；角色 POV 仍会带 `scene.aftermath.summary`（可能含全知信息）；writer Prompt 未包含 `aftermath.character_notes`。 | 在 `WriterRenderRequest` 中显式定义 `Literal["omniscient"] \| CharacterId` 或在文档中说明；角色 POV 只使用其可见的 aftermath 信息；把 `character_notes` 作为作者侧素材加入 scenes_text。 |
| m-4 | `backend/app/schemas/scene.py:97-138`；`backend/app/services/stage_service.py:290-294` | `Scene` 不校验 `events.turn` 单调/唯一；`_next_turn` 直接取 `events[-1].turn + 1`，手工编辑或乱序数据可能导致回合号重复。 | 增加 turn 单调递增校验，或 `_next_turn` 用 `max(event.turn) + 1`。同时考虑禁止同一 `triggered_opportunity_id` 重复触发。 |
| m-5 | `backend/app/schemas/agent_io.py:124-136` | `AftermathOutput.public_rumors` 没有去重校验；模型可返回重复传闻（settle 只对 world 做一次去重）。 | 增加 `public_rumors` 唯一性 validator，或在 settle 中统一 dedupe。 |
| m-6 | `backend/app/main.py:34-41` | lifespan 中 `build_services()` 会立即构造 `LLMGateway`；没有 `OPENAI_API_KEY` 时整个应用启动失败，连 `GET /health`、`GET /api/world` 都不可用。 | 考虑懒构造网关（首次 LLM 调用时校验），或在启动时给出明确 warning 而非直接失败；至少更新启动文档。 |
| m-7 | `backend/app/api/scenes.py:56-66` | SSE `error` 事件直接返回 `str(exc)`，可能包含本地路径、校验错误或模型输出片段。 | 返回稳定的用户可读消息 + `error_type`，详细异常只写日志；保留 `status_code` 供前端映射。 |
| m-8 | `backend/app/services/scene_locks.py:14-19` | `_locks` 字典按场景 ID 无限增长，长期运行/大量场景会积累。 | 在场景结算后清理，或使用有界 LRU；V1 影响很小。 |
| m-9 | `backend/app/prompts/daily_brief.j2` | 日常简报未包含最近 `private_memory`/当前关系，30 天快进时角色语气容易与之前脱节。 | 加入最近 3~5 条私有记忆或认知卡摘要，保持连续性。 |
| m-10 | `backend/app/services/daily_service.py:131-133` | 简报 Prompt 使用快进**开始**时的 `day/time_desc`，不是结束时间；30 天快进的简报可能写成“第1天”。 | 传 `start_day` + `end_day` 或 `end_time_desc`，并明确简报覆盖区间。 |
| m-11 | `backend/app/schemas/api.py:75-93`；`docs/04_Frontend_and_Interaction_Design.md` 创建场景表单 | `CreateSceneRequest` 没有“副本倒计时”字段，`Scene` 也没有 countdown；文档中的创建表单包含“副本倒计时”。 | 明确 V1 是否把倒计时放在 `world.clock.ticking_clocks`；若需要，补 `countdown_hours`/clock 创建与 settle 移除逻辑，否则在文档中标记为 M2 不做。 |
| m-12 | `backend/app/core/context_builder.py:157-175` | `known_names` 会覆盖可见事件的 `actor_name`；如果未来 canonical name 本身是秘密（而角色只知道化名），会反向泄露真名。 | 在文档中明确“`immutable_core.name` 视为公开名”的假设；否则改为仅在角色已知范围内使用 `known_names`。 |

---

## 4. 建议修复顺序

1. **B-1（PATCH 深合并）**：改动集中在 `schemas/api.py`，风险低，但直接关系数据完整性；优先修复并补回归测试。
2. **B-2（秘密片段输出安检）**：先落 `ContextBuilder` 的公开安检/词表能力，再接入 `StageService` 的 actor/referee 输出；同时补探针测试。
3. **M-1 / M-2**：两个 Prompt 输入缺失，改动小，直接提升核心玩法可信度。
4. **M-7**：把 B-2 的安检扩展到 settle/daily/writer，形成统一防线。
5. **M-4 / M-5**：aftermath 的“公开传闻”语义与持久化时机，建议一起设计，避免改两次。
6. **M-3**：需要产品决策（progression 是否自动结算），建议在进入 M3 前定稿。
7. **M-6**：并发写锁/变更检测，建议在 M4 前后端联调前完成。
8. 其余 Minor 可按 Milestone 3/4 的节奏处理。

---

## 5. 最终判定

| 维度 | 结果 |
| :--- | :--- |
| M2 功能闭环（演戏/注入/结算/快进/成文/路由） | ✅ 已实现，测试与 Demo 通过 |
| 原子落盘 | ✅ 本文件级 `.tmp` + `os.replace`；无残留 |
| 服务层硬性校验 | ✅ 参与者/死者/关系/机缘/Diff 校验齐全 |
| 信息隔离 | ❌ B-2：裁判/角色输出片段可绕过 guard；M-4/M-7 仍有广播与覆盖缺口 |
| PATCH / 审批流数据完整性 | ❌ B-1：嵌套字段被默认值清空 |
| 并发写安全 | ⚠️ M-6：长 LLM 调用期间存在丢失更新 |
| 测试/静态检查 | ✅ 124 passed / ruff / mypy / demo 均通过 |

**结论：NEEDS FIX。** 两个 Blocker 必须修复；Major 建议在进入 Milestone 3 前至少完成 M-1、M-2、M-7，并明确 M-3、M-4、M-5 的产品语义。

---

> 备注：本报告只做 Review，未修改任何代码。修复可由本会话按上述顺序执行，或交回原开发会话逐项处理。
