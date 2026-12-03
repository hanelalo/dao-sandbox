# 天道沙盒（DaoSandbox）Milestone 1 修复复核报告（Review 2）

> 复核对象：`docs/review-Milestone-1.md` 中 B-1、M-1 ~ M-3、m-1 ~ m-14 的修复结果。
>
> 复核日期：2026-12-03
>
> 复核结论：**PASS（M1 验收通过，可进入 Milestone 2）**
>
> 原 1 个 Blocker + 3 个 Major 已全部关闭；复核新发现 **1 个 Major（R-1）** 与 **2 个 Minor（R-2、R-3）**，另有 3 项非阻塞观察（R-4 ~ R-6）。

---

## 0. 复核执行记录

| 项目 | 结果 |
|---|---|
| `cd backend && .venv/bin/pytest -v` | **85 passed in 0.67s**，本次无 warning |
| `.venv/bin/ruff check .` | **All checks passed!** |
| `.venv/bin/mypy` | **Success: no issues found in 13 source files** |
| 200 线程 × 2MB 同目标 `save_world` 压力测试 | **ok=200, errors=0**，最终文件合法，无 `.tmp` 残留 |
| 显式 `visible_to=[]` 探针 | schema 保留 `[]`；角色上下文正确排除 |
| 私有事件 `actor_name="毒娘子"` 探针 | **发现 R-1：泄漏到林渊上下文** |
| `format_public_history` + `visible_to=[]` 探针 | **发现 R-2：`[]` 事件仍进入 public history** |
| `initial_conflict` 含隐藏机缘名探针 | **发现 R-3：scene_intro 未拦截隐藏机缘名** |

复核使用临时目录执行额外探针，未修改 `backend/data/` 存档。

---

## 1. 原 Review 修复状态

| 原编号 | 状态 | 复核证据 |
|---|---|---|
| **B-1** `visible_to=[]` fail-open | ✅ 已修复 | `backend/app/schemas/scene.py:51` 改为 `list[CharacterId] \| None = None`；`:107-117` 仅在 `None` 时视为省略；新增 `test_explicit_empty_visible_to_is_not_broadcast`、`test_character_turn_cannot_be_invisible_to_itself` |
| **M-1** 并发共享 `.tmp` | ✅ 已修复 | `backend/app/core/state_manager.py:25-37` 按路径 `RLock`；`:260-280` `tempfile.mkstemp` 唯一临时文件 + 文件/目录 `fsync`；`:155-163` `create_scene` 锁内检查；64 线程测试与 16 线程单赢家测试通过；200 线程额外压力测试 0 失败 |
| **M-2** `Character.status` 未进 Prompt | ✅ 已修复 | `backend/app/core/context_builder.py:85-92` 传入 `status`；`backend/app/prompts/character_tail.j2:5-7` 渲染生命/负面状态；`backend/app/prompts/referee_resolve.j2:15-16` 增加 `character_status`；新增对应测试 |
| **M-3** 跨 Agent 字段透传 | ✅ 已修复 | `backend/app/schemas/agent_io.py:98-102` 新增 `PickActorParticipant`；`backend/app/prompts/pick_actor.j2:4-6` 显式只渲染 id/name；`backend/app/core/context_builder.py:132-141` 新增 `format_public_history`；新增对应测试 |
| **m-1** guard 覆盖 | 🟡 大部分修复，仍有缺口 | `_hidden_truth_phrases` 覆盖完整真相 + 子句；`_hard_secret_phrases` 覆盖隐藏机缘；但 `scene_intro` 仍只查 hidden truth，不查 hidden opportunities（见 R-3） |
| **m-2** 硬编码模型名 | ✅ 已修复 | `backend/app/config.py:31-32` 改为必填 `Field(min_length=1)`；`.env.example:6-9` 标注必填；新增 `tests/test_config.py` |
| **m-3** SDK 隐式重试 | ✅ 已修复 | `backend/app/core/llm_gateway.py:64-70` `max_retries=0`；空 choices 可重试；408 纳入 transient；新增对应测试 |
| **m-4** 双 System 消息 | ✅ 已修复 | `backend/app/core/llm_gateway.py:102-118` 合并进已有 System；新增 `test_schema_instruction_is_merged_into_existing_system_message` |
| **m-5** `immutable_core` 未强制 | ✅ 已修复 | `backend/app/schemas/character.py:21-36` `frozen=True`；`backend/app/core/state_manager.py:117-138` 保存时比对磁盘值，需显式 `allow_immutable_core_change=True`；新增两个测试 |
| **m-6** 空 thought/intent/hp | ✅ 已修复 | `backend/app/schemas/scene.py:47-48` 改为 `NonEmptyStr`；`backend/app/schemas/agent_io.py:34-38` `hp: NonEmptyStr`；新增测试 |
| **m-7** 快照缺 chapters | ✅ 已修复 | `backend/app/core/state_manager.py:210-222` 增加 `chapters/*.md`；新增 `test_snapshot_includes_chapters` |
| **m-8** `state_diff` 任意结构 | ✅ 已修复 | `backend/app/schemas/scene.py:9,52` 改为 `RefereeStateDiff`；新增 `test_scene_event_state_diff_rejects_arbitrary_shape` |
| **m-9** 上下文完整性 | ✅ 已修复 | 注入 `status`、`known_names`、时钟、倒计时、公开传闻、在场角色；关系显示名；新增测试 |
| **m-10** 文档漂移 | ✅ 已修复 | `docs/02_Architecture.md:10`、`docs/03_Detailed_Design.md:38,299`、`ROADMAP.md:33` 已统一为 TanStack Start；Token 统计明确为 V1.5；`state_diff` 拦截明确为 M2 |
| **m-11** 测试缺口 | ✅ 大幅补齐 | 54 → 85 项；并发、空 `visible_to`、隐藏机缘、status、pick 模板、SDK 重试等均有覆盖 |
| **m-12** M2 服务层校验 | 📌 已写入 M2 计划 | `ROADMAP.md:27-28` |
| **m-13** lint/type | ✅ 已修复 | `backend/pyproject.toml:8-22`；`backend/requirements-dev.txt:5-6` |
| **m-14** Starlette warning | ℹ️ 本次未出现 | 85 passed 无 warning |

---

## 2. 复核新发现

### [Major] R-1：私有事件的 `actor_name` 会经 `_resolve_names` 泄漏给其他角色

**位置**

- `backend/app/core/context_builder.py:157-173` `_resolve_names`
  - `:164-166`：从**所有** `scene.events` 收集 `actor_name`，没有按 `visible_to` 过滤。
- `backend/app/core/context_builder.py:175-206` `_format_scene_intro`
  - `:192-197`：用该 names 映射渲染“在场角色”。
- `backend/app/prompts/character_tail.j2:9-14`：用该 names 映射渲染关系网姓名。

**复现**

构造场景：

- 参与者：`char_lin`、`char_su`
- 事件：`CHARACTER_TURN`，`actor_id="char_su"`，`actor_name="毒娘子"`，`visible_to=["char_su"]`
- `private_thought`：“不能让他知道我是毒娘子。”

探针结果：

```text
secret alias in Lin context: True
private speech in Lin context: False
secret alias with known_names: False
```

即：苏晚的私有事件正文没有进入林渊上下文，但她的化名“毒娘子”通过 `_resolve_names` 进入了林渊的“在场角色”与关系网展示。传入完整 `known_names` 后泄漏消失。

**影响**

- 违反“未参与事件不得注入”隔离红线的一个窄边角：泄漏的是事件元数据 `actor_name`，不是 `private_thought`，但同样来自林渊不可见的事件。
- 当前示例数据不触发（`actor_name` 都是公开姓名）；M2 一旦产生“化名/伪装 + 私有事件 + 未传 `known_names`”，就会触发。
- `ROADMAP.md:28` 已约定“角色演戏传入 `known_names`”，这会缓解；但 `known_names` 仍是可选参数，默认路径不安全。

**修复方案**

在 `_resolve_names` 中只收集当前角色可见事件的 `actor_name`：

```python
for event in scene.events:
    if event.visible_to is not None and character.id not in event.visible_to:
        continue
    if event.actor_id and event.actor_name:
        names[event.actor_id] = event.actor_name.strip()
```

或者更严格：要求服务层为所有参与者传入权威 `known_names`，并移除/降级事件名 fallback。

**回归测试**

- 新增 `test_private_event_alias_is_not_leaked_to_other_character`：上述场景断言“毒娘子”不在林渊上下文中。
- 再加一条传入 `known_names={"char_su": "苏晚"}` 的断言，确认使用公开姓名。

---

### [Minor] R-2：`format_public_history` 忽略 `visible_to`，`visible_to=[]` 仍进入 public history

**位置**

- `backend/app/core/context_builder.py:132-141`

**复现**

```text
public history: '【天道事件】NOBODY-SECRET-EVENT\n【天道事件】BROADCAST-EVENT'
char view:      '【天道事件】BROADCAST-EVENT'
```

即：`visible_to=[]` 的“无人可见”天道事件不会进入任何角色上下文，但会进入 `format_public_history`。现有测试 `test_public_history_never_contains_private_thoughts` 还明确把仅苏晚可见的事件纳入 public history，说明当前语义是“所有事件，只要不含内心”。

**影响**

- 对**裁判**：裁判本身是客观世界仲裁者，能看到 `hidden_truth`，看到 `[]` 事件可以解释为“全知”，但模板写的是“本场公开事件”，语义不一致。
- 对**选角**：`pick_actor.j2` 使用 `visible_history`；把 `[]` 的无人可见秘密发给 FAST_MODEL 是不必要的信息暴露。它只输出一个 `actor_id`，不需要这类秘密。

**修复建议**

- 拆成两个方法并明确语义：
  - `format_referee_history(scene)`：所有客观事件（无内心），裁判全知；
  - `format_pick_history(scene)`：排除 `visible_to == []`；是否纳入私有子集按产品语义决定。
- 或保留一个方法但增加 `exclude_nobody: bool = False`，并在 docstring/测试中明确。
- 新增 `test_public_history_excludes_nobody_visible_events`。

---

### [Minor] R-3：`scene_intro` 的静态 guard 不检查隐藏机缘名

**位置**

- `backend/app/core/context_builder.py:208-226` `_assert_static_no_leak`
  - `:217-221`：System 用 `_hard_secret_phrases`（hidden truth + 隐藏机缘）
  - `:222-226`：`scene_intro` 只用 `_hidden_truth_phrases`（仅 hidden truth）

**复现**

将 `scene.initial_conflict` 设为“角落里的残缺剑意石碑似乎有古怪”，并把“残缺剑意石碑”作为 `hidden_opportunities[0].name`：

```text
hidden opportunity name in scene_intro ALLOWED; present: True
```

而把同一名称放进 `evolving_profile.temperament` 时，System guard 会正确拦截（`test_hidden_opportunity_in_system_is_blocked`）。

**影响**

- 如果“隐藏机缘名”被视为秘密，则天道作者误把机缘名写进场景设定时会漏过 guard。
- 如果“机缘名”被视为场景中可见的线索（例如石碑本身可见），则 System 拦截反而过严；当前策略是**不对称且未文档化**。

**修复建议（二选一，并加测试）**

- 若机缘名保密：`scene_intro` 也使用 `_hard_secret_phrases(world, scene)`。
- 若机缘名可出现在场景描述：在代码注释/文档中明确“System 拦截，scene_intro 放行”，并加一条测试固化该策略。

---

## 3. 其他非阻塞观察

| 编号 | 说明 | 建议 |
|---|---|---|
| R-4 | `backend/app/core/llm_gateway.py:64-70` 创建的 `AsyncOpenAI` 客户端没有 `aclose()`；本地单例影响很小。 | M2 加 FastAPI lifespan / `aclose`。 |
| R-5 | `backend/app/core/state_manager.py:25-37` 的 `_PATH_LOCKS` 是进程内 `RLock`；唯一临时文件已避免共享 `.tmp` 损坏，但多 worker 下 `create_scene` 仍可能 last-writer-wins。当前 `uvicorn` 单 worker 命令无问题。 | 若未来 `--workers > 1`，改为 `fcntl.flock` 锁文件。 |
| R-6 | `docs/review-Milestone-1.md` 仍写 NEEDS FIX，ROADMAP 已写修复完成。 | 本文件作为复核记录；可将原 Review 标记为“已被 Review 2 复核”。 |

---

## 4. 最终判定

| 维度 | 结果 |
|---|---|
| 原 Blocker B-1 | ✅ 关闭 |
| 原 Major M-1 ~ M-3 | ✅ 关闭 |
| M1 DoD（测试 / 初始 JSON / 隔离证明） | ✅ 满足 |
| 新增阻塞问题 | ❌ 无 |
| 新增 Major 边角 | ⚠️ R-1（建议 M2 接线前修复，或确保 `known_names` 全量传入） |
| 新增 Minor | R-2、R-3（M2 处理即可） |

**结论：PASS，可进入 Milestone 2。**

建议的下一步：

1. 修复 R-1（约 5 行改动）并补回归测试；
2. 在 M2 接入 `pick_actor` / `referee` 时处理 R-2，明确 `visible_to=[]` 的可见性策略；
3. 在 M2 前决定 R-3 的产品语义（机缘名是秘密还是可见线索），再决定是否扩展 guard；
4. M2 生命周期中补 `AsyncOpenAI.aclose()`（R-4）。

本次复核除新增本报告外，未修改任何代码。
