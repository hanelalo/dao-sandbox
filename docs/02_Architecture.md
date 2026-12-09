# 天道沙盒（DaoSandbox）V2.0 技术架构总览

> **文档定位**：本文档为 **V2.0（M1–M25 收口版）** 的现行架构总览。历史版本增量设计基线详见 `docs/05_V1.5_Design.md`、`docs/06_V1.6_Design.md` 与 `docs/07_Grand_World_Design.md`；V1.0 原始详细设计与交互细节见 `docs/03_Detailed_Design.md` 与 `docs/04_Frontend_and_Interaction_Design.md`。

## 1. 架构设计原则
1. **确定性代码管账本、规则与隔离，LLM 专注决策与表达**：事务落盘、内存索引、观察者信息隔离、规则硬校验、命运骰掷骰与冲突检测全部由确定性代码执行。
2. **无阻塞响应式驱动与多舞台并行**：后端不跑长循环或常驻后台世界循环；微观由前端按单步 / 定时轮询驱动（支持多舞台 Tab 并行），宏观只在作者触发快进时按预算推进。
3. **纯本地极简存储 + 内存多维索引**：坚持纯本地 JSON / Markdown 文件存储（不引入数据库、向量库或消息队列），以 `WorldRepository` 内存索引 + `.cache/` 派生缓存支撑 300+ 角色、1000+ 场景、20,000+ 事件的毫秒级热路径响应，并用 `backend/data/.git` 实现可视化时光机。

## 2. 技术选型
- **后端**：`Python 3.11+` + `FastAPI` + `Pydantic v2` + `Jinja2` + `openai`（`AsyncOpenAI`，支持 Structured Outputs / JSON Mode 与流式增量解析）。
- **前端**：`TanStack Start` + `React 19` + `TypeScript strict` + `shadcn/ui` + `Tailwind CSS` + `Zustand`（仅作为前端应用层，所有读写统一通过 FastAPI REST / SSE）。
- **存储层**：本地 JSON / Markdown 文件（`backend/data/`），通过 `.tmp` + `os.replace` 与 journal 事务日志实现原子多文件提交。

## 3. 系统分层架构

```text
+---------------------------------------------------------------------------------+
|        前端：天道控制台 (TanStack Start + shadcn/ui + Tailwind + Zustand)        |
|  [顶部: 时钟/叙事/大世界工作台/提案收件箱/作家室/手册/主题/系统菜单]                  |
|  [左: 世界与分级角色池(虚拟滚动)]  [中: 宏观时间轴 / 多舞台Tab]  [右: X光抽屉]      |
|  [下: 天道操作台(单步/自动播放/撤回重骰/改局/天道注入/喊卡)]                         |
+---------------------------------------+-----------------------------------------+
                                        | REST API / SSE 流式推送
                                        v
+---------------------------------------------------------------------------------+
|                     后端：响应式大世界沙盒引擎 (FastAPI)                          |
|  18 组 API 路由:                                                                 |
|  world | entities | characters | scenes | sim | facts | events | proposals |     |
|  narrative | workbench | writer | lore | prompts | templates | history |         |
|  usage | assist | tutorial                                                       |
+---------------------------------------+-----------------------------------------+
                                        |
        +-------------------------------+-------------------------------+
        v                               v                               v
+-----------------------+     +-----------------------+     +---------------------+
|      业务服务层        |     |   认知 / 记忆 / 规则   |     |     基础设施与工具   |
| - StageService(多舞台) |     | - KnowledgeService    |     | - PromptService     |
| - SettleService       |     |   (Fact/Persona/安检)  |     | - LoreService       |
| - WorldSimService(LOD)|     | - MemoryService       |     | - TemplateService   |
| - DailyService        |     |   (事件库/四路召回)    |     | - HistoryService    |
| - ProposalService     |     | - RulesService        |     |   (data/.git时光机) |
| - NarrativeService    |     |   (战力/硬校验/命运骰) |     | - AssistService     |
| - WriterService       |     | - ContextBuilder      |     | - ImportService     |
| - WorkbenchService    |     |   (隔离装配/缓存排序)  |     | - UsageTracker      |
+-----------+-----------+     +-----------+-----------+     +----------+----------+
            |                             |                            |
            +-----------------------------+----------------------------+
                                          |
                +-------------------------+-------------------------+
                v                                                   v
+---------------------------------------+       +---------------------------------+
|         数据与并发内核 (core)           |       |           LLMGateway            |
| - StateManager (唯一磁盘读写 + 事务)    |       | - 强/快模型分级路由              |
| - WorldRepository (内存索引 + .cache/) |       | - JSON Mode / 流式字段提取        |
| - SceneLocks (scene_lock -> world_lock)|       | - 带错自动重试 (最多 2 次)        |
| - Migration (1.x -> 2.0 无损迁移)      |       | - contextvars 分账至 UsageTracker |
+-------------------+-------------------+       +---------------------------------+
                    |
                    v
+---------------------------------------+
|  Local FileStore (backend/data/)      |
|  故事树 (入 data/.git) + 工具/缓存目录  |
+---------------------------------------+
```

## 4. 核心子系统职责

### 4.1 存储、索引与迁移（`core/`）
- **`StateManager`**：唯一有权读写 `backend/data/` 的模块。负责 Pydantic Schema 校验、单文件 `.tmp + os.replace` 原子写、多文件 `commit()` journal 事务提交（含实体引用完整性校验与启动崩溃自动回滚）以及 `replace_story_tree()` 整树原子切换。
- **`WorldRepository`**：启动时加载故事树到内存并构建多维索引（角色分级、实体关联、事件倒排索引、提案状态、未结算舞台参与者等），随事务增量刷新；派生缓存落盘于 `.cache/index.json`，损坏时静默重建。推演热路径零全量扫盘。
- **`LLMGateway` + `StreamingJsonFieldExtractor` + `UsageTracker`**：屏蔽厂商差异，支持强/快模型路由、结构化输出校验与最多 2 次带错重试、流式 JSON 增量推送（`stream_options` 400 自动降级），并通过 `contextvars` 准确归账 Token 与费用。

### 4.2 认知隔离、记忆与规则护栏（`core/` + `services/`）
- **`KnowledgeService` + `ContextBuilder`**：实现**观察者信息隔离**。基于事实账本（`Fact`: `secret → restricted → public`）、身份面具（`Persona` 与 `acquaintances`）、`hidden_presence` 与场景秘密，按观察者动态计算禁词，复杂度仅与本场相关实体成正比；覆盖角色上下文装配、API 写入与 LLM 输出落盘全链路安检。
- **`MemoryService`**：管理全局事件库（`events/chunk_NNNNNN.json`，每块 200 条原子覆盖）与分层摘要（`summaries/`），提供**四路记忆召回**（核心承诺/钉住 → 阶段/弧线/卷摘要 → 非自身实体触发 → 近期未覆盖）与上下文预算分配（`CHARACTER_CONTEXT_BUDGET`），未覆盖记忆超阈值自动压缩。
- **`RulesService`**：为裁判生成确定性战力参考（`power_brief`，绝不进角色上下文）；对 `state_diff` 执行硬校验（未持有物品、unique 唯一性、死者不可行动、单场境界变化上限、地点存在性）；提供确定性可复现命运骰。

### 4.3 推演、模拟、提案与叙事（`services/`）
- **`StageService` + `SceneLocks`**：支持多舞台并行（`ACTIVE / SUSPENDED / SETTLED`），单步推演 SSE 推送 `actor_picked → 流式增量 → char_acted → turn_done`，支持单轮撤回/重骰（`turn_snapshots`）、场内动态改局、倒计时逐轮扣减与归零危机钩子、422 候选秘密一键揭示。
- **`WorldSimService` + `DailyService`**：预算化 5 阶段快进流水线（确定性推进 → LOD 分级势力批量 → 角色批量 → 冲突钩子检测 → 观察者二次安检写回），按 `TIMESKIP_MAX_CALLS` 自动裁剪降级并冻结 `SUSPENDED` 场景。
- **`SettleService` + `ProposalService`**：喊卡后并发复盘写入主观记忆与关系，生成余波传闻与伏笔建议；所有高影响变更（破境、蜕变、死亡、物品易主、势力变动、事实公开化）统一进入 `proposals/` 队列，经人工单条或批量审批后单事务落盘。
- **`NarrativeService` + `WriterService`**：管理卷 / 弧线 / 世界级约定（到期预警与自动钩子）/ 伏笔；作家室提供持久化章节库 CRUD、按卷 › 弧线成书、限知 POV 流式渲染、跨章衔接与 Markdown 导出。
- **`WorkbenchService` + `ImportService` + `AssistService`**：支撑大世界工作台 6 类实体检索/双向引用/舆图/格局图/关系子图、AI 创世向导，以及长文本分块预算化设定导入（去重 → 引用解析 → 秘密转 `secret Fact` → 单事务落盘）。

## 5. 关键工程决策

### 5.1 多舞台并发与锁顺序（`SceneLocks`）
- 锁拆分为按场景粒度的 `scene_lock(scene_id)` 与全局 `world_lock()`。
- 推演与结算在 `scene_lock` 内并发调用 LLM（多个场景可同时推理互不阻塞），仅在落盘提交期短暂获取 `world_lock`，重读最新世界/角色状态并对 `raw_diff` 重校验跨场景冲突。
- 严格强制 **`scene_lock`（按 `scene_id` 升序）→ `world_lock`** 的持锁顺序（协程任务级持锁栈校验），杜绝死锁；同一角色同一时刻仅能存在于一个未结算舞台。

### 5.2 四路记忆与 Prompt Caching 友好排序
`ContextBuilder` 组装角色 Messages 严格遵循**“静态/低频在前，动态/高频在后”**，最大化命中前缀缓存：
1. `System`（极高命中）：全局基调 + 角色可知世界常识（`character_rules_summary`）+ `immutable_core` + `evolving_profile` + 强制 JSON 协议（仅在罕见质变蜕变或修改世界常识时刷新）。
2. `Scene Prefix User`（场内稳定缓存）：四路记忆召回结果（场内冻结前缀）+ 当前场景初始设定与副本规则。
3. `History`（逐轮递增）：过滤后的本场景可见对话与裁判结果（过长时由快模型折叠前情并通过观察者安检）。
4. `Last User`（每轮变化）：角色当前 `cognitive_card` + `relationships` + `progression` + `status` + `inventory` + `scene.local_state` + `scene.ticking_clocks` + 命中的 `public` Lorebook 词条 + 可选导演微调。

### 5.3 模型分级路由策略

| 调用场景 | 路由目标 | 原因 |
| :--- | :--- | :--- |
| 角色演戏 (`stage_service`) | `STRONG_MODEL` | 需要复杂算计、潜台词、化名伪装与严格人设 |
| 物理裁判 (`stage_service`) | `STRONG_MODEL` | 需要严密逻辑防嘴炮开挂、结合战力参考精准输出 Diff |
| 角色蜕变评估 / 战后余波 (`settle_service`) | `STRONG_MODEL` | 决定角色长期气质格局与战后余波质量 |
| 离线成文 (`writer_service`) | `STRONG_MODEL` | 决定小说文笔、限知 POV 与“Show, don't tell”质感 |
| AI 辅助创世向导 (`assist_service`) | `STRONG_MODEL` | 需要高创意质量生成世界、角色与副本草稿 |
| 自动选角 (`stage_service`) | `FAST_MODEL` | 简单路由判断，追求低延迟 |
| 普通复盘 (`settle_service`) & 日常简报 (`daily_service`) | `FAST_MODEL` | 高并发摘要与关系/认知更新，压低成本 |
| 分级世界模拟批量推演 (`world_sim_service`) | `FAST_MODEL` | 势力/角色批量推演，受 `TIMESKIP_MAX_CALLS` 预算约束 |
| 记忆分层摘要与前情折叠 (`memory_service`) | `FAST_MODEL` | 定期压缩旧记忆与过长场内历史 |
| 弧线自动摘要 (`narrative_service`) | `FAST_MODEL` | 结算后更新弧线阶段摘要 |
| AI 设定批量分块导入 (`import_service`) | `FAST_MODEL` | 长文本分块结构化抽取，受 `IMPORT_MAX_CALLS` 预算约束 |

### 5.4 数据存储布局（`backend/data/`）
- **故事状态（纳入 `backend/data/.git` 时光机）**：
  - 核心：`manifest.json`（`schema_version: 2.0.0`）、`world.json`、`timeline.json`、`lorebook.json`、`scene_presets.json`
  - 实体与认知：`power_system.json`、`characters/`、`locations/`、`factions/`、`items/`、`facts/`、`assets/avatars/`
  - 历史与推演：`scenes/`、`events/chunk_*.json`、`summaries/`、`proposals/`、`narrative/`、`chapters/`（含 `index.json`）
- **工具与派生目录（不纳入数据 Git，不被时光机回滚）**：
  - `.cache/`（派生内存索引缓存）、`prompts/`（覆盖层与历史）、`templates/`、`exports/`、`backups/`、`snapshots/`、`imports/`、`usage.json`、`.transactions/`

### 5.5 异常兜底与安全边界
- **JSON 解析失败**：`LLMGateway` 自动附带 Pydantic 报错信息触发最多 2 次自我修正重试；流式失败自动回退非流式；仍失败则向前端返回错误，保持状态机与存档零污染。
- **规则冲突拦截**：裁判输出非法 `state_diff` 时带错重试最多 2 次；耗尽则丢弃非法部分、保留合法叙事并标记 `rule_warnings`，绝不破坏引用完整性或复活死者。
- **信息隔离兜底**：任何写盘或角色可见输出若触发 `ContextIsolationError` / `SecretLeakError`，直接阻断落盘并返回明确错误或候选短语（严格排除他人 `private_thought`）。
