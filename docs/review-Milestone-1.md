# 天道沙盒（DaoSandbox）Milestone 1 后端 Code Review

> 审计范围：`backend/app/**`、`backend/tests/**`、`backend/data/**`、`backend/.env.example`、依赖清单，以及 `AGENTS.md`、`ROADMAP.md`、`docs/02_Architecture.md`、`docs/03_Detailed_Design.md`。
>
> 审计日期：2026-12-03
>
> 审计结论：**NEEDS FIX**（1 个 Blocker / 3 个 Major / 约 12 个 Minor）

---

## 0. 审计执行记录

- **环境**：macOS，Python 3.13.1，pytest 9.2.0，pytest-asyncio 1.5.0
- **命令**：`cd backend && .venv/bin/pytest -v`
- **结果**：**54 passed, 1 warning in 0.53s**
  - 唯一 warning：`StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.` 来自 FastAPI/Starlette 测试客户端，不是项目代码失败。
- **额外探针**（均在临时目录执行，未污染 `backend/data/`）：
  - 显式 `visible_to: []` 的实际行为
  - 200 线程同目标原子落盘压力测试
  - 隐藏真相“子句”是否能绕过 `_assert_no_leak`
  - 隐藏机缘 / `key_items` 是否进入角色 Prompt
  - 初始 4 个 JSON 的 `extra="forbid"` 严格校验
- **未修改任何代码。**

---

## 1. Review 结论

> **NEEDS FIX**（1 个 Blocker / 3 个 Major / 约 12 个 Minor）

M1 的 DoD 字面要求基本满足，54 项测试全绿；但发现 **1 个测试未覆盖的信息隔离边界缺陷（Blocker）**，以及 **3 个进入 M2 前应修复的架构问题（Major）**。修复 B-1、M-1 ~ M-3 后，可以 PASS 进入 Milestone 2。

---

## 2. 逐项核查结果

| # | 审计项 | 结论 | 关键证据 |
|---|---|---|---|
| 1 | 信息隔离防穿帮 | **代码层基本通过，但存在 1 个 Blocker** | 角色 Prompt 无 `hidden_truth`、无他人 `private_thought`、无未可见事件；但 `visible_to=[]` 会 fail-open 广播（B-1） |
| 2 | 原子落盘与快照 | **字面要求通过，并发场景存在 Major 缺陷** | `.tmp` 与目标同目录、`os.replace`、`fsync`、异常清理均已实现；但固定 `.tmp` 文件名无锁，多线程写同一目标 200 次失败 138 次（M-1） |
| 3 | Prompt Caching 顺序与 LLM 网关 | **通过** | System 仅含基调 + `immutable_core` + `evolving_profile`；动态认知卡 / 关系 / 修为在最后一条 User；重试确实拼接了具体校验错误；强/快模型路由正确（Minor 见 m-2 ~ m-4） |
| 4 | 三层成长边界与范围合规 | **Schema 层通过，强制力不足** | `immutable_core` / `evolving_profile` 已分离；`ReflectionOutput` 禁止 profile 字段；无数据库/向量库/TODO/M2 业务代码；但 `immutable_core` 并未真正不可变（m-5） |

---

## 3. 详细发现

### [Blocker] B-1：`visible_to=[]` 被静默当成“全员广播”，隔离边界 fail-open

**位置**
- `backend/app/schemas/scene.py:45`：`visible_to: list[CharacterId] = Field(default_factory=list)`
- `backend/app/schemas/scene.py:101-103`：
  ```python
  if not event.visible_to:
      # 未显式声明可见范围时，默认对全场在场角色广播。
      event.visible_to = list(self.participants)
  ```

**问题**

Pydantic 无法区分“字段省略”和“显式传入空数组”。`if not event.visible_to` 对两者都成立。探针结果：

```text
explicit empty visible_to -> ['char_lin', 'char_zhao']
```

也就是说，调用方显式传入 `visible_to: []`（意图“无人可见”）时，事件会被广播给所有参与者。该事件中的 `private_thought` 仍然会被 `format_visible_history` 剔除，所以不是“他人内心”泄露；但 `speech` 与 `referee_result` 会进入所有角色上下文。代码注释写的是“未显式声明时”，实际却把“显式声明为空”也当成未声明，行为与注释矛盾。

**影响**

- 未来 `POST /api/scenes/{id}/inject` 支持可选 `visible_to`；天道投放一个只想让某几人知道、甚至无人知道的事件时，可能被全员看到。
- 这是信息隔离边界的 fail-open 默认值，属于红线问题。
- 当前测试 `test_scene_defaults_visible_to_all_participants` 只测了“省略字段”，没有覆盖“显式空数组”，所以 54 项测试全绿也发现不了。

**修复方案**

```python
# scene.py:45
visible_to: list[CharacterId] | None = None

# scene.py 校验器
if event.visible_to is None:
    event.visible_to = list(self.participants)
# 显式 [] 保持为 []：
# - DIVINE_INJECT：无人可见（由业务语义决定，也可选择拒绝空数组）
# - CHARACTER_TURN：现有 "actor_id not in visible_to" 检查会拒绝，行为合理
```

**新增测试**

- `test_explicit_empty_visible_to_is_not_broadcast`
- 保留现有 `test_scene_defaults_visible_to_all_participants`（省略字段仍广播）

---

### [Major] M-1：并发写入共享固定 `*.tmp`，无锁，导致写入失败与潜在损坏

**位置**

- `backend/app/core/state_manager.py:204-216` `_atomic_write_json`
  - `:207`：`tmp_path = path.with_name(f"{path.name}.tmp")`
  - `:214`：`os.replace(tmp_path, path)`
  - `:215-216`：`finally: tmp_path.unlink(missing_ok=True)`
- `backend/app/core/state_manager.py:101-108` `create_scene` 的 check-then-act

**问题**

所有写同一目标文件的调用共享同一个 `world.json.tmp` / `scene_x.json.tmp`。两个线程/协程同时写入时：

- 一方 `os.replace` 成功后，另一方的 `os.replace` 可能因源文件已被 `finally` 删除而抛出 `FileNotFoundError`；
- 两个写者同时打开、截断、写入同一个临时文件时，可能交错写入，产生混合 JSON；
- `create_scene` 的 `if path.exists()` 与 `save_scene()` 之间存在 TOCTOU。

压力测试结果：

```text
200 threads -> ok=62, errors=138（全部 FileNotFoundError）
40 threads、2MB payload -> ok=13, errors=27
最终文件在本次测试中仍可解析，但共享临时文件的写入路径不安全
```

**影响**

- M1 单进程顺序调用通常不会触发；但 M2 的 `SettleService` 使用 `asyncio.gather`、前端重试/双击、或多线程/多 worker 场景会触发。
- 失败意味着本轮状态没有落盘；交错写入可能损坏存档，直接违反 AGENTS 红线 1（原子落盘防损坏）与红线 5（并发安全）。

**修复方案**

1. 每次写入使用**唯一临时文件**，且仍在目标同目录：
   ```python
   import tempfile
   fd, tmp_name = tempfile.mkstemp(
       dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
   )
   tmp_path = Path(tmp_name)
   try:
       with os.fdopen(fd, "w", encoding="utf-8") as handle:
           json.dump(payload, handle, ensure_ascii=False, indent=2)
           handle.write("\n")
           handle.flush()
           os.fsync(handle.fileno())
       os.replace(tmp_path, path)
   finally:
       tmp_path.unlink(missing_ok=True)
   ```
2. 对同一路径加锁（单进程用 `threading.Lock` / `asyncio.Lock`；多进程用 `fcntl.flock` 锁文件），并在锁内完成 `create_scene` 的“检查存在 + 快照 + 写入”。
3. 可选：`os.replace` 后对父目录执行一次 `fsync`，提升断电后的目录项持久性。
4. 新增并发测试：`ThreadPoolExecutor` 多线程写同一 `StateManager`，断言零异常且最终 JSON 合法；并发 `create_scene` 断言只有一个成功。

**备注**：如果团队认为 M1 明确只允许单进程顺序调用，可以把这条降为 Major 而非 Blocker；但从 M2 的并发结算设计看，建议现在就修。

---

### [Major] M-2：`Character.status` 未进入任何 Prompt；裁判能改状态却看不到当前状态

**位置**

- `backend/app/core/context_builder.py:70-75`：`dynamic_tail` 只传 `cognitive` / `rels` / `prog`
- `backend/app/prompts/character_tail.j2:1-16`：无 `status`
- `backend/app/prompts/referee_resolve.j2:9-16`：只传 `dynamic_state`、`hidden_opportunities`、`visible_history`
- `backend/app/schemas/character.py:16-19, 63`：`CharacterStatus` 与 `status` 字段
- `backend/app/schemas/world.py:40-43`：`DynamicState` 只有 `locations` / `key_items` / `public_rumors`
- `backend/app/schemas/agent_io.py:40-44`：`RefereeStateDiff.character_status`

**问题**

`Character.status`（`hp` / `alive` / `debuffs`）在整个 Prompt 组装链路中从未被渲染：

- 角色 Agent 看不到自己受伤、中毒、负面状态；
- 裁判 Prompt 也没有“在场角色当前状态”的槽位，而 `RefereeOutput` 却允许输出 `character_status`；
- `World.dynamic_state` 不包含角色状态，所以裁判无法从现有上下文中可靠判断“这个角色还能不能行动”。

**影响**

- 角色可能在 `hp="重伤"`、`debuffs=["灵力紊乱"]` 时仍按健康状态行动；
- 裁判可能重复施加/无视已有伤势，`state_diff` 变成“只写不读”的状态；
- 这不是安全泄露，而是 M2 结算闭环的正确性缺陷，属于 Major。

**修复方案**

1. 在 `character_tail.j2` 增加动态状态块，并让 `ContextBuilder` 传入 `status=character.status`：
   ```jinja
   【你的身体状态】
   - 生命：{{ status.hp }}
   - 负面状态：{% if status.debuffs %}{{ status.debuffs | join('、') }}{% else %}无{% endif %}
   ```
2. 在 `referee_resolve.j2` 增加 `character_status`（仅本场参与者）：
   ```jinja
   【在场角色当前状态】
   {{ character_status | json_pretty }}
   ```
   由 M2 的 `StageService` 传入 `{char_id: {"hp": ..., "alive": ..., "debuffs": [...]}}`。
3. 新增测试：构造 `hp="轻伤"`、`debuffs=["左臂剑伤"]` 的角色，断言这些文本出现在最后一条 User 消息 / 裁判 Prompt 中。
4. M2 还应检查 `alive=False` 的角色不进入 `pick_next_actor` 候选、不参与 `next_turn`。

---

### [Major] M-3：跨 Agent 模板的“字段透传”契约不安全，`pick_actor.j2` 与 `visible_history` 有泄露风险

**位置**

- `backend/app/prompts/pick_actor.j2:4`：`{{ participants | json_pretty }}`
- `backend/app/prompts/pick_actor.j2:7`：`{{ visible_history }}`
- `backend/app/prompts/referee_resolve.j2:15-16`：`{{ visible_history }}`
- `backend/app/core/context_builder.py:89-110` `format_visible_history`
  - `:101-105`：当前角色自己的事件会输出 `event.private_thought`

**问题**

1. `pick_actor.j2` 对 `participants` 做通用 `json_pretty` dump。如果 M2 服务图省事传入：
   ```python
   [char.model_dump(mode="json") for char in participants]
   ```
   那么 `private_memory`、`cognitive_card`、`relationships`、`evolving_profile` 等全部会进入 FAST_MODEL 的 Prompt。选角模型只需要 `id` / `name`，却会收到整份角色档案。
2. `format_visible_history` 是**角色视角**：它会输出当前角色自己的 `private_thought`。如果 M2 把它复用于裁判或选角：
   - 裁判会看到角色内心，违背“绝对中立、只裁决客观世界”；
   - 选角模型会看到不必要的内心戏。
3. 当前测试 `tests/test_prompts.py:137-153` 传入的是 `[{"id": ..., "name": ...}]` 最小列表，因此测试通过，但模板本身没有约束字段形状，属于“测试通过但契约不安全”。

**影响**

- 把角色私有数据发送给本不该看到它的 Agent（以及模型供应商），违背信息隔离的设计精神；
- 使 FAST_MODEL 的 Prompt 膨胀、成本上升；
- 如果 M2 的 `reflection.j2` / `evolution.j2` 的 `visible_log` 也直接塞 `scene.model_dump()`，会把他人 `private_thought` 带进复盘/蜕变上下文。

**修复方案**

1. 定义最小 DTO：
   ```python
   class PickActorParticipant(StrictModel):
       id: CharacterId
       name: NonEmptyStr
   ```
   服务层只传这个 DTO；`pick_actor.j2` 改为显式渲染：
   ```jinja
   {% for p in participants %}- {{ p.id }}｜{{ p.name }}
   {% endfor %}
   ```
   不要使用通用 `json_pretty` dump。
2. 在 `ContextBuilder` 增加 `format_public_history(scene)`：
   - 只输出 `DIVINE_INJECT` 与“他人的 speech + referee_result”；
   - **绝不输出任何 `private_thought`**；
   - 供裁判 / 选角使用。
3. 明确各 Agent 的过滤契约并写入文档：
   - 角色演戏 / 复盘 / 蜕变：`format_visible_history(character, scene)`（含自己的内心，不含他人内心）
   - 裁判 / 选角：`format_public_history(scene)`（不含任何内心）
4. 新增测试：
   - 把完整 `Character.model_dump()` 传给选角模板，断言 `private_memory` / `cognitive_card` 不出现在渲染结果；
   - `format_public_history` 对所有角色内心做反向断言。

---

### [Minor] 其余问题

| ID | 位置 | 问题 | 修复建议 |
|---|---|---|---|
| m-1 | `context_builder.py:112-131` | `_assert_no_leak` 只匹配**完整** `hidden_truth` 字符串。注入隐藏真相的一个子句（“石室中央的【筑基丹】表面涂有无色慢性散功毒”）时，guard 未拦截；也不检查 `hidden_opportunities` 与 `dynamic_state`。另外，角色未来合法得知部分真相时会误报。 | 维护一个“禁止字符串集合”（`hidden_truth`、隐藏机缘的 name/trigger/reward、`key_items` 的 key/value），对非空秘密做子串检查；明确 guard 是兜底而非主要隔离机制；增加“他人内心被污染”与“隐藏机缘不得出现”的反向测试。 |
| m-2 | `config.py:30-31`；`.env.example:7,9` | `strong_model = "gpt-4o"`、`fast_model = "gpt-4o-mini"` 是硬编码模型名。没有硬编码 API Key（好），但审计清单要求“没有任何硬编码模型名”。 | 将 `strong_model` / `fast_model` 改为必填（无默认值），缺少时启动报错；或明确它们是“可覆盖的 fallback”并写进文档。 |
| m-3 | `llm_gateway.py:64-68` | `AsyncOpenAI` 默认自带 `max_retries=2`，会与网关自己的 `llm_api_max_retries=2` 叠加，实际重试次数可能远超配置；`_is_transient` 未把 408 视为瞬时错误；`_extract_content` 在 `choices` 为空时直接抛 `LLMStructuredOutputError`，不会重试。 | 构造客户端时传 `max_retries=0`，让网关独占重试策略；把 408（可选 409）纳入 transient；空 choices 可考虑重试一次。 |
| m-4 | `llm_gateway.py:97-104`；`:212` | `json_object` 模式会在调用方 System 之前再插入一条 System，部分 OpenAI 兼容厂商只接受单条/首条 System；`json_schema` 模式使用 `"strict": False`，与“强制 Structured Outputs”的表述不完全一致。 | 若已有 System，把 schema instruction 合并进原 System（保持人设在前），否则再插入；`strict` 的选择与限制写进注释/文档，或生成 strict 兼容 schema。 |
| m-5 | `character.py:22-27`；`common.py:37-40`；`state_manager.py:82-84` | `ImmutableCore` 并未真正不可变：`validate_assignment=True` 允许 `char.immutable_core.name = ...`。Schema 层面分离了，但没有强制“不可改写”。 | 给 `ImmutableCore` 加 `frozen=True`；并在 `StateManager.save_character` 中与磁盘现有值比较，发现 `immutable_core` 变化直接 `StateError`。M2 的 `SettleService` 落地前必须加。 |
| m-6 | `scene.py:41-42, 50-58`；`agent_io.py:34-38` | `SceneEvent.private_thought` / `action_intent` 使用 `TrimmedStr`，校验器只检查 `None`，因此空字符串可以通过；`CharacterStatusChange.hp` 也允许空串。 | 对 `CHARACTER_TURN` 的 `private_thought` / `action_intent` 使用 `NonEmptyStr` 或改为 `if not ...`；`hp` 与 `CharacterStatus.hp` 对齐为 `NonEmptyStr`。 |
| m-7 | `state_manager.py:154-165` | `_snapshot_sources` 只复制 `world` / `timeline` / `characters` / `scenes`，不包含 `chapters/`。M4 离线成文的 Markdown 不会进入“场景前快照”。 | 增加 `chapters/*.md`，或改为复制 `data/**`（排除 `snapshots/`）。 |
| m-8 | `scene.py:46` | `SceneEvent.state_diff: dict[str, Any]` 会绕过 `RefereeStateDiff` 的 Pydantic 校验；手工编辑或旧存档可以携带任意结构。 | 将持久化字段改为 `RefereeStateDiff`（注意避免循环导入）或定义共享的 `SceneStateDiff`，加载时严格校验。 |
| m-9 | `character_tail.j2:5-10`；`context_builder.py:55-61` | 关系网以 `char_zhao` 这样的 ID 展示，模型需要自己映射到“赵无极”；角色 Prompt 也没有在场名单、世界时钟/倒计时、公开传闻。 | 传入最小 `{id: name}` 映射并把关系渲染为“赵无极（char_zhao）”；场景级消息增加 `clock.time_desc` / `ticking_clocks` / `public_rumors`。**注意**：不要整体注入 `dynamic_state`，其中 `key_items` 含“带毒筑基丹 / 蚀骨粉”等秘密；只注入明确公开的字段。 |
| m-10 | `docs/02:41,49`；`docs/02:10`；`ROADMAP:30`；`AGENTS:17`；`docs/03:38` | 文档漂移：`LLMGateway` 声称“Token 成本统计/计费”未实现；`StateManager` §5.4 的非法 `state_diff` / 复活拦截未实现；前端技术栈 AGENTS 写 TanStack Start + shadcn/ui，但 docs/02 与 ROADMAP 仍写 Vite + React + Zustand。 | M2 前统一文档：Token 统计是 M1 还是 M2；非法状态拦截放 M2；前端以 AGENTS 为准更新 docs/02、docs/03、ROADMAP。 |
| m-11 | `tests/` | 测试缺口：显式空 `visible_to`、并发落盘、他人内心被污染时的 guard、隐藏机缘/`key_items` 反向断言、`status` 进入 Prompt、选角模板私有字段、网络瞬时重试、`world`/`character` 的 extra 字段、场景文件名与 ID 不一致。 | 按上述修复项补测试；其中 B-1 / M-1 / M-2 / M-3 的测试应作为回归测试保留。 |
| m-12 | M2 服务层（尚未实现） | M2 必须补的服务层校验：裁判 `state_diff` 只能改本场参与者且不得复活死者；`pick_actor` 只能选在场且存活角色；`reflection.relationship_updates` 不得包含自己/非在场角色；`triggered_opportunity_id` 必须属于本场 `hidden_opportunities`。 | 写进 M2 的 DoD / 单元测试，不要只依赖 Pydantic 的 ID 格式校验。 |
| m-13 | `pyproject.toml:1-6` | 只有 pytest 配置，没有 mypy/pyright/ruff 等静态检查；AGENTS 要求“类型注解完备”，但无 CI 强制。 | 增加 `mypy` 或 `pyright` + `ruff` 配置，纳入 M1/M2 验证命令。 |
| m-14 | 测试输出 | `StarletteDeprecationWarning`（httpx → httpx2）是依赖层警告，不影响本次通过。 | 关注 Starlette/FastAPI 升级说明，后续切换 `httpx2` 或忽略。 |

---

## 4. 已验证正确的关键点

以下不是客套，是逐项核对后确认没问题的部分：

1. **角色信息隔离（M1 核心路径）**
   - `ContextBuilder` 角色 Prompt 中没有 `world.objective_world.hidden_truth`、没有其他角色的 `private_thought`、没有 `visible_to` 不含当前角色的事件。
   - 没有把整个 `World` / `Event` 对象 `model_dump_json()` 塞进角色模板；角色路径逐字段渲染 `core` / `profile` / `cognitive` / `rels` / `prog`。
   - 测试包含明确的**反向断言**：`test_context_builder.py:41-94`（`hidden_truth not in joined`、他人内心不在、私有子集事件不在、他人 `action_intent` 不在）。
   - 额外探针确认 `残缺剑意石碑`、`玉瓶（带毒筑基丹）`、`蚀骨粉`、`青云宗护身玉佩` 均不在角色 Prompt 中。

2. **原子落盘与快照（单写者场景）**
   - `_atomic_write_json` 的 `.tmp` 通过 `path.with_name(...)` 创建在**目标同目录**，符合跨分区要求。
   - 写入后 `flush` + `os.fsync`，再 `os.replace`；异常时 `finally` 清理临时文件。
   - `test_replace_failure_keeps_original_and_cleans_tmp` 验证了 `os.replace` 失败时原文件不丢、临时文件清理。
   - `create_scene` 在首次写入前快照，快照 manifest 正确，且不包含尚未写入的新场景。
   - 初始 `world.json` + 3 个角色 JSON 通过 `extra="forbid"` 严格校验；手动对 `World` 与三个角色注入未知字段，均被拒绝。

3. **Prompt Caching 顺序**
   - 消息顺序为：`System（基调 + immutable_core + evolving_profile）` → `User（记忆 + 场景设定）` → `User（可见历史）` → `User（cognitive_card + relationships + progression）`。
   - `test_message_order_is_prompt_caching_friendly` 断言 `current_goal` 不在 System 第一条；动态字段确实置底。
   - `character_system.j2` 只包含静态/低频字段，没有把认知卡混进 System。

4. **LLM 网关**
   - `strong` / `fast` 路由由 `Settings` 决定，测试分别验证 `strong-test-model` / `fast-test-model`。
   - Pydantic 校验失败时，重试会追加原始 assistant 输出 + 包含**具体 `ValidationError` 文本与完整 schema** 的 user 指令；最多 2 次重试、共 3 次尝试，测试覆盖。
   - 没有硬编码 API Key；缺少 `OPENAI_API_KEY` 时构造客户端会抛错。
   - 网络瞬时错误有指数退避重试。

5. **范围与三层成长**
   - `Character` 严格分离 `immutable_core` 与 `evolving_profile`。
   - `ReflectionOutput` 不含 `evolving_profile` 字段（`extra="forbid"` 会拒绝多余字段）；`EvolutionProposal` 也不含 `immutable_core` 字段，模板同时有禁令。
   - 全仓无 SQLite / Postgres / Redis / 向量库 / LangChain / SQLAlchemy。
   - 全仓无 `TODO` / `FIXME` / `pass` 占位符。
   - 没有提前实现 M2 的 `StageService` / `SettleService` / `DailyService` / `WriterService`；`main.py` 仅健康检查，符合 M1 范围。

---

## 5. 残余风险（不是当前代码缺陷，但 M2 必须处理）

1. **裁判自由文本泄露隐藏真相**
   - `referee_resolve.j2` 有意让裁判看到 `hidden_truth`；裁判输出 `referee_result` 后会写入全体可见的事件。
   - 当前 `_assert_no_leak` 只匹配完整 `hidden_truth` 字符串，无法拦截“换一种说法”的泄露。
   - 建议 M2 对 `referee_result` 做后置检查，或把隐藏真相拆成“裁判可知但禁止原样输出”和“可逐步揭示”两层。

2. **角色合法得知隐藏真相时的 guard 误报**
   - 如果 M2 的复盘把角色亲历的真相写入 `private_memory`，`_assert_no_leak` 会抛出 `ContextIsolationError`，导致后续回合无法进行。
   - 需要设计“已知秘密”策略：按角色维护 allowlist，或把 guard 限制在“非本场/非亲历来源”的字段。

3. **M2 复盘/蜕变必须复用过滤后的历史**
   - `ContextBuilder.format_visible_history` 是角色视角的安全过滤器；如果 M2 直接 `scene.model_dump()` 传给 `reflection.j2` / `evolution.j2`，会泄露他人内心。
   - 这应写进 M2 的 DoD 和测试。

4. **Prompt 注入**
   - 角色记忆、场景文本、天道注入文本都可能包含指令性内容；本地单人应用风险可控，但 `inject` API 接入后应至少做长度/控制字符限制，并在 UI 上提示“天道文本会进入模型上下文”。

---

## 6. 建议修复顺序

1. **B-1**：`visible_to` 改为 `None` 表示“省略”，显式 `[]` 表示“无人可见”；补测试。**这是进入 M2 前必须做的。**
2. **M-1**：唯一临时文件 + 按路径加锁；补并发测试。**M2 并发结算前必须做。**
3. **M-2**：角色 / 裁判 Prompt 增加 `status`；补测试。**M2 裁判结算前必须做。**
4. **M-3**：最小 `PickActorParticipant` DTO + `format_public_history`；明确各 Agent 过滤契约。**M2 接入 pick/referee 前必须做。**
5. **Minor 批次**：优先 m-5（`immutable_core` 强制）、m-1（guard 覆盖）、m-6（空字段）、m-8（`state_diff` 类型）、m-11（测试）。
6. **文档**：m-10（Token 统计、StateManager §5.4、前端技术栈）在 M2/M3 开始前统一。

---

**本次未修改任何代码。** 请确认后决定：

- 由审计会话直接修复 B-1 + M-1 ~ M-3（可一并补回归测试）；或
- 交回原开发会话修复，本报告作为验收清单。
