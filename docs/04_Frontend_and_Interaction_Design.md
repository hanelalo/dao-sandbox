# 天道沙盒（DaoSandbox）V1.0 前端页面规划与前后端交互设计

> **历史基线提示**：本文件为 V1.0 三栏工作台与交互设计基线。V1.5–V2.0 新增的多舞台 Tab、大世界工作台、提案收件箱、叙事管理、连载章节库、内置图文手册与护眼双主题详见 `docs/05_V1.5_Design.md`、`docs/06_V1.6_Design.md`、`docs/07_Grand_World_Design.md` 与 `docs/tutorial/`。

## 1. 整体布局与页面规划

V1 采用**单页应用（SPA）三栏工作台布局**，顶部为模式切换与全局时钟栏，无需复杂多级路由，确保用户（天道）在“看戏、偷看心理、随时干预”之间零跳转。

> V1 使用 `backend/data/characters/` 的初始剧本角色，暂不提供“新建角色”后端 API；
> 左侧 `⚙` 打开世界设定弹窗，X 光面板支持天道特权编辑 `immutable_core` / `private_memory`。

```text
+---------------------------------------------------------------------------------+
| [顶部全局栏] 项目名 | 当前时间: 第12天 戌时 | 倒计时: 秘境崩塌(68h) | [模式切换] [作家室] |
+----------------------+-----------------------------------+----------------------+
|                      |                                   |                      |
|   左侧：世界与角色池   |      中间：主舞台 / 宏观时间轴      |   右侧：X光透视抽屉   |
|     (固定 260px)     |           (自适应主区域)           |     (固定 340px)     |
|                      |                                   |                      |
|  - 世界状态/传闻池 ⚙  |  [宏观模式]: 时间轴日常简报流       |  点击左侧任意角色展开 |
|  - 活跃角色列表       |  [微观模式]: 实时演戏气泡流         |  - 不可变内核(天道特权编辑) |
|    (带境界/状态角标)  |    · 灰字折叠: 内心独白(thought)   |  - 可演化表层(可编辑) |
|  - [+ 开启新场景]    |    · 主气泡: 公开台词(speech)      |  - 修为与瓶颈进度条   |
|                      |    · 系统条: 裁判结果/天道事件      |  - 认知卡 & 关系网    |
|                      |                                   |  - 私有记忆(可编辑)   |
|                      +-----------------------------------+                      |
|                      |   底部：天道操作台 (固定 120px)     |                      |
|                      |  [宏观]: [推进7天] [推进30天]       |                      |
|                      |  [微观]: [下一轮] [自动播放/暂停]   |                      |
|                      |          [投放天道事件输入框] [喊卡] |                      |
+----------------------+-----------------------------------+----------------------+
```

### 1.1 核心视图与弹窗清单

| 视图 / 弹窗 | 触发方式 | 核心功能与 UI 要素 |
| :--- | :--- | :--- |
| **1. 宏观日常时间轴（主视图 A）** | 默认进入 / 场景结算后切回 | 按时间倒序展示每次 `Time Skip` 产生的全员日常简报卡片；每条卡片带**“拉入舞台”**快捷勾选按钮；底部操作台提供 `推进 7 天`、`推进 30 天`、`自定义天数` 按钮。 |
| **2. 微观实时舞台（主视图 B）** | 创建场景后自动进入 | 顶部显示当前地点、副本覆写规则与副本倒计时；中间为聊天室式演戏流（区分**内心独白灰框**、**动作意图**、**公开台词**、**裁判客观结果**、**金色天道事件条**）；底部为单步/自动播放、指定发言人下拉框、天道事件输入框、`喊卡结算` 按钮。 |
| **3. 创建场景/副本弹窗** | 点击左侧 `+ 开启新场景` | 表单包含：模式切换（普通场景 / 副本）、地点、勾选参与角色（副本至少 2 人、最多 5 人；普通场景/余韵小剧场允许 1~5 人）、初始冲突描述；副本模式额外展开：临时规则覆写、**本场隐藏真相 + 秘密关键词**、**局部环境与场上无主物件（local_state）**、**本场倒计时（ticking_clocks）**、隐藏机缘列表（名称 + 触发条件 + 奖励），并提供「填入落日残碑秘境」快捷配置。**V1 为单舞台**：已有 ACTIVE 场景时入口禁用，必须先喊卡结算。 |
| **4. 软着陆结算与蜕变审批弹窗** | 点击舞台底部 `喊卡结算` | 分三个 Tab 展示结算结果：① **认知与关系变更摘要**（只读预览）；② **战后余波单**：上方列出 `obsolete_rumor_ids` 对应的旧传闻并默认勾选下架，下方展示可编辑/增删的 `new_rumors`（正文 + 有效天数），确认时一次性 `PATCH /api/world`；③ **质变蜕变审批**（左右 Diff 对比旧/新 `evolving_profile`，支持手动微调后点击 `批准生效`）。破境建议必须填写与当前不同的新境界名。底部提供 `直接回日常` 或 `开一场余韵小剧场`（1~2 人）两个按钮。 |
| **5. 离线作家室（独立抽屉/弹窗）** | 点击顶部 `[作家室]` | 左侧勾选已完成的 1~N 个场景；顶部选择 POV 叙事视角（角色限知 / 上帝视角；API 传 `pov_char_id="omniscient"`）与目标字数；点击 `开始渲染` 后调用 `POST /api/writer/render`，右侧展示返回的 Markdown 正文，支持一键复制与导出 `.md`。 |
| **6. 世界设定弹窗（天道面板）** | 点击左侧「山河概览」右侧 `⚙` | 只编辑贯穿全作的慢变量，分 Tab：① 标题/基调/主题/`world_rules` 世界常识；② 当前天数与时间描述；③ `macro_state.factions` 大势力格局；④ `macro_state.public_rumors` 全天下公开传闻。左侧「市井传闻」面板另提供逐条剩余天数标签、`×` 下架与快捷投放（内容 + 有效天数）；二者最终都写回结构化 `RumorItem[]`。本场隐藏真相、局部布景与倒计时属于场景，在开台弹窗中填写。保存调用 `PUT /api/world` **整体覆写**（非 PATCH 深合并），后端校验 id/content 唯一并对传闻做秘密安检。 |

---

## 2. 前端状态管理规划（Zustand）

保持极简，全局维护一个 Store（`useSandboxStore`），划分 4 个切片：
*   **`worldSlice`**：`worldConfig`、`characters[]`、`scenes[]`、`timeline[]`、`activeView ('MACRO' | 'MICRO')`。
*   **`stageSlice`**：`currentScene`、`isGenerating`（单轮锁，防重复点击）、`isAutoPlaying`（自动播放开关）、`forcedNextActorId`。
*   **`inspectorSlice`**：`selectedCharId`（右侧 X 光抽屉当前查看的角色）。
*   **`modalSlice`**：`createSceneOpen`、`settleModalData`（存放结算返回的余波单、`evolution_proposals` 与 `progression_proposals`）、`writerModalOpen`、`worldConfigOpen`。

---

## 3. 核心前后端交互流程设计

### 流程一：微观舞台单步推演 & 自动播放（含 SSE 流式与暂停防冲突）

```text
前端 (TanStack Start)                       后端 (FastAPI)                          LLM 网关
   │                                              │                                    │
   │ 1. 点击[下一轮] (置 isGenerating=true)        │                                    │
   ├──── POST /api/scenes/{id}/next_turn ────────►│                                    │
   │     (Accept: text/event-stream)              │ 2. 选角 (若未指定 forced_actor_id)  │
   │◄─── SSE: event="actor_picked" {actor_id} ────┤─── FAST_MODEL ────────────────────►│
   │ (UI 显示: "林渊正在思考...")                  │                                    │
   │                                              │ 3. ContextBuilder 组装隔离上下文     │
   │                                              │ 4. 调用角色演戏 (STRONG_MODEL) ─────►│
   │◄─── SSE: event="char_acted" {thought,speech} ┤                                    │
   │ (UI 立刻渲染角色气泡，显示"裁判结算中...")     │ 5. 调用物理裁判 (STRONG_MODEL) ─────►│
   │                                              │ 6. StateManager 校验 Diff 并原子落盘 │
   │◄─── SSE: event="turn_done"                    │                                    │
   │        data={event, scene, characters} ────────┤                                    │
   │ 7. 更新本地 world/scene 状态                  │                                    │
   │    置 isGenerating=false                      │                                    │
   │ 8. 若 isAutoPlaying==true 且未点暂停：        │                                    │
   │    延迟 1.5s 后自动触发下一次 next_turn       │                                    │
```

*   **SSE data 结构**：`actor_picked = {scene_id, turn, actor_id, actor_name}`；`char_acted = {scene_id, turn, actor_id, actor_name, thought, action_intent, speech}`；`turn_done = {event, scene, characters}`（本轮状态 Diff 在 `event.state_diff`：`scene_local_state` / `ticking_clocks` / `character_updates` / `new_public_rumors`）；`error = {message, error_type, status_code}`。
*   **防冲突关键设计**：
    *   **中途点暂停**：前端立刻将 `isAutoPlaying = false`，但**不中断**当前正在进行的这一轮 SSE，等本轮 `turn_done` 完整落盘后自然停下，保证数据绝对一致。
    *   **中途投放天道事件**：若用户正在看自动播放并输入了天道事件，点击发送时前端先自动暂停播放；若此时 `isGenerating == true`，按钮显示“等待本轮结束发送”，待 `turn_done` 后立刻发出 `POST /inject`，避免并发写冲突。

### 流程二：天道干预（Inject）
1. 用户在底部输入框输入：“*石室顶部突然掉落一块巨石，砸断了通往出口的石桥*”，点击 `[降下天道]`。
   - 若这次注入是**合法揭示**（例如让角色得知“养蛊场”或某个机缘名），用户需在高级选项中选择/填写 `reveal_phrases`；否则后端会按秘密拦截。
2. 前端调用 `POST /api/scenes/{id}/inject`，请求体为 `{event_text, visible_to?, reveal_phrases?}`。
3. 后端先做输出侧安检：命中未声明的秘密或任意场景中已有的角色内心，返回 **422 且不写事件**；通过后构造 `type: "DIVINE_INJECT"` 的 Event 写入 `scene_{id}.json`（不经过 LLM 裁判，天道即最高客观事实），返回该 Event 对象。
4. 前端立刻在舞台中央渲染一条**金色高亮系统横幅**。下一轮推演时，所有在场角色的 `ContextBuilder` 都会立刻看到这条突发事件；`reveal_phrases` 会持久化到可见角色的 `revealed_phrases`，供后续场景放行。
5. 若收到 422，前端提示“事件包含未声明的秘密或他人内心；如为合法揭示，请填写揭示短语（内心请改写为公开表述）”，不得在本地插入该事件。
6. 结算确认余波传闻时，`PATCH /api/world` 同样会拒绝包含 hidden truth / secret keywords 的传闻；公开传闻只能自然包含已公开的机缘名，秘密关键词必须走 `inject.reveal_phrases`。

### 流程三：喊卡软着陆与质变蜕变审批
1. 用户点击 `[喊卡结算]`，前端弹出轻量确认框，允许用户手动勾选本场需要触发“质变蜕变”的角色（默认不勾选，破境角色由后端自动检测）。
2. 前端调用 `POST /api/scenes/{id}/settle`（带 `trigger_evolution_ids`），按钮进入 Loading 状态（后端并发跑 `reflect`，约 3~5 秒）。
3. 后端返回 `{ updated_characters, aftermath, evolution_proposals, progression_proposals }`。
4. 前端弹出**结算与蜕变审批弹窗**：
   *   用户审阅 `aftermath`：默认勾选 `obsolete_rumor_ids` 对应的旧传闻（取消勾选即保留），并编辑/增删 `new_rumors` 的正文与 `ttl_days`；同时可微调 `evolution_proposals`（新性格/新身份）和 `progression_proposals`（破境建议：解锁瓶颈、重置经验，境界名与下一瓶颈由作者确认）。
   *   点击 `[确认生效并回到日常]`：前端并发调用 `PATCH /api/characters/{id}`（写入批准后的 `evolving_profile` / `progression`）和 `PATCH /api/world`（提交合并后的 `RumorItem[]`：保留未下架旧传闻 + 以当前天数为 `created_day` 的新传闻），随后关闭弹窗，将 `activeView` 切回 `MACRO`（宏观时间轴）。
   *   若点击 `[开一场余韵小剧场]`：先完成上述状态保存，再自动打开 `创建场景弹窗` 并预填当前核心角色与“余韵复盘”模板。

### 流程四：宏观日常快进（Time Skip）
1. 用户在宏观时间轴底部点击 `[推进 30 天]`。
2. 前端调用 `POST /api/world/timeskip` `{ "days": 30 }`。
3. 后端推进宏观天数时钟，并推进当前 `ACTIVE` 场景内的 `ticking_clocks`；并发调用 `FAST_MODEL` 生成各角色日常简报与小升级经验（遇到瓶颈自动锁在 100%），原子落盘 `world.json`、`scenes/*.json`、`timeline.json` 与各 `char_{id}.json`。
4. 前端收到返回后，在时间轴顶部插入一条新的时间节点卡片，并高亮提示“**林渊已达到炼气后期瓶颈（100%），急需机缘突破**”，引导用户拉起下一场副本大戏。

---

## 4. 关键 UX 细节与异常交互
*   **内心独白开关**：舞台顶部提供一个全局开关 `[显示/隐藏角色内心戏]`。开启时你能享受上帝视角偷窥算计；关闭时可以体验“盲看推理”的悬疑感。
*   **LLM 报错原地重试**：若某一轮 `next_turn` 因网络或 JSON 校验失败（SSE 返回 `event="error"`），前端在舞台底部渲染一个红色提示条 + `[重试本轮]` 按钮，点击直接重发请求，不丢失任何已演完的记录。
*   **X 光面板即时微调**：右侧抽屉中任何字段（含 `immutable_core`、`evolving_profile`、`progression`、`cognitive_card`、关系网、`private_memory`、`revealed_phrases`）修改后，点击 `[保存]` 触发 `PATCH /api/characters/{id}`，下一轮推演立即生效。推演/结算进行中保存会被暂缓；期间未被用户编辑的字段会自动吸收最新状态，避免旧快照覆盖新结果。关系网中「信任归零且印象留空」会在保存时删除该条关系（`relationship_removals`），不会误删其他关系。
*   **busy 守卫**：推演 / 结算 / 注入 / 快进期间，顶部刷新、作家室入口、世界编辑器与新建场景入口均不可用；长请求结束后恢复，避免读到半提交状态或并发长请求。
*   **写入时安检提示**：世界设定、角色 X 光与建场保存时若命中隐藏真相、秘密关键词、他人内心或未公开机缘名，后端返回 422 并指出字段；合法揭示必须先通过 `inject.reveal_phrases` 或角色的 `revealed_phrases` 授权。
