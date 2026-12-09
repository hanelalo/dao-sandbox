# 天道沙盒（DaoSandbox）V1.0 详细设计方案

> **历史基线提示**：本文件为 V1.0 详细设计基线。当前 V2.0 现行架构总览见 `docs/02_Architecture.md`，V1.5 / V1.6 / V1.7–V2.0 增量 Schema 与 API 契约详见 `docs/05_V1.5_Design.md`、`docs/06_V1.6_Design.md` 与 `docs/07_Grand_World_Design.md`。

## 1. 工程目录结构

```text
dao-sandbox/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI 入口、CORS、路由挂载
│   │   ├── config.py               # 环境变量、API Key、模型路由配置
│   │   ├── schemas/                # Pydantic v2 数据模型
│   │   │   ├── world.py
│   │   │   ├── character.py
│   │   │   ├── scene.py
│   │   │   └── agent_io.py         # LLM 强制结构化输出 Schema
│   │   ├── core/
│   │   │   ├── state_manager.py    # 本地 JSON 原子读写与快照
│   │   │   ├── context_builder.py  # 信息隔离过滤与 Prompt 拼装
│   │   │   └── llm_gateway.py      # 统一 LLM 调用、JSON 校验与重试
│   │   ├── services/
│   │   │   ├── stage_service.py    # 微观舞台单步推演与天道干预
│   │   │   ├── settle_service.py   # 软着陆结算、并发复盘与蜕变审批
│   │   │   ├── daily_service.py    # 宏观日常快进
│   │   │   └── writer_service.py   # 离线成文渲染
│   │   ├── prompts/                # Jinja2 Prompt 模板目录
│   │   │   ├── character_system.j2
│   │   │   ├── character_tail.j2
│   │   │   ├── referee_resolve.j2
│   │   │   ├── reflection.j2
│   │   │   └── evolution.j2
│   │   └── api/                    # FastAPI 路由控制器
│   ├── data/                       # 运行时存档目录（建议独立 git init）
│   │   ├── world.json
│   │   ├── timeline.json
│   │   ├── characters/             # char_{id}.json
│   │   ├── scenes/                 # scene_{id}.json
│   │   └── chapters/               # chapter_{id}.md
│   └── fixtures/initial/           # 固定初始剧本基线（测试 / 离线脚本种子）
└── frontend/                       # TanStack Start + TypeScript strict + shadcn/ui + Tailwind
```

## 2. 核心数据模型（JSON Schema）

### 2.1 世界状态 (`data/world.json`，慢变量)
`World` 只承载贯穿整部作品的**世界宪法 + 天下公告板**：全球基调、世界常识硬规则、
宏观天数时钟、大势力格局与全天下公开传闻。本场秘密、局部布景与副本倒计时属于 `Scene`。

```json
{
  "meta": {
    "title": "落日残碑",
    "tone": "冷峻写实、悬疑压抑、无机械降神",
    "theme": "资源稀缺下的信任崩塌"
  },
  "world_rules": "低魔写实修仙界。炼气期为底层，筑基期便可开宗立派。修士灵力消耗后极难恢复，肉身依然脆弱，偷袭与剧毒对高阶修士同样致命。常规远距离通讯依赖传音符。",
  "clock": {
    "current_day": 1,
    "time_desc": "第1天 戌时"
  },
  "macro_state": {
    "factions": {
      "青云宗": "落日山脉本土大宗，内门精英封锁落日谷。",
      "散修": "无宗门庇护的底层修士，彼此猜忌重于合作。"
    },
    "public_rumors": [
      {
        "id": "rumor_001",
        "content": "三日前，落日山脉异象频发，疑有古修遗府现世。",
        "created_day": 1,
        "expires_day": 15
      }
    ]
  }
}
```

> `world_rules` 交给裁判作为物理与规则裁决依据；`macro_state.factions` 只在天道面板展示；
> `macro_state.public_rumors` 会进入角色场景介绍与日常简报，因此写入前必须通过秘密安检。
>
> 公开传闻是结构化 `RumorItem`：`id` / `content` / `created_day` / `expires_day`，`id` 与 `content` 均唯一。`ContextBuilder` 只把当前天数仍在保质期内的传闻注入角色上下文；`timeskip` 推进到 `current_day > expires_day` 时用确定性代码清理过期传闻（零 LLM Token）；`settle` 的余波单只返回 `obsolete_rumor_ids` 与 `new_rumors`（含建议 `ttl_days`，默认 14 天），由作者在前端默认勾选下架、编辑新增后统一 `PATCH /api/world` 落盘。裁判单轮触发的 `new_public_rumors` 由服务层转为 `RumorItem`，自动补当前天数与 14 天保质期。

### 2.2 角色档案 (`data/characters/char_{id}.json`)
*核心改造：拆分 `immutable_core` 与 `evolving_profile`，支持长期质变成长。*
```json
{
  "id": "char_lin",
  "location": "落日谷",
  "status": {"hp": "健康", "alive": true, "debuffs": []},
  "inventory": ["青云宗护身玉佩（可抵挡一次致命物理攻击）"],
  "immutable_core": {
    "name": "林渊",
    "origin": "凡人村落出身，幼年经历过灭门",
    "core_obsession": "绝不再像凡人时期那样任人宰割"
  },
  "evolving_profile": {
    "identity": "散修",
    "temperament": "谨慎多疑、惜命、睚眦必报",
    "abilities": ["基础剑术", "阵法皮毛"],
    "traits": []
  },
  "progression": {
    "tier": "炼气后期",
    "exp_progress": 100,
    "bottleneck": {
      "locked": true,
      "requirement": "获得筑基丹或经历一次生死剑意顿悟"
    }
  },
  "cognitive_card": {
    "subjective_worldview": "宗门弟子都是伪君子，秘境里只能靠自己",
    "current_goal": "趁乱摸进秘境，寻找突破筑基的机缘"
  },
  "relationships": {
    "char_zhao": {"trust": -30, "impression": "青云宗内门弟子，傲慢且危险"}
  },
  "private_memory": [
    "【第1天】我在坊市听闻落日秘境开启，决定冒险一搏。"
  ],
  "revealed_phrases": []
}
```

> `inventory` 是角色随身的物品与保命底牌（简洁字符串描述），随角色一生保留；场内容易消耗、拾取或易主，属于动态状态而非静态人设。角色扮演 Prompt 将其放在置底的动态 User 消息中，避免物品变化破坏 Prompt Caching。
>
> `revealed_phrases` 记录天道通过 `POST /api/scenes/{id}/inject` 的 `reveal_phrases` 显式揭示给该角色的秘密短语，以及该角色亲历并触发的隐藏机缘名称；跨场景保留，是记忆类内容唯一的持久授权来源。普通 `private_memory` 不构成授权知识。

### 2.3 场景日志 (`data/scenes/scene_{id}.json`)
```json
{
  "scene_id": "scene_001",
  "mode": "DUNGEON",
  "status": "ACTIVE",
  "location": "秘境石室",
  "participants": ["char_lin", "char_zhao"],
  "initial_conflict": "石室中央有一瓶筑基丹，两人同时抵达，门口开始出现毒瘴",
  "override_rules": "秘境内空间紊乱，所有传音符彻底失效；灵力消耗速度加倍。",
  "hidden_truth": "落日秘境并非善意传承，而是上古剑修设下的养蛊场：筑基丹涂有慢性散功毒；出口传送阵只能承受两人；真正的机缘藏在焦黑残碑里。",
  "secret_keywords": ["养蛊场", "散功毒", "传送阵"],
  "local_state": {
    "环境": "石室大门正在缓慢渗入毒瘴，北侧通道已被落石封死。",
    "场上物件": ["石台中央的玉瓶（筑基丹）", "西北角落的焦黑残碑"]
  },
  "ticking_clocks": [
    {"id": "clk_realm_collapse", "name": "落日秘境毒瘴合拢、彻底崩塌", "remaining_hours": 72}
  ],
  "hidden_opportunities": [
    {
      "id": "opp_1",
      "name": "残缺剑意石碑",
      "trigger_condition": "放弃争夺丹药并观察角落焦黑石碑",
      "reward": "领悟剑意，直接解锁筑基瓶颈"
    }
  ],
  "events": [
    {
      "turn": 1,
      "type": "CHARACTER_TURN",
      "actor_id": "char_lin",
      "private_thought": "赵无极修为比我高，硬抢丹药必死，我得先示弱拖延。",
      "action_intent": "后退半步，手按剑柄但微微低头，余光扫视石室四周退路",
      "speech": "赵师兄先请，这丹药我无福消受。",
      "referee_result": "林渊后退半步，赵无极冷笑一声并未立刻动手，林渊余光瞥见角落有一块焦黑的石碑。",
      "visible_to": ["char_lin", "char_zhao"],
      "triggered_opportunity_id": null
    }
  ],
  "aftermath": null
}
```

> `hidden_truth` 是本场 / 副本专属真相，只有裁判与天道可见，**绝不注入角色上下文**；`secret_keywords` 由作者从其中提炼，用于拦截模型复述的短片段（如“养蛊场”），本身也不进入任何 Prompt。`local_state` 是角色可见的局部环境与场上无主物件；`ticking_clocks` 只在本场生效，宏观快进时仅推进当前 ACTIVE 场景，喊卡结算后随场景封存，不污染大世界。
>
> `triggered_opportunity_id` 将本场触发过的机缘固化到事件日志，供战后余波与成文使用；同一机缘在单场中不得重复触发。`aftermath` 仅在 `status=SETTLED` 后存在，结构为 `{summary, obsolete_rumor_ids, new_rumors: [{content, ttl_days}], character_notes}`；它只是待作者审批的建议，不直接改写 `world.macro_state.public_rumors`。

> `visible_to` 语义：字段省略（`null`）表示对全场参与者广播；显式 `[]` 表示“无人可见”，二者不可混同。角色自己的 `CHARACTER_TURN` 必须对本人可见。
>
> 隐藏机缘的名称 / 触发条件 / 奖励按“仅裁判可见”处理：角色 Prompt 的 System 与 `scene_intro` 都会拦截这些字符串。作者需要在场景设定中暗示机缘时，应使用可见的物象描述，而不是直接写出隐藏机缘名。

## 3. REST / SSE API 接口契约

| 方法 | 路径 | 功能说明 | 关键入参 / 出参 |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/world` | 获取全局世界、角色、场景与时间轴 | 出参：`{world, characters, scenes, timeline}`；使用一致性读快照 |
| `PATCH` | `/api/world` | 天道确认余波传闻 / 微调世界 | 入参：局部 `World` JSON；递归深合并；`macro_state.public_rumors` 为 `RumorItem[]`，Schema 校验 `id` / `content` 唯一且 `expires_day >= created_day`，并对 tone / time_desc / 传闻正文做写入时安检 |
| `PUT` | `/api/world` | **世界设定编辑器：整体覆写世界** | 入参：完整 `World` JSON；不深合并，字典/列表按提交内容整体替换；`public_rumors` 同样经过结构化校验与秘密安检（供前端世界设定弹窗使用） |
| `PATCH` | `/api/characters/{id}` | 天道手动微调角色 / 确认蜕变与破境 | 入参：局部字段 JSON（`inventory` / `immutable_core` / `evolving_profile` / `progression` / `cognitive_card` / `relationships` / `relationship_removals` / `private_memory` / `revealed_phrases` 等）；递归深合并；显式 `{}` 清空字典；`relationship_removals` 只删除指定关系 |
| `POST` | `/api/world/timeskip` | **宏观日常快进** | 入参：`{days: 30}`；出参：各角色日常简报、新时钟、推进后的 `scenes`（含 ACTIVE 场景倒计时）与 `timeline_entry`；推进到 `current_day > expires_day` 的公开传闻会被确定性清理并原子落盘 |
| `POST` | `/api/scenes` | **创建微观舞台/副本** | 入参：地点、参与者、初始冲突、可选副本规则、`hidden_truth`、`secret_keywords`、`local_state`、`ticking_clocks` 与隐藏机缘；副本至少 2 人；已有 ACTIVE 场景时返回 409；角色可见设置命中秘密时返回 422 |
| `POST` | `/api/scenes/{id}/next_turn` | **执行单轮推演（核心）** | 入参：`{forced_actor_id?: string}`；JSON 出参：`{event, scene, characters}`；`state_diff` 见 §4.4；SSE 事件见 §3.1 |
| `POST` | `/api/scenes/{id}/inject` | **天道降临干预** | 入参：`{event_text: string, visible_to?: string[], reveal_phrases?: string[]}`；写入客观事件；未声明的秘密返回 422 |
| `POST` | `/api/scenes/{id}/settle` | **喊卡软着陆结算** | 入参：`{trigger_evolution_ids?: string[]}`；出参：更新后的认知卡 + 战后余波单（`obsolete_rumor_ids` / `new_rumors` + 角色代价备注）+ 待审批的 `evolution_proposals` / `progression_proposals`；不直接改 `world` |
| `POST` | `/api/writer/render` | **离线成文** | 入参：`{scene_ids: string[], pov_char_id: string, word_count: int}`；`pov_char_id="omniscient"` 表示上帝视角；出参：`{chapter_id, title, markdown, path}` |

> `PATCH /api/characters/{id}` 若修改 `immutable_core`，属于天道手动编辑例外，服务层必须调用 `StateManager.save_character(..., allow_immutable_core_change=True)`；普通结算 / Agent 路径不得使用该参数，否则 StateManager 直接拒绝落盘。
>
> **写入时安检**：世界 / 场景 / 角色保存前会检查会进入角色上下文的字段（tone / time_desc / 公开传闻 / 场景可见设置 / 角色字段与 `inventory`），命中任一场景 hidden truth、secret_keywords、他人 `private_thought` 或未公开机缘名时返回 422，不再等到下一轮推演才失败。`PATCH/PUT /api/world` 的公开传闻与 `inject` 一致，会扫描全部场景的他人内心；允许通过公开传闻自然发布已公开的机缘名。

### 3.1 SSE 事件 data 结构

| event | data |
| :--- | :--- |
| `actor_picked` | `{scene_id, turn, actor_id, actor_name}` |
| `char_acted` | `{scene_id, turn, actor_id, actor_name, thought, action_intent, speech}` |
| `turn_done` | `{event, scene, characters}`；本轮状态 Diff 在 `event.state_diff` |
| `error` | `{message, error_type, status_code}`；详细异常只写服务端日志 |

> SSE 连接建立后无法再改 HTTP 状态码，因此业务错误统一以 `event="error"` 推送；普通 JSON 请求仍返回 404/409/422/502。

## 4. 核心模块实现规范

### 4.1 `ContextBuilder` 隔离装配实现
```python
def build_character_messages(
    world: World,
    char: Character,
    scene: Scene,
    known_names: dict[str, str] | None = None,
) -> list[dict]:
    # 1. System 层（静态内核 + 当前演化表层，高缓存命中）
    system_prompt = render_template(
        "character_system.j2",
        tone=world.meta.tone,
        core=char.immutable_core,
        profile=char.evolving_profile
    )
    
    # 2. 场景与历史记忆层（严禁传入 scene.hidden_truth /
    #    scene.hidden_opportunities / scene.secret_keywords）
    memory_block = "\n".join(char.private_memory[-15:])
    scene_intro = (
        f"当前地点：{scene.location}\n"
        f"初始局势：{scene.initial_conflict}\n"
        f"特殊规则：{scene.override_rules or '无'}"
    )
    
    # 3. 过滤本场景事件流（物理级信息隔离）
    filtered_history = []
    for ev in scene.events:
        # None = 全场广播；[] = 无人可见；子集 = 显式可见名单
        if ev.visible_to is not None and char.id not in ev.visible_to:
            continue
        if ev.type == "DIVINE_INJECT":
            filtered_history.append(f"【突发事件】{ev.referee_result}")
        elif ev.actor_id == char.id:
            filtered_history.append(f"【你的内心】{ev.private_thought}\n【你的言行】{ev.speech}（{ev.referee_result}）")
        else:
            # 彻底剔除他人的 private_thought
            filtered_history.append(f"【{ev.actor_name}】{ev.speech}（{ev.referee_result}）")
            
    # 4. 动态认知层（置底）：认知卡、状态与随身物品都会逐轮变化
    dynamic_tail = render_template(
        "character_tail.j2",
        cognitive=char.cognitive_card,
        rels=char.relationships,
        prog=char.progression,
        status=char.status,
        inventory=char.inventory,
        local_state_text=scene.local_state,
        ticking_clocks=scene.ticking_clocks,
        known_names=known_names or {}
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"过往记忆：\n{memory_block}\n\n{scene_intro}"},
        {"role": "user", "content": "本场已发生：\n" + "\n".join(filtered_history)},
        {"role": "user", "content": dynamic_tail}
    ]
```

> **Agent 过滤契约**：角色演戏 / 复盘 / 蜕变使用 `format_visible_history(character, scene)`（含自己的内心，不含他人内心）；物理裁判使用 `format_referee_history(scene)`（裁判全知，含所有客观事件，绝不含任何 `private_thought`）；自动选角使用 `format_pick_history(scene)`（只含对全场广播的客观事件）。`pick_actor.j2` 只接收 `PickActorParticipant(id, name)` 最小投影，禁止传入完整角色档案。
>
> **缓存分层**：`scene_intro` 只放低频场景设定；`inventory`、`local_state`、`ticking_clocks` 等会被裁判逐轮改写的状态放在置底动态 User 消息，避免破坏前缀缓存。

### 4.2 `SettleService.settle_scene()` 软着陆与蜕变逻辑
```python
async def settle_scene(scene_id: str, trigger_evolution_ids: list[str] = []):
    scene = state_manager.load_scene(scene_id)
    world = state_manager.load_world()
    
    # 1. 并发执行所有在场角色的常规消化复盘（FAST_MODEL）
    reflect_tasks = [run_reflection(char_id, scene) for char_id in scene.participants]
    reflect_results = await asyncio.gather(*reflect_tasks)
    
    # 2. 落盘常规更新（记忆、认知、目标、关系），不动 evolving_profile
    evolution_proposals = {}
    for char_id, res in zip(scene.participants, reflect_results):
        char = state_manager.load_character(char_id)
        char.private_memory.append(res.memory_summary)
        char.cognitive_card = res.updated_cognitive_card
        char.relationships = res.updated_relationships
        state_manager.save_character(char)
        
        # 3. 检查是否触发质变蜕变（手动指定 或 本场解锁了硬瓶颈）
        if char_id in trigger_evolution_ids or res.bottleneck_unlocked:
            # 调用 STRONG_MODEL 生成蜕变建议单，等待前端用户审批
            evolution_proposals[char_id] = await run_evolution_proposal(char, scene)

    progression_proposals = build_progression_proposals(
        scene.participants, reflect_results
    )

    # 4. 卸载副本规则、标记场景结束、生成战后余波单
    #    注意：破境只生成 progression_proposals，不直接改 progression；
    #    余波单同时给出 obsolete_rumor_ids 与 new_rumors(ttl_days)；
    #    不直接写 world，由作者在前端确认后 PATCH /api/world。
    scene.status = "SETTLED"
    state_manager.save_scene(scene)
    aftermath = await generate_aftermath(world, scene)
    return {
        "aftermath": aftermath,
        "evolution_proposals": evolution_proposals,
        "progression_proposals": progression_proposals,
    }
```

### 4.3 `StateManager` 原子落盘与多文件事务

单文件写入仍是 `.tmp` + `os.fsync` + `os.replace`。一次业务操作涉及多个文件时，使用
`StateWrites` 事务：

```python
state.commit(
    StateWrites(
        world=updated_world,
        characters=list(updated_characters.values()),
        scene=scene,
    )
)
```

`commit()` 的落盘顺序：

1. 在 `data/.transactions/<txid>/backup/` 备份所有目标文件（不存在的目标记录为 `existed=false`）；
2. 原子写入 `manifest.json`（`state=PENDING`）；
3. 逐文件 `.tmp` + `os.replace`；
4. 原子写入 `manifest.json`（`state=COMMITTED`），然后删除事务目录。

进程若在第 2~4 步之间崩溃，下次 `StateManager` 初始化时发现 `PENDING` journal，会把
目标文件恢复为备份内容并删除本事务新建的文件；`COMMITTED` journal 则直接清理。这样
`next_turn / settle / timeskip / inject` 不会留下“角色已更新、场景未更新”的半提交。

读侧使用同一把短锁：`GET /api/world` 调用 `read_overview()`，作家室调用
`consistent_read()`，保证多文件读取看到的是同一个提交点。短锁只在同步 I/O 阶段持有，
不跨越 LLM await。

### 4.4 输出侧隔离、余波确认与并发写锁（M2 实现）

1. **公开/裁判侧安检（`assert_text_safe`）**：裁判 `referee_result` 与 `state_diff` 的全部字符串（`hp` / `debuffs` / `inventory_add` / `inventory_remove` / `scene_local_state` key 与 value / `new_public_rumors`）、天道 `inject`、场景可见设置、余波公开传闻，必须经过 hard secret 检查。命中当前场景 `hidden_truth`、`secret_keywords`、未公开机缘的名称/触发条件/奖励、他人 `private_thought`，或复述私密事件正文时，本轮失败且不落盘。`inject` 会扫描**所有场景**的 `private_thought`，防止把角色内心复制成天道事件。
2. **角色侧安检（`assert_agent_output_safe`）**：角色 `thought / action_intent / speech`、复盘/蜕变/日常/作家角色 POV 的输入与输出使用更宽松的词表——只把 `hidden_truth + secret_keywords + 机缘名称` 作为禁词，不把 `trigger_condition/reward` 当作角色可能“说漏嘴”的内容，避免短规则误伤自然动作；角色自身**声明字段**（不含 `private_memory`）加入 `known_phrases` 放行。记忆中的秘密必须通过 `Character.revealed_phrases`、本场揭示或公开机缘名授权，不能把私有记忆当成万能 allowlist。
3. **全局公开 allowlist**：`public_revealed_phrases` 只放行已出现在 `world.macro_state.public_rumors` 中的**机缘名**，解决跨场景复用同一机缘时“已公开线索再次被当秘密”的问题；hidden truth / secret keywords 不会被公开传闻隐式放行。
4. **天道揭示**：`inject` 新增 `reveal_phrases`；未声明的秘密或他人内心返回 422，显式声明的短语写入 `SceneEvent.revealed_phrases`，并持久化到可见角色的 `Character.revealed_phrases`（跨场景保留），只对该角色放行。建议声明最小必要短语（关键词或短句）；若声明长句，其中的子串只有在长句完整出现时才放行。
5. **公开传闻生命周期**：`settle` 使用 `format_public_history`（仅全场广播的客观事件）生成传闻生命周期建议，并把当前活跃传闻的 `id + content` 传入 Prompt。余波单返回 `obsolete_rumor_ids`（建议下架的旧传闻）与 `new_rumors`（正文 + 建议 `ttl_days`，默认 14 天）；服务层会丢弃模型编造的旧 ID 与和现存传闻重复的新正文。`settle` 不直接写 `world`；作者在前端默认勾选下架项、增删新传闻后，通过 `PATCH /api/world` 一次性写入带 `id` / `created_day` / `expires_day` 的 `RumorItem[]`。裁判单轮 `state_diff.new_public_rumors` 仍由服务层自动补 ID 与 14 天保质期。PATCH 会拒绝包含任一场景 hidden truth / secret keywords 的传闻，并扫描全部场景的他人 `private_thought`，秘密关键词必须走 `inject.reveal_phrases`。
6. **破境**：`settle` 不直接修改 `progression`；只返回 `progression_proposals`（current / proposed / reason），由作者审批后 `PATCH /api/characters` 落盘。审批弹窗要求填写与当前不同的新境界名，避免“已破境但境界名未变”。
7. **并发写锁**：V1 使用一把全局异步写锁串行化 `next_turn / settle / timeskip / PATCH / 创建场景`，防止长 LLM 调用结束后的旧副本覆盖 X 光面板的即时修改。多文件落盘由 `StateManager.commit()` 事务保证；`GET /api/world` 与作家读取使用一致性读快照，不与写事务交错。
8. **副本倒计时**：`ticking_clocks` 属于 `Scene`，只在当前场景/副本生效；宏观快进时仅推进当前 `ACTIVE` 场景的倒计时，喊卡结算后随场景封存。倒计时归零不自动触发事件，属于 `docs/open_questions.md` 记录的开放问题。
9. **重复触发降级**：裁判 Prompt 会收到本场已触发的机缘 ID；若模型仍重复返回同一 ID，服务层记 warning 并把本轮的 `triggered_opportunity_id` 降级为 `null`，叙事照常落盘但不重复记录机缘；不属于本场的未知 ID 仍返回 422。后续叙事白名单会放行已触发机缘的名称、触发条件与奖励，以保证叙事连续；这是兼容真实模型复述规则文案的权衡。
10. **写入时预检**：世界 PATCH/PUT、建场、角色 PATCH 在落盘前调用 `ContextBuilder` 的同一套安检，检查 tone / time_desc / 公开传闻 / 场景可见设置（含 `local_state` 与倒计时名称）/ 角色可见字段（含 `inventory`），命中秘密或他人内心时返回 422 且不写入。
11. **单舞台**：V1 同一时间只允许一个 `ACTIVE` 场景；`create_scene` 发现已有 ACTIVE 场景时返回 409。副本模式至少 2 人，普通场景/余韵小剧场允许 1 人。
12. **传闻生命周期**：公开传闻带 `created_day` / `expires_day`。`timeskip` 在推进时钟后用确定性代码移除 `current_day > expires_day` 的条目；`settle` 只提出下架/新增建议，不直接写 `world`。左侧世界面板可逐条查看剩余天数、删除或手动投放传闻，所有写入仍走同一套秘密安检。

## 5. 核心 Jinja2 Prompt 模板

### 5.1 角色演戏 (`character_system.j2`)
> 你正在扮演角色【{{ core.name }}】。
> - 出身背景：{{ core.origin }}
> - 底层执念：{{ core.core_obsession }}
> - 当前身份与气场：{{ profile.identity }} | {{ profile.temperament }}
> - 掌握能力：{{ profile.abilities | join('、') }}
> - 身上特质/伤疤：{{ profile.traits | join('、') or '无' }}
> - 故事基调：{{ tone }}
>
> **铁律**：
> 1. 严格基于你的【当前身份气场】、【主观世界观】与【过往记忆】行事，绝不知道未曾亲眼见过的事情。
> 2. 拒绝无意义的礼貌客套，一切言行服务于你的执念与当前目标。
> 3. `action_intent` 只能表达“试图做什么”，严禁自行宣布攻击命中或成功，成败由裁判决定。
> 4. 必须严格输出合法 JSON：`{"thought": "内心真实算计", "action_intent": "动作意图", "speech": "说出口的话"}`。

### 5.2 物理裁判 (`referee_resolve.j2`)
> 你是绝对中立的物理与规则裁判。
> 世界客观法则：{{ world_rules }}；本场隐藏真相：{{ hidden_truth }}。
> 本场局部环境/物件：{{ local_state }}；倒计时：{{ ticking_clocks }}；隐藏机缘：{{ hidden_opportunities }}。
> 在场角色状态与随身物品：{{ character_states }}。
> 角色【{{ actor_name }}】试图执行：`{{ action_intent }}`。
> **裁决原则**：
> 1. 校验物理与战力合理性，严禁角色嘴炮开挂；角色只能动用 `inventory` 中列出的物品，无主物件只能来自 `local_state`。
> 2. 遵循“是的，但是……”或“不，而且……”原则，让结果自带代价或新悬念。
> 3. 若行动满足某条隐藏机缘的 `trigger_condition`，在结果中自然引出线索。
> 4. `state_diff` 可更新 `scene_local_state` / `ticking_clocks` / `character_updates`（含 `inventory_add` / `inventory_remove`）；只有发生轰动外界的大事才写 `new_public_rumors`。
> 5. 输出 JSON：`{"referee_result": "第三人称客观描述", "state_diff": {"scene_local_state": {}, "ticking_clocks": {}, "character_updates": {}, "new_public_rumors": []}, "triggered_opportunity_id": null}`。

### 5.3 常规消化复盘 (`reflection.j2`)
> 本场戏已结束。以下是你（{{ core.name }}）亲身经历的事件：{{ visible_log }}。
> 请基于你的底层执念，完成复盘并输出 JSON：
> 1. `memory_summary`：将本场经历压缩为 2 句话（带主观偏见）。
> 2. `updated_worldview`：本场经历是否打破了你原来的认知？更新主观世界观。
> 3. `updated_goal`：基于新认知与修为瓶颈，更新下一步阶段目标。
> 4. `relationship_updates`：更新对在场他人的信任值增减与新印象。
> 5. `bottleneck_unlocked`：布尔值，本场是否满足了突破瓶颈的条件。

### 5.4 质变蜕变评估 (`evolution.j2`)
> 角色【{{ core.name }}】刚刚经历了重大转折（破境/背叛/剧变）。
> 原有表层人设：{{ profile }}；本场核心经历：{{ visible_log }}。
> 请评估该角色是否发生了不可逆的身份、气场或格局质变，输出建议更新后的 `evolving_profile` JSON（包含 `identity`、`temperament`、`abilities`、`traits` 及变更理由 `reason`），供作者审批。

## 6. MVP 研发排期（6 个工作日）
- **Day 1**：搭建 FastAPI 脚手架、完成 Pydantic Schema、`StateManager`（原子读写）与 `LLMGateway`（路由 + 重试）。
- **Day 2**：实现 `ContextBuilder` 隔离装配、`StageService`（单步推演 + 天道干预）及 CLI 联调脚本，跑通 1 个 3 人秘境 Demo。
- **Day 3**：实现 `SettleService`（并发复盘 + 蜕变建议单 + 余波单）、`DailyService`（宏观快进）与 `WriterService`（离线成文）。
- **Day 4~5**：搭建 TanStack Start + shadcn/ui 前端三栏控制台（上帝面板 + 实时演戏舞台 + 天道干预栏 + 蜕变审批弹窗），联调 SSE 实时流。
- **Day 6**：Prompt 精调（破除 AI 礼貌陷阱、校准裁判尺度）与边界异常兜底测试。
