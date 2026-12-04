# 天道沙盒（DaoSandbox）开发路线图（ROADMAP）

> **文档用途**：定义项目从 V1.0 MVP 到后续版本的演进路径、里程碑验收标准（DoD）以及**严格的范围边界**。  
> **给 AI Coding Agent 的指令**：当前唯一开发目标为 **V1.0**。严禁提前实现 V1.5 及以后版本的任何特性。每完成一个子任务，请更新对应复选框状态。

---

## V1.0：MVP — 核心“天道沙盒”闭环（当前焦点）

**核心目标**：跑通“宏观日常快进 ↔ 微观舞台演戏 → 软着陆结算与质变蜕变 → 离线成文”的完整单机游玩闭环，验证多 Agent 在严格信息隔离下的涌现乐趣。

### Milestone 1：后端核心骨架与信息隔离（Phase 1）
- [x] 初始化 FastAPI 工程、依赖配置与 `.env.example`（支持 OpenAI 兼容协议 + 强/快模型双路由）
- [x] 完成 `world`、`character`（含 `immutable_core` 与 `evolving_profile`）、`scene` 及 Agent I/O 的 Pydantic v2 Schema
- [x] 实现 `StateManager`（本地 JSON 原子落盘 `.tmp` + `os.replace`、场景前自动快照）
- [x] 实现 `ContextBuilder`（物理级信息隔离：严禁泄露 `hidden_truth` 与他人 `private_thought`；按 Prompt Caching 友好顺序拼装）
- [x] 实现 `LLMGateway`（Structured Outputs 校验 + 最多 2 次带报错重试）与全部 `.j2` Prompt 模板
- **验收标准（DoD）**：`pytest` 全部通过；初始 4 个示例 JSON 校验通过；隔离单元测试明确证明角色上下文中不含秘密与他人的内心戏。
- **完成记录（2026-12-02）**：`backend/.venv`（Python 3.13）下 `pytest -v` 共 54 项全部通过；`world.json` 与 3 个角色 JSON 均校验通过。
- **审计修复（2026-12-03）**：已修复 `docs/review-Milestone-1.md` 的 B-1、M-1 ~ M-3 及全部 Minor，并关闭 `docs/review-2-Milestone-1.md` 的 R-1 ~ R-3；`pytest -v` 89 项通过，`ruff check` 与 `mypy` 均无报错。

### Milestone 2：后端完整业务流（Phase 2）
- [x] 实现 `StageService`：单步推演 `next_turn`（SSE 流式推送 `actor_picked` / `char_acted` / `turn_done`）与天道干预 `inject`
- [x] 实现 `SettleService`：喊卡软着陆（卸载副本规则、并发调用快模型 `reflect`、破境/手动触发强模型生成 `evolution_proposals` 蜕变建议单、生成战后余波单）
- [x] 实现 `DailyService`：宏观日常快进 `timeskip`（并发生成简报、小升级经验累加与瓶颈锁定）
- [x] 实现 `WriterService`：离线成文（按指定 POV 将多场 JSON 日志渲染为 Markdown）
- [x] 实现服务层硬性校验：`state_diff` 只能改本场参与者且不得复活死者；`pick_actor` 只能选在场且存活角色；`relationship_updates` 不得包含自己/非在场角色；`triggered_opportunity_id` 必须属于本场隐藏机缘
- [x] 落实 ContextBuilder 上下文契约：角色演戏传入 `known_names`；裁判使用 `format_referee_history` 并传入本场参与者 `character_status`；选角使用 `format_pick_history`；复盘/蜕变复用 `format_visible_history`
- [x] 用 FastAPI lifespan 管理 `LLMGateway` 的 `AsyncOpenAI` 生命周期并在关闭时 `aclose()`（Review 2 R-4）
- [x] 挂载全部 REST / SSE 路由
- **验收标准（DoD）**：通过脚本或 `curl` 完整跑通“落日残碑”秘境 3 轮演戏 + 1 次天道注入 + 1 次喊卡结算 + 1 次 30 天快进，本地 JSON 状态变更准确无损坏。
- **完成记录（2026-12-03）**：`pytest -v` 共 **182 项全部通过**；`ruff check app tests scripts` 与 `mypy` 均无报错。新增 `backend/scripts/demo_flow.py`，使用确定性 Mock LLM 在临时目录完整跑通「3 轮演戏 + 1 次天道注入 + 1 次喊卡结算 + 1 次 30 天快进」，并校验 `world.json` / `timeline.json` / `characters/*.json` / `scenes/*.json` 全部可解析、无 `.tmp` 残留。真实模型入口已就绪（`cd backend && .venv/bin/python -m scripts.demo_flow --real`），因仓库当前未配置 `backend/.env`，尚未执行真实网络调用。
- **复核修复（2026-12-03）**：已修复 `docs/review-phase-2-turn-1.md` 的 **B-1、B-2** 及 **M-1 ~ M-7**、**m-1 ~ m-12**（m-11 在 `docs/03` / `docs/04` 明确 V1 复用 `world.clock.ticking_clocks`，不新增场景 countdown 字段）。关键变更：PATCH 递归深合并防字段丢失；`secret_keywords` + 输出侧安检拦截模型复述秘密；公开传闻改用 `format_public_history` 并延后到用户确认后 `PATCH /api/world`；破境改为 `progression_proposals` 审批制；全局异步写锁消除长 LLM 调用期间的丢失更新；复盘/日常/成文路径统一接入隔离安检。
- **二次复核修复（2026-12-03）**：已关闭 `docs/review-phase-2-turn-1-recheck.md` 的 **R-B1、R-B2** 与 **R-M1 ~ R-M4**、**R-m1 ~ R-m7**（详见 `docs/review-phase-2-turn-1-recheck-fix.md`）。关键变更：裁判 `state_diff` 全字段输出安检；跨场景公开传闻进入全局 allowlist；天道 `inject` 新增显式 `reveal_phrases` 并持久化到 `Character.revealed_phrases`；settle/daily/evolution/writer 的模型**输出**在落盘前统一安检；角色侧禁词不再误伤短 `trigger_condition/reward`；`_assert_no_leak` 升级为秘密短语 + 机缘名两层 allowlist；allowlist 子串放行改为“更长短语必须实际出现”。
- **追加复核修复（2026-12-04）**：`inject` 新增全场景 `private_thought` 校验（命中 422）；`public_revealed_phrases` 只放行机缘名，hidden truth / secret keywords 必须走 `inject.reveal_phrases`；`PATCH /api/world` 拒绝含世界真相/秘密关键词的公开传闻；明确 `private_memory` 不构成授权知识，只有 `Character.revealed_phrases` / 本场揭示 / 公开机缘名算授权。

### Milestone 3：前端三栏天道控制台（Phase 3）
- [x] 初始化 TanStack Start + React + TypeScript strict + Tailwind + Zustand 工程（UI 基于 shadcn/ui）
- [x] 实现顶部全局栏（时钟、倒计时、宏观/微观切换、作家室入口）
- [x] 实现左侧世界与角色池 + 右侧 X 光透视抽屉（支持实时偷看与即时编辑保存）
- [x] 实现中间双视图：宏观日常时间轴 & 微观实时舞台（区分内心独白折叠灰框、台词、裁判结果、金色天道横幅）
- [x] 实现底部天道操作台（单步、自动播放/安全暂停、指定发言人、天道事件注入（含 `reveal_phrases` 合法揭示与 422 提示）、喊卡）
- [x] 实现三大核心弹窗：创建场景/副本、软着陆结算与 `evolution_proposals` / `progression_proposals` Diff 审批、离线作家室
- [x] 实现世界设定编辑器（基调/主题/规则/隐藏真相/时钟/地点/物品/传闻，`PUT /api/world` 整体覆写）
- **M3 API 基线**：前端严格以 `docs/03_Detailed_Design.md` 的 REST/SSE 契约为准；`next_turn` 的 `turn_done.data` 为 `{event, scene, characters}`（Diff 在 `event.state_diff`）；`inject` 支持 `reveal_phrases`，未声明的秘密返回 422；结算审批需同时处理蜕变与破境建议单，余波传闻在用户确认后通过 `PATCH /api/world` 写入；世界设定编辑器使用 `PUT /api/world` 整体覆写。
- **验收标准（DoD）**：`npm run build` 零报错；无 TypeScript 类型警告。
- **完成记录（2026-12-04）**：新增 `frontend/`（TanStack Start 1.130 + React 19 + TypeScript strict + Tailwind 3.4 + Zustand 5 + shadcn/ui 风格组件）。`npm run build`（`vite build && tsc --noEmit`）退出码 0、无类型错误；后端 `pytest -v` 182 项通过。使用临时数据目录 + 本地 Mock OpenAI 服务跑通「建场 → 单步/自动播放与安全暂停 → 排队 inject → 喊卡结算 → 蜕变/破境 Diff 审批 → 7 天快进 → 作家室渲染」全链路，浏览器控制台无报错；X 光编辑经 `PATCH /api/characters/{id}` 落盘，422 揭示提示与 `reveal_phrases` 均验证通过。测试未污染 `backend/data/` 存档。
- **复核修复（2026-12-04）**：已修复 `docs/review-phase-3.md` 的 **R3-M1 ~ R3-M6** 与 **R3-m1、m2、m4 ~ m8**（m3 改为前端稳定的「进行中优先 / 日志数 / scene_id」排序）。关键变更：排队 inject 绑定提交场景并在切场景/推演失败时清理；喊卡确认前停表且生成中禁用确认；点名仅生效下一轮；结算审批弹窗禁止 Esc/遮罩误关并提供“放弃建议”二次确认；作家室仅列出已结算场景并按参与者过滤 POV；支持 `visible_to=[]` 的“无人可见”；审批 PATCH 改用 `allSettled` 汇总失败项；微观舞台补充副本倒计时；建场至少 2 人。`npm run build` 与 `pytest -v` 均通过。文档冲突项（PRD 与 docs/04 的 X 光可编辑字段、世界配置编辑入口、角色创建 API、可复现 E2E 脚本）保留待产品/M4 决策。
- **追加修复（2026-12-04）**：`discardQueuedInject` 增加 `sceneId` 校验，旧场景失败不会清掉新场景排队事件；`selectScene` 清理排队事件时给出 toast 提示，且重复点击当前场景不再清队列；`updateScene` 在 `ACTIVE → SETTLED` 时立即重排左侧舞台列表；`applyTurn` 仅在 `turn_done` 属于当前场景时才清除 `stageError`。浏览器验证：场景甲失败后场景乙的排队事件保留，切换场景后提示并清理；结算后舞台顺序无需刷新即归位。
- **二次复核修复（2026-12-04）**：关闭 `docs/review-phase-3-recheck.md` 的 R3-M7 ~ R3-M9 与 Minor。关键变更：X 光支持编辑 `immutable_core` / `private_memory`，保存改为字段级合并并在推演/结算/快进期间暂缓；底部操作台与 hook 增加统一 `busy` 守卫；新增世界设定编辑器与 `PUT /api/world`（整体覆写 + 传闻去重/秘密安检 + 测试）；余韵小剧场按 PRD 4.4 限制 1~2 人；新增 `backend/scripts/demo_http_flow.py` 可复现 HTTP/SSE E2E。验证：`npm run build` 通过；`pytest -q` **184 passed**；`ruff check app tests scripts` 与 `mypy` 通过；`python -m scripts.demo_http_flow` 全流程通过。角色新建按 V1 范围采用初始剧本角色，不提供创建 API（见 `docs/04`）。

### Milestone 4：端到端联调与首次试玩（Phase 4）
- [ ] 联调前后端 SSE 流式渲染与自动播放防并发锁（中途暂停/注入不破坏落盘状态）
- [ ] 编写根目录 `README.md`（环境配置与一键启动指南）
- [ ] 使用“落日残碑”初始剧本完成一次完整试玩，根据实际表现微调 Prompt（破除 AI 礼貌陷阱、校准裁判尺度）
- **验收标准（DoD）**：能在浏览器里流畅玩完“日常快进 → 秘境摊牌 → 破境蜕变 → 导出第一章小说”全流程。

### 🚫 V1.0 明确不做（Out of Scope）
- ❌ 任何数据库（SQLite / Postgres / Redis / Vector DB）
- ❌ 多房间/多地点并行推演与场外高精度模拟
- ❌ 硬核 RPG 数值战斗引擎与复杂背包系统
- ❌ 用户登录、多租户、云端部署
- ❌ 新建/删除角色 API 与角色阵容管理（V1 使用初始剧本角色，X 光仅编辑现有角色）

---

## V1.5：游玩体验与叙事质感打磨（MVP 跑通后）

**核心目标**：解决高频游玩时的顺手度、成本透明度和长程设定管理问题。

- [ ] **可视化时光机（Git Branching UI）**：将 `data/` 的 Git 提交封装成前端按钮，支持一键回滚到任意场景或开平行分支重演。
- [ ] **Token 与成本仪表盘**：实时统计单轮推演、单场戏的 Token 消耗、Prompt Caching 命中率与预估费用。
- [ ] **轻量级 Lorebook（关键词触发世界观）**：当设定词条增多时，按对话关键词按需注入背景设定，防止 System Prompt 膨胀。
- [ ] **剧本/世界观模板管理**：支持在前端新建、切换、导入/导出不同的世界存档（如一键切换修仙、密室悬疑、末日地堡）。
- [ ] **Prompt 热更新面板**：允许在前端直接微调裁判尺度、基调权重，无需重启后端。

---

## V2.0：长程记忆与多线大世界（突破短篇上限）

**核心目标**：当单个存档跑超过 30 个场景、角色超过 10 人时，按需引入进阶能力，支撑真正的中长篇推演。

- [ ] **长期记忆检索（RAG）**：当角色 `private_memory` 超过摘要窗口上限时，引入轻量本地向量检索（如 Chroma / SQLite-vec）按需召回早期伏笔。
- [ ] **动态关系网图谱**：在前端以力导向图可视化展示全员信任度、阵营与秘密同盟的演变。
- [ ] **多线并行与场外粗粒度结算**：支持同一时间点开启多个场景，镜头外角色按世界时钟自动结算粗粒度行动。
- [ ] **混合裁判（轻量代码规则层）**：为关键道具消耗、致命伤判定引入可选的确定性代码校验/掷骰机制，进一步杜绝吃设定。

---

## V3.0：生态与深度创作工作流（远期探索）

- [ ] **伏笔与线索追踪器（Foreshadowing Tracker）**：离线作家室自动扫描历史场景，提示“哪些未回收的伏笔适合在当前章节回收”。
- [ ] **多章节连贯成书**：支持按大纲/卷宗管理已渲染章节，保持跨章节的文风统一与节奏连贯。
- [ ] **本地模型深度适配**：针对 Ollama / vLLM 等本地部署模型优化并发与 JSON 约束，实现零 API 成本推演。
- [ ] **本地模型深度适配**：针对 Ollama / vLLM 等本地部署模型优化并发与 JSON 约束，实现零 API 成本推演。
