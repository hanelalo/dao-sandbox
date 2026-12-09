# 天道沙盒（DaoSandbox）开发路线图（ROADMAP）

> **文档用途**：定义项目从 V1.0 MVP 到后续版本的演进路径、里程碑验收标准（DoD）以及**严格的范围边界**。  
> **给 AI Coding Agent 的指令**：V1.0（M1–M5）、V1.5（M6–M11）、V1.6（M12–M14、M16；M15 已取消）、V1.7（M17–M20「大世界底座」）与 **V2.0（M21–M25「活世界」）均已正式收口**（设计基线见 `docs/07_Grand_World_Design.md`）。当前处于 V2.0 稳定维护与体验打磨期；未经用户明确确认前，严禁提前实现 V3.0 特性；数据库、向量检索、登录系统在当前规划中均不做。每完成一个子任务，请更新对应复选框状态。
>
> **最终目标**：支撑《斗破苍穹》量级的长篇大世界推演（300+ 角色、50+ 地域、20+ 势力、有序境界体系、多卷多弧线、多线并行），详见 `docs/07_Grand_World_Design.md` §0。

---

## V1.0：MVP — 核心“天道沙盒”闭环（已完成）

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
- [x] 落实 ContextBuilder 上下文契约：角色演戏传入 `known_names`；裁判使用 `format_referee_history` 并传入本场参与者 `character_updates`（状态 + 随身物品）；选角使用 `format_pick_history`；复盘/蜕变复用 `format_visible_history`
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
- **完成记录（2026-12-04）**：新增 `frontend/`（TanStack Start 1.130 + React 19 + TypeScript strict + Tailwind 3.4 + Zustand 5 + shadcn/ui 风格组件）。`npm run build`（`vite build && tsc --noEmit`）退出码 0、无类型错误；后端 `pytest -v` 182 项通过（后续复核补充测试后，当前为 184 项）。使用临时数据目录 + 本地 Mock OpenAI 服务跑通「建场 → 单步/自动播放与安全暂停 → 排队 inject → 喊卡结算 → 蜕变/破境 Diff 审批 → 7 天快进 → 作家室渲染」全链路，浏览器控制台无报错；X 光编辑经 `PATCH /api/characters/{id}` 落盘，422 揭示提示与 `reveal_phrases` 均验证通过。测试未污染 `backend/data/` 存档。
- **复核修复（2026-12-04）**：已修复 `docs/review-phase-3.md` 的 **R3-M1 ~ R3-M6** 与 **R3-m1、m2、m4 ~ m8**（m3 改为前端稳定的「进行中优先 / 日志数 / scene_id」排序）。关键变更：排队 inject 绑定提交场景并在切场景/推演失败时清理；喊卡确认前停表且生成中禁用确认；点名仅生效下一轮；结算审批弹窗禁止 Esc/遮罩误关并提供“放弃建议”二次确认；作家室仅列出已结算场景并按参与者过滤 POV；支持 `visible_to=[]` 的“无人可见”；审批 PATCH 改用 `allSettled` 汇总失败项；微观舞台补充副本倒计时；建场至少 2 人。`npm run build` 与 `pytest -v` 均通过。文档冲突项（PRD 与 docs/04 的 X 光可编辑字段、世界配置编辑入口、角色创建 API、可复现 E2E 脚本）保留待产品/M4 决策。
- **追加修复（2026-12-04）**：`discardQueuedInject` 增加 `sceneId` 校验，旧场景失败不会清掉新场景排队事件；`selectScene` 清理排队事件时给出 toast 提示，且重复点击当前场景不再清队列；`updateScene` 在 `ACTIVE → SETTLED` 时立即重排左侧舞台列表；`applyTurn` 仅在 `turn_done` 属于当前场景时才清除 `stageError`。浏览器验证：场景甲失败后场景乙的排队事件保留，切换场景后提示并清理；结算后舞台顺序无需刷新即归位。
- **二次复核修复（2026-12-04）**：关闭 `docs/review-phase-3-recheck.md` 的 R3-M7 ~ R3-M9 与 Minor。关键变更：X 光支持编辑 `immutable_core` / `private_memory`，保存改为字段级合并并在推演/结算/快进期间暂缓；底部操作台与 hook 增加统一 `busy` 守卫；新增世界设定编辑器与 `PUT /api/world`（整体覆写 + 传闻去重/秘密安检 + 测试）；余韵小剧场按 PRD 4.4 限制 1~2 人；新增 `backend/scripts/demo_http_flow.py` 可复现 HTTP/SSE E2E。验证：`npm run build` 通过；`pytest -q` **184 passed**；`ruff check app tests scripts` 与 `mypy` 通过；`python -m scripts.demo_http_flow` 全流程通过。角色新建按 V1 范围采用初始剧本角色，不提供创建 API（见 `docs/04`）。

### Milestone 4：端到端联调与首次试玩（Phase 4）
- [x] 联调前后端 SSE 流式渲染与自动播放防并发锁（中途暂停/注入不破坏落盘状态）
- [x] 编写根目录 `README.md`（环境配置与一键启动指南）
- [x] 使用“落日残碑”初始剧本完成一次完整试玩，根据实际表现微调 Prompt（破除 AI 礼貌陷阱、校准裁判尺度）
- **验收标准（DoD）**：能在浏览器里流畅玩完“日常快进 → 秘境摊牌 → 破境蜕变 → 导出第一章小说”全流程。
- **完成记录（2026-12-04）**：
  - **后端验证**：`pytest -v` **190 passed**；`ruff check app tests scripts` 与 `mypy` 均无报错；`npm run build` 通过。
  - **浏览器联调**：以临时数据目录跑通「7 天快进 → 建副本 → 单轮 SSE 渲染 → 自动播放中途安全暂停 → 生成中排队 inject → 喊卡结算（1 份蜕变 + 1 份破境建议）→ 审批落盘 → 作家室成文」。暂停后当前轮完整落盘且不再自动开新轮；排队 inject 等到 `turn_done` 后才写入并自动停表；全程无 `.tmp` 残留。联调期间仅使用确定性离线桩（不随仓库交付）；应用运行时始终调用 `backend/.env` 配置的真实模型。
  - **真实模型试玩**：新增 `backend/scripts/playtest.py`，默认调用真实模型（`--offline` 可切换离线桩），跑通「1 天日常 → 6 轮秘境 → 中途天道注入 → 喊卡 → 蜕变建议审批 → 成文」。真实模型成功触发隐藏机缘、产出余波单与章节；本次三方僵持未满足林渊的“生死边缘剑意顿悟”，故未生成破境建议（规则正确），破境审批链路由浏览器闭环覆盖。
  - **端口约定**：后端 `9000`、前端 `9001`，可覆盖为 `9000~9002`；CORS 放行 `localhost` / `127.0.0.1` 的 `9000~9002`。
  - **Prompt 校准**：`character_system.j2` 新增“禁止主动让步/打圆场/无信息量客套、每轮必须改变局势”；`referee_resolve.j2` 新增无主角光环、伤势持续、空口说服无效、机缘名仅在触发后出现等尺度；`daily_brief.j2` 增加 1~2 句、80 字以内的软约束（模型可能略超，不做硬截断）。
  - **联调修复**：世界物品名 `残缺剑意石碑` 改为可见物象 `焦黑残碑`，避免与隐藏机缘名重名导致裁判“喊出”秘密；裁判重复触发已触发机缘时，服务层记 warning 并降级为普通叙事（不再整轮失败），未知机缘 ID 仍硬性拒绝；新增 `tests/test_phase4_integration.py` 覆盖 SSE 契约、全局写锁等待、失败不落盘、重复机缘降级与完整闭环。
  - **产物**：根目录 `README.md`、`start.sh` 一键 / 独立启停。
  - **存档基线**：联调期间曾有一次使用默认数据目录的真实快进写入 `backend/data/`（第 8 天、倒计时归零、角色经验与记忆变化）；验收前已恢复初始存档（第 1 天 / 72h），删除 `backend/data/timeline.json`，仅保留 `残缺剑意石碑 → 焦黑残碑` 的有意改名，并复跑 **190 passed**。
  - **复核补充（2026-12-05）**：README 修正脚本说明（`demo_http_flow` 始终使用离线桩，真实模型用 `demo_flow --real`）；新增「重复触发 + 裁判复述机缘名/条件/奖励」集成测试，覆盖降级轮白名单；`daily_brief.j2` 的 80 字限制明确为软约束。

### Milestone 5：V1.0 稳定性收口（Phase 5）
- [x] **测试与脚本基线解耦**：新增 `backend/fixtures/initial/` 固定初始剧本；`pytest`、`demo_flow`、`demo_http_flow`、`playtest` 均从该基线复制，不再读取运行时 `backend/data/`，正常游玩不会破坏测试结果
- [x] **多文件事务与读一致性**：`StateManager.commit()` 对 `next_turn / settle / timeskip / inject` 的角色、世界、场景、时间轴做事务提交；journal 先备份后写入，启动时自动回滚未完成事务；`GET /api/world` 与作家室使用一致性读快照
- [x] **写入时秘密安检**：世界 PATCH/PUT、建场与角色 PATCH 在落盘前检查会进入角色上下文的字段（tone / time_desc / 倒计时名 / 公开传闻 / 场景设置 / 角色字段），命中 hidden truth、secret_keywords、他人 private_thought 或未公开机缘名时返回 422
- [x] **单舞台 / 参与者互斥**：同一时间只允许一个 `ACTIVE` 场景；前端禁用新建入口并提示先喊卡；副本模式至少 2 名参与者（普通场景/余韵允许 1 名）
- [x] **公开传闻 private_thought 检查**：`PATCH/PUT /api/world` 与 `inject` 一致，扫描全部场景的他人内心，禁止把角色内心复制成公开传闻
- [x] **破境建议必须填写新境界**：结算审批弹窗要求批准破境时填写与当前不同的 `tier`，避免“已破境但境界名未变”
- [x] **单条关系删除**：`CharacterPatch.relationship_removals` + X 光保存，支持只删除指定关系而不清空整个关系网
- [x] **busy 时禁用刷新与作家室**：推演 / 结算 / 注入 / 快进期间禁止重新读取存档与打开作家室，避免读半提交状态或并发长请求
- [x] **文档一致性**：README 重置流程、测试基线、DUNGEON 人数、422/409 提示、目录结构与 `.gitignore` 同步更新
- [x] **副本倒计时语义**：已在 V1.6 Milestone 13 解决（支持 `hours_per_turn` 逐轮流逝与 `expiry_hook` 归零危机钩子，`docs/open_questions.md` #2 已关闭）
- [x] **快照保留策略**：V1.5 已移除 `create_scene` 自动快照，并保留最近 10 个 / 30 天手动快照（`docs/05` ADR-V15-07）。
- **验收标准（DoD）**：`pytest`、`ruff`、`mypy`、`npm run build` 全部通过；三个离线脚本（`demo_flow` / `demo_http_flow` / `playtest --offline`）以固定基线跑通；`backend/data/` 不被测试污染。
- **完成记录（2026-12-05）**：后端 `pytest` **202 passed**；`ruff check app tests scripts` 与 `mypy` 通过；`npm run build` 通过；`demo_flow`、`demo_http_flow`、`playtest --offline` 均以固定基线跑通。新增 `docs/open_questions.md` 记录倒计时语义、快照增长、断线幂等、世界编辑器 last-write-wins 等后续决策项。

### 领域模型职责重构（2026-12-05）
- [x] **慢 / 中 / 快变量分层**：`world.json` 只保留 `meta`、`world_rules`、宏观 `clock` 与 `macro_state`（势力格局 + 公开传闻）；角色新增 `inventory` 接管随身物品；`scene.json` 接管 `hidden_truth`、`secret_keywords`、`local_state` 与 `ticking_clocks`
- [x] **裁判 Diff 分域**：`state_diff` 改为 `scene_local_state` / `ticking_clocks` / `character_updates`（含 `inventory_add` / `inventory_remove`）/ `new_public_rumors`；物品只能从玩家真实持有中移除，倒计时只能调整本场已有 ID
- [x] **信息隔离**：角色上下文绝不注入 `scene.hidden_truth` / `hidden_opportunities` / `secret_keywords`；`inventory` 置于动态置底 User 层，避免破坏 Prompt Caching；新增 `pytest` 断言 `scene.hidden_truth` 不出现在渲染后的角色上下文
- [x] **前端适配**：开台弹窗补齐隐藏真相、秘密关键词、局部布景、本场倒计时与「落日残碑」快捷配置；X 光面板支持 `inventory` 增删改；世界面板改为规则 / 宏观时钟 / 势力 / 公开传闻；舞台顶部展示场景倒计时
- [x] **代码审查修复**：补齐 `CharacterPatch.inventory`（X 光保存不再 422）；inventory 改为换行分隔，避免物品名中的逗号被拆碎；公开传闻 allowlist 改用「旧传闻 + 已广播触发/揭示」，阻止未公开机缘名自我授权；广播 `referee_result` 增加私密事件正文检查；`local_state` / `ticking_clocks` 移入置底动态消息以保护前缀缓存；旧存档校验失败时给出重置提示
- [x] **公开传闻生命周期**：`public_rumors` 升级为 `RumorItem[]`（`id` / `content` / `created_day` / `expires_day`）；`timeskip` 确定性清理过期传闻；`settle` 余波单返回 `obsolete_rumor_ids` 与 `new_rumors(ttl_days)`；裁判单轮 `new_public_rumors` 自动补 ID 与 14 天保质期；`MacroState` 校验 id/content 唯一与到期日合法
- [x] **传闻前端管理**：左侧「市井传闻」展示剩余天数、`×` 下架与内容+天数快捷投放；软着陆弹窗默认勾选建议下架的旧传闻，并支持编辑新增传闻与有效天数；世界设定编辑器保留已有 ID/生命周期，新增行默认 14 天
- [x] **世界规则净化**：`world_rules` 移除特定秘境的通讯限制，统一为全书底层物理法则；“秘境内传音符彻底失效、灵力消耗加倍”归入开台弹窗的 `scene.override_rules`
- [x] **验收**：`pytest -v` **220 passed**；`ruff check app tests scripts`、`mypy` 零报错；`npm run build` 通过

### 🚫 V1.0 明确不做（Out of Scope）
- ❌ 任何数据库（SQLite / Postgres / Redis / Vector DB）
- ❌ 多房间/多地点并行推演与场外高精度模拟
- ❌ 硬核 RPG 数值战斗引擎与复杂背包系统
- ❌ 用户登录、多租户、云端部署
- ❌ 新建/删除角色 API 与角色阵容管理（V1 使用初始剧本角色，X 光仅编辑现有角色）

---

## V1.5：游玩体验与叙事质感打磨（已完成）

**核心目标**：解决高频游玩时的顺手度、成本透明度和长程设定管理问题。

- [x] **V1.5 详细设计基线**：`docs/05_V1.5_Design.md`（2026-12-05），含数据布局、API 契约、隔离规则、决策记录与长期维护手册；后续 V1.5 实现以该文档为准。
- [x] **M6 基础设施**：`manifest.json` 版本/迁移、`StateManager` 的 lorebook / usage / Prompt 覆盖 / 模板目录接口、`replace_story_tree` 事务写入口、数据 Git 仓库自检、移除 `create_scene` 自动快照、主仓库忽略 `backend/data/`、`config.py` 新目录与阈值。
- [x] **M7 Usage 仪表盘**：网关逐次捕获 `response.usage`（含校验重试）、`UsageTracker` + `PricingTable`、有界 `usage.json`、payload/SSE `usage`、`GET /api/usage` / `/recent` / `/pricing`、前端消耗弹窗与单轮/快进/成文展示。
- [x] **M8 Prompt 热更新**：10 个模板的 `prompts.json` 元数据、`ChoiceLoader` 覆盖层、语法/变量/禁变量/必需 Token/样张渲染校验、每模板 20 版历史、`ContextBuilder.reload_prompts()`、API 与前端编辑器。
- [x] **M9 Lorebook**：`LoreEntry` / `Lorebook` Schema、`data/lorebook.json`、确定性关键词匹配（优先级 / 8 条 / 2000 字）、public / referee_only 隔离、写入时复用公开传闻安检、动态尾部注入、API 与前端编辑器/命中测试。
- [x] **M10 模板管理**：保存当前为模板（`include_history`）、zip 导出/导入安全校验、内置 `initial` 只读、激活模板（拒绝 ACTIVE 场景、备份、Git 提交、`replace_story_tree`）、API 与前端模板弹窗。
- [x] **M11 时光机**：`<data_dir>/.git` 仓库、提交点与消息格式、提交/分支列表、`git show` + Schema 预校验 + `replace_story_tree` 恢复、分支创建/切换/删除、diff 摘要、API 与前端时光机弹窗。
- **验收记录（2026-12-05）**：
  - 后端 `pytest -v` **300 passed**；`ruff check app tests scripts` 与 `mypy app` 零报错；前端 `npm run build` 通过（`vite build && tsc --noEmit`）。
  - `demo_flow`、`demo_http_flow`、`playtest --offline` 均以固定基线跑通；测试始终使用 `tmp_path` / fixtures，不污染 `backend/data/`。
  - 信息隔离负向测试覆盖：Lorebook `referee_only` 不进入角色上下文、含秘密的 public 词条写入 422、Lorebook 只进入动态尾部而 System 消息不含词条。
  - 时光机恢复不使用 `git checkout` / `reset --hard` / `clean`；恢复前内存预校验，失败 422 且不写盘；Git 不可用时降级为 503 / 前端禁用。
  - 设计偏差记录于 `docs/05` 的 ADR-V15-10 ~ ADR-V15-19：非全量周期 usage 分组来自最近 200 条、Prompt 样张始终使用内置最小样本、主仓库 `git rm --cached` 迁移由用户手动执行、恢复总是追加提交、前端不新增 Radix 下拉/表格/确认框依赖。
- **独立复核修复（2026-12-05）**：
  - 关闭 B1（public 词条携带隐藏机缘 trigger/reward）、B2（模板覆盖失败删旧模板）、B3（referee_only title 泄露他人内心）、B4（含 `/` 分支无法切换/删除）。
  - 关闭 M1（导入/激活/恢复绕过词条安检）、M2（zip 炸弹后置检查）、M3（`imports/` 直写）、M4（提交元数据注入）、M5（无 Git 无法激活模板）、M6（`current` 模板 id 冲突）、M7（非法模板 ID / Git 非法分支名 500 与半写）、M8（回滚/激活后陈旧的 usage 显示、Prompt 恢复默认缺少 busy 守卫）。
  - 关闭 N1（`snapshot_max_age_days` 未使用、manifest `updated_at` 不推进）、N2（Token 未用千分位）、N3（新克隆无种子数据且前端不可达）。
  - 新增回归：Lorebook trigger/reward 负向与注入过滤、模板覆盖失败还原、zip 文件数/声明大小/压缩比/实际有界读取、斜杠分支 API、非法模板 ID 与 Git ref、提交元数据清洗、无 Git 激活、启动 lifespan、初始剧本自动引导；修正集成测试中同管理器自比的空洞断言。
  - 二次聚焦复审修复：F1（create_scene 用现有+新场景重校验 Lorebook，运行期过滤改用全场景 hard secrets）、F2（共享归一化匹配，覆盖拆分字段/空白/中英文标点/大小写）、F3（reflection/daily/aftermath rumors/writer 统一过滤）、F4（manifest 刷新 best-effort，恢复不误删预建分支）、F5（空数据目录 lifespan 播种测试）、F6（集成测试断言模板独有场景存在且旧场景消失）、F7（save_current 复用隔离安检；export_current 保持只读不阻断）。ADR-V15-15/16/19 已同步。
  - 最终独立复审收口：F1/F3–F7 确认关闭；F2 残留的 Unicode 格式字符绕过（U+200B 零宽空格、U+00AD 软连字符、U+FEFF BOM、U+2060 word joiner）已补齐——归一化额外移除 Unicode 控制/格式字符，并加入公开词条与 referee_only 内心的回归变体；`secret_text.py` 与 ADR-V15-15 同步说明“极短拉丁短语可能安全侧误伤”的边界。
  - 验证：`pytest -q` **300 passed**；`ruff check app tests scripts`、`mypy app`、`npm run build` 与三个离线脚本全部通过；真实 `backend/data/` 未被测试污染，未提交 Git。

---

## V1.6：产品化打磨与深度创作体验（已完成，M12–M14 + M16）

**核心目标**：在坚持“纯本地 JSON / Markdown 存储 + 严格信息隔离”的前提下，补齐从“工程引擎原型”到“可顺手长期游玩、可原创开书、可稳定出稿”的关键产品体验断层。

- [x] **V1.6 详细设计基线**：`docs/06_V1.6_Design.md`（2026-12-08），含 M12–M16 数据布局、事务扩展、API/SSE 契约、隔离边界、ADR 决策与测试验收矩阵；后续 V1.6 实现以该文档为准。
- **范围调整（2026-12-08，见 `docs/07_Grand_World_Design.md` §2 决策 D-1）**：为避免在长篇大世界改造中重复建设，**M15 整体取消**（分层记忆并入 M19，日常活力 / 冲突钩子 / 势力建议并入 M21）；**M16 的“动态人物关系图谱”移至 M24** 基于实体层重做，M16 其余两项照常交付。

### Milestone 12：自由创世与角色管理（打破 3 人剧本限制）
- [x] **角色全生命周期 API 与前端管理**：新增 `POST /api/characters`（新建角色，含 ID 生成、Schema 校验与秘密安检）与 `DELETE /api/characters/{id}`（物理删除非进行中场景的角色，单事务清理其他角色关系并提交时光机）；左侧角色池支持「新建角色」，X 光抽屉支持二次确认删除；新增 `POST /api/world/reset` 支持从零创立新世界（自动备份+Git 提交）。
- [x] **AI 辅助创世向导（世界 / 角色 / 副本企划）**：新增只读草稿接口 `POST /api/assist/world`、`POST /api/assist/character`、`POST /api/assist/scene` 及 3 个 `.j2` Prompt 模板（注册进 `prompts.json` 支持热更新与隔离安检），前端世界/角色/开台弹窗均支持一句话灵感起草并微调后再落盘。
- [x] **开台预设解耦与多题材内置剧本**：移除开台弹窗硬编码的「落日残碑」修仙预设，改为由故事树 `scene_presets.json` 承载（`GET/PUT /api/scenes/presets` 并随模板导出/导入/激活）；`TemplateService` 升级为多内置模板自动发现，在 `backend/fixtures/` 扩充《雪夜金殿》（古风权谋）与《雾港孤宅》（古典悬疑）两套开箱剧本并补齐 `initial/scene_presets.json`。
- **验收标准（DoD）**：无需手改任何 JSON 文件，在浏览器内即可从零新建世界、AI 辅助生成 3 名原创角色并开演一场原创副本；`pytest`、`ruff`、`mypy`、`npm run build` 全部通过。
- **完成记录（2026-12-08）**：`APP_VERSION` / `SCHEMA_VERSION` 升级至 `1.6.0`（无损兼容 V1.5 存档）；`StateManager.commit()` 扩展事务原子文件删除与崩溃回滚能力。验证：后端 `pytest -q` **308 passed**（含新增 `tests/test_v16_m12_genesis.py` 8 项，覆盖角色 CRUD/事务删回滚/重置世界/AI 创世隔离负向测试/从零创世端到端闭环/3 套内置模板巡检/Prompt 防泄密）；`ruff check app tests scripts`、`mypy app`（52 源文件）与前端 `npm run build`（`vite build && tsc --noEmit`）全部零报错；三个离线脚本（`demo_flow` / `demo_http_flow` / `playtest --offline`）均通过且未污染 `backend/data/`。

### Milestone 13：微观舞台导演手感升级（可逆、可改局、可流式）
- [x] **单轮撤回与重骰（Undo / Regenerate Turn）**：新增 `POST /api/scenes/{id}/undo_turn` 与 `POST /api/scenes/{id}/regenerate_turn`（基于事务与轮前状态还原角色状态、物品与场景局部状态），支持撤销最近一轮或重新生成本轮，并在前端单轮卡片提供快捷操作与叙事微调。
- [x] **场内动态改局（`PATCH /api/scenes/{id}`）**：支持在 `ACTIVE` 场景进行中动态拉入新角色进场、让角色中途退场，以及随时调整局部布景 `local_state`、倒计时与隐藏机缘（保持写入时秘密安检）。
- [x] **副本倒计时真实流逝与到期触发**：补齐 `docs/open_questions.md` 中的倒计时语义——支持按轮次推进或裁判显式扣减 `remaining_hours`，倒计时归零时自动生成高优先级危机提示 / 天道事件钩子，不再只是静态展示。
- [x] **422 秘密安检交互平滑化**：天道 `inject` 命中秘密短语时，后端在 422 响应中返回命中的候选秘密短语列表（不泄露他人内心原文），前端提供“一键勾选加入 `reveal_phrases` 并重发”的快捷确认。
- [x] **流式演出反馈体验**：`LLMGateway` 与 `next_turn` SSE 升级实时输出/阶段增量推送体验，减少每轮 5~15 秒空白等待感。
- **验收标准（DoD）**：演戏中途可随时撤回/重骰最后一轮且血量/物品/局部状态精确回滚；可中途拉新角色入场；倒计时归零有明确危机反馈；422 揭示可一键确认重发；全部信息隔离负向测试保持通过。
- **完成记录（2026-12-08）**：`Scene` 新增 `exited_participants` 与 `turn_snapshots`（上限 5 轮、结算清空），`TickingClock` 扩展 `hours_per_turn` / `expiry_hook` / `expired_triggered`；新增 `StreamingJsonFieldExtractor` 与 `LLMGateway.stream_structured`（含 `stream_options` 400 自动降级与重试回退非流式）；新增 `SecretLeakError`（严格排除他人 `private_thought`）；前端新增 `EditSceneDialog` 改局弹窗、流式打字机预览、最新轮撤回/重骰（含导演微调）、倒计时归零告警条与 422 一键揭示重发条。验证：后端 `pytest -q` **319 passed**（含新增 `tests/test_v16_m13_stage_director.py` 11 项，覆盖撤回/重骰失败零破坏与异角色状态/传闻回滚、`director_note` 隔离与前缀缓存不变、场内进退场物理信息隔离负向测试、倒计时逐轮扣减/归零钩子/撤回联动、422 候选短语红线、流式提取器与 SSE 增量顺序）；`ruff check app tests scripts`、`mypy app`（53 源文件）、前端 `npm run build` 与三个离线脚本（`demo_flow` / `demo_http_flow` / `playtest --offline`）均零报错通过，`backend/data/` 未被污染。

### Milestone 14：离线作家室升级（从“一次性预览”到“可连载章节库”）
- [x] **章节库 CRUD API 与持久化管理**：新增 `GET /api/writer/chapters`、`GET /api/writer/chapters/{id}`、`PATCH /api/writer/chapters/{id}`、`DELETE /api/writer/chapters/{id}`，记录章节元数据（标题、关联场景、POV、字数、更新时间）；关闭弹窗或刷新页面后仍可在作家室浏览与管理全部历史章节。
- [x] **Markdown 排版渲染与在线精修**：将当前纯文本展示升级为“排版阅读 / Markdown 编辑”双模式，支持在作家室内直接修改润色并保存回 `backend/data/chapters/`。
- [x] **文风控制、流式成文与跨章衔接**：成文请求支持自定义文风/节奏指令、可选引用上一章结尾摘要以保持连贯续写、流式输出预览，以及一键导出单章或合集 Markdown。
- **验收标准（DoD）**：连续生成多章并刷新页面后，可在作家室完整检索、排版阅读、二次编辑保存与合并导出；跨章生成仍严格通过限知 POV 与秘密隔离安检。
- **完成记录（2026-12-08）**：新增 `ChapterMeta` / `ChapterDetail` / `ChapterIndex` / `ChapterPatch` 与确定性中英文 `count_chapter_words`；`StateManager` 扩展 `chapters/index.json`（含缺失/幽灵索引自愈、`1.5.0 → 1.6.0` 迁移自动重建与 `delete_chapter_ids` 单事务写删回滚），`TemplateService` 与 `HistoryService` 同步放行并校验 `chapters/index.json`；`WriterService` 与 `api/writer.py` 新增章节库 CRUD、单章/合集 UTF-8 Markdown 导出、文风与上一章末 600 字跨章衔接（严格限知 POV 与秘密/他人内心隔离 422 拦截）及 `POST /api/writer/render_stream` 流式成文（含泄密零落盘与非流式网关降级）；`writer_render.j2` / `prompts.json` / `PromptService` 兼容热更新；前端新增零依赖无 XSS 的 `MarkdownReader`，并将 `WriterRoomDialog` 升级为双栏连载章节库工作台。验证：后端 `pytest -q` **330 passed**（含新增 `tests/test_v16_m14_writer_library.py` 11 项）、`ruff check app tests scripts`、`mypy app`（54 源文件）、前端 `npm run build`（`vite build && tsc --noEmit`）以及三个离线脚本（`demo_flow` / `demo_http_flow` / `playtest --offline`）均零报错通过，`backend/data/` 未被污染。

### ~~Milestone 15：宏观世界活力与中长程记忆防遗忘~~（已取消，2026-12-08）
- ⛔ **更有活力的宏观日常推演 / 世界暗流冲突钩子** → 并入 **M21 分级世界模拟**（议程推进、确定性冲突检测、预算化快进）。
- ⛔ **分层记忆压缩机制** → 并入 **M19 全局事件库与记忆召回**（钉住 / 实体召回 / 近期 / 分层摘要四路召回，取代 `MEMORY_WINDOW = 15` 窗口）。
- ⛔ **势力格局与传闻联动** → 并入 **M17 势力实体** + **M21 提案队列**。
- *`docs/06_V1.6_Design.md` §6 的设计保留作参考，不再实施。*

### Milestone 16：沙盒可视化与工作台质感升级
- ⛔ ~~**动态人物关系图谱**~~：已移至 **M24 大世界工作台**，基于实体层支持按势力 / 弧线 / 地点筛选子图（见 `docs/07` §13）。
- [x] **角色视觉辨识度**：支持为角色分配主题色标与印章/头像（默认汉字印章 + 可选本地图片），贯穿角色池、微观舞台、时间轴与关系图谱，降低多人对戏扫读成本。
- [x] **导演工作流与上手引导**：优化空状态的新手引导与“立即开演”入口，提炼高频操作快捷入口并补充键盘快捷键（如单步推演、快捷降下天道、切换视图）。
- **验收标准（DoD）**：3~8 人局下多人对戏的发言归属一眼可辨；高频创作路径无需频繁翻找系统菜单；`npm run build` 零报错且窄屏布局正常。
- **完成记录（2026-12-09）**：后端新增 `avatar_utils.py`（PNG/JPEG/WebP 魔数校验、<=512KB、禁 SVG/伪造扩展名），`CharacterVisual` / `CharacterVisualPatch` 防止 PATCH/POST 伪造 `avatar_file`，`StateManager` 扩展 `binary_writes` 与 `assets/avatars/` 原子存取，`POST/GET/DELETE /api/characters/{id}/avatar` 与删角色联动清理头像、时光机恢复及模板 zip 导出/导入；`seal_text` 接入秘密隔离安检。前端新增 `CharacterAvatar`（8 种传统色标 + ID 确定性哈希兜底 + 汉字印章 + 本地头像）贯穿角色池/舞台事件/直播草稿/时间轴/X 光面板/新建角色，新增 `OnboardingGuide` 开书三步指引、`useHotkeys`（`1`/`2`/`Space`/`I`/`N`/`?`）与 `HotkeysDialog`，以及 `<1024px` 窄屏左右滑出抽屉适配。验证：后端 `pytest -q` **338 passed**（含新增 `tests/test_v16_m16_visual_and_ux.py` 8 项）、`ruff check app tests scripts`、`mypy app`、前端 `npm run build` 与三个离线脚本均零报错通过，V1.6 正式收口。

### 🚫 V1.6 明确不做（Out of Scope）
- ❌ 引入任何数据库或向量库（SQLite / Postgres / Redis / Chroma 等；所有已规划版本均不做，见 `docs/07` 决策 D-2 / D-3）
- ❌ 实体化世界底座、事实账本、全局事件库（留待 V1.7）
- ❌ 多舞台 / 多地点同时 `ACTIVE` 并行推演、镜头外世界模拟（留待 V2.0）
- ❌ 用户登录、多租户、云端部署

---

## V1.7：大世界底座（已完成，M17–M20）

**核心目标**：把世界从“自由文本”升级为“实体 + 引用 + 索引”，把信息隔离从“全局禁词黑名单”升级为“按观察者计算”，把角色记忆从“最近 15 条”升级为“事件库 + 召回”，为《斗破苍穹》量级的长篇推演打好底座。坚持纯 JSON 存储，不引入数据库与向量库。

- [x] **V1.7 / V2.0 设计基线**：`docs/07_Grand_World_Design.md`（2026-12-08），含目标量级、缺口分析、规划决策 D-1~D-5、数据布局与 1.6→1.7 迁移、各里程碑 Schema / API、ADR-V17 / V20、风险与测试矩阵；后续实现以该文档为准，每个里程碑开工前先细化对应章节。

### Milestone 17：世界底座实体化
- [x] **实体 Schema 与存储**：`power_system.json`（有序境界阶梯 + 星级 + 越阶规则）、`locations/`（地点树、相邻路程、控制势力）、`factions/`（成员与职位、敌友关系、实力）、`items/`（关键物品、唯一性、持有者 / 所在地、来历）；`StateManager.commit()` 增加实体引用完整性校验。
- [x] **角色分级与实体引用**：`Character` 新增 `tier_level`（protagonist / major / minor / extra）、`location_id`、`progression.realm_id / stage_index`；成员与持有关系以势力 / 物品实体为唯一事实来源。
- [x] **`WorldRepository` 内存索引**：启动加载 + 多维索引 + 随事务增量更新 + `.cache/` 派生缓存；推演热路径移除 `list_characters()` / `list_scenes()` 全量读盘。
- [x] **1.6 → 1.7 存档无损迁移**：境界 / 地点 / 势力自动实体化、默认身份面具、hidden_truth → Fact、private_memory → 事件（M17 已完成境界/地点/势力实体化与单事务完整备份，默认面具/Fact 迁移随 M18 落地，事件库迁移随 M19 落地，见 `docs/07` §5.2）。
- [x] **基础实体管理 UI 与压测数据**：世界设定抽屉新增境界 / 地点 / 势力 / 物品 Tab；角色池分组 + 虚拟滚动 + 搜索 + 分页 API；`scripts/gen_stress_world.py` 确定性生成规模压测存档。
- **验收标准（DoD）**：3 套内置模板迁移后 Schema 与引用完整性全部通过；300 角色 / 1000 场景压测存档下冷启动 ≤ 3s、单轮非 LLM 开销 ≤ 200ms；V1.6 全部测试保持通过。
- **完成记录（2026-12-09）**：`APP_VERSION` / `SCHEMA_VERSION` 升级至 `1.7.0`；新增 `entities.py`、`world_repository.py`、`migration_v17.py` 与 `/api/power_system`、`/api/locations`、`/api/factions`、`/api/items` CRUD 路由及 `/api/characters` 分页，打通 `StateManager` 单事务引用完整性校验、`WorldRepository` 增量钩子与 `.cache/index.json` 损坏静默重建，模板/时光机支持 1.7 实体与 `.cache/` 排除及自动迁移；前端世界设定抽屉新增四大实体管理 Tab，角色池支持分级分组、搜索与虚拟滚动，Inspector 下拉联动地点与势力。验证：`pytest -v` **346 passed**（含新增 `tests/test_v17_m17_entities.py` 8 项；300 角色 / 60 地点 / 20 势力 / 200 物品 / 1000 场景压测实测 `cold_start=0.092s`、`context=6.36ms`、`next_turn=15.77ms`，推演热路径 0 次全量读盘）、`ruff check app tests scripts`、`mypy app`、`npm run build` 及三个离线脚本全部通过。

### Milestone 18：事实账本与身份面具
- [x] **事实账本（Fact）**：`secret → restricted → public` 生命周期、按角色 / 势力知晓、揭示与公开化流程（公开化走审批）；场景 `hidden_truth` 等字段保留为编辑入口并自动同步为场景作用域 Fact。
- [x] **身份面具（Persona）与相识关系**：化名 / 伪装、`acquaintances` 记录“以为对方是谁、是否知道真身”、场景参与面具与 `hidden_presence`（如寄居戒指的灵魂）；删除向角色注入全体真名表的逻辑。
- [x] **观察者安检**：禁词按“本场相关实体 + 该角色不知道的事实 + critical 全局禁词 + 未识破的真名 + 他人内心”计算，复杂度与历史总量无关；新旧安检对照测试。
- **验收标准（DoD）**：化名不泄露真名、`hidden_presence` 对非知情者（含选角模型）不可见、restricted 事实不越界、公开化后不再误伤；V1.6 全部隔离负向测试保持通过。
- **完成记录（2026-12-09）**：新增 `schemas/knowledge.py`、`services/knowledge_service.py`、`api/facts.py` 与 `/api/characters/{id}/knowledge`；实现 `Fact`（`secret → restricted → public`）、`Persona`（唯一真身校验与默认真身面具）、`acquaintances` 与场景 `participant_options`（出场面具、`hidden_presence` 与 `hidden_aware_ids`），移除向角色注入全体真名表的逻辑并升级 1.6→1.7 迁移第 6 步；实现五项观察者安检规约（复杂度仅与相关实体成正比）与公开化二次确认防误伤机制；前端新增世界设定「事实账本」Tab、X 光抽屉「他知道什么」认知面板及开台化名/隐匿存在配置。验证：后端 `pytest -v` **354 passed**（含 `tests/test_v17_m18_knowledge.py` 8 项；300 角色/1000 场景压测实测 `next_turn=28.62ms` 且 0 次全量扫盘）、`ruff check app tests scripts`、`mypy app`、前端 `npm run build` 与三个离线脚本全部零报错通过。

### Milestone 19：全局事件库与记忆召回
- [x] **全局事件库**：`events/` 按 200 条分块整体原子覆盖；结算浓缩为场景摘要 + 关键节拍；破境 / 死亡 / 易主 / 势力变动 / 日常均写为事件；内存倒排索引。
- [x] **角色记忆指针与核心承诺**：`MemoryRef`（事件 + 主观解读 + 重要度 + 钉住）、`core_commitments`；复盘输出改为主观记忆写入。
- [x] **四路召回与上下文预算器**：钉住 / 实体触发 / 近期 / 分层摘要（角色阶段 → 弧线 → 卷）；token 预算分配；场内前缀稳定以命中缓存；本场历史过长时折叠前情；`world_rules` 角色可知版本注入角色 System。
- **验收标准（DoD）**：第 300 场时角色仍能正确引用第 1 场的核心事件；上下文不超预算；摘要与写回内容通过观察者安检。
- **完成记录（2026-12-09）**：新增 `schemas/events.py`、`services/memory_service.py` 与 `api/events.py`；实现 `events/chunk_NNNNNN.json`（每块 200 条原子覆盖）与 `summaries/sum_*.json` 分层摘要存储、`StateManager` 引用完整性校验、`WorldRepository`（`_CACHE_VERSION = 3`）事件倒排索引与 1.6→1.7 迁移第 7 步（`private_memory` 无损转为 `legacy_memory` 事件 + `MemoryRef`）；实现四路记忆召回（`① 核心承诺/钉住 -> ④ 阶段摘要 -> ② 非自身实体触发 top 10 -> ③ 近期未覆盖 6 条`）与场内前缀稳定缓存、`CHARACTER_CONTEXT_BUDGET`（15%/30%/40%/15% 顺延分配）与快模型前情折叠（含观察者安检）、未覆盖记忆 >30 自动压缩最旧 20 条，以及 `world.character_rules_summary` 角色 System 常识注入；打通结算/快进/干预/破境/死亡/易主/势力变动全生命周期写事件与 `/api/characters/{id}/memories`、`/commitments`、`/api/world/rules-summary` 接口及前端 X 光记忆面板/世界常识编辑。验证：后端 `pytest -v` **363 passed**（含新增 `tests/test_v17_m19_memory.py` 9 项）、`ruff check app tests scripts`、`mypy app`、前端 `npm run build` 与三个离线脚本全部零报错通过。

### Milestone 20：规则护栏与裁判增强
- [x] **确定性境界比较提示**：基于境界阶梯与物品属性为裁判生成战力参考（不进入角色上下文）。
- [x] **`state_diff` 硬校验**：未持有物品不可用、unique 物品唯一持有、死者不可行动、单场境界变化上限、地点必须存在；死亡与易主一律走提案；校验失败带错重试。
- [x] **可选命运骰**：代码掷骰决定成功档位并写入事件，撤回 / 重骰可复现。
- **验收标准（DoD）**：非法 diff 100% 被拦截；掷骰结果可复现。（可在 M18 完成后与 M19 并行）
- **完成记录（2026-12-09）**：新增 `schemas/rules.py` 与 `services/rules_service.py`，扩展 `RefereeStateDiff`（`item_transfers`、`location_moves`、`realm_changes`、`deaths`）与 `Scene.pending_rule_proposals` / `SceneEvent.fate_dice` / `rule_warnings`；实现裁判专属 `power_brief`（Top 6 对、绝不进入角色上下文）、纯代码 `validate_state_diff` 硬校验与高影响提案路由（未持有物品、unique 冲突、死者再行动、超 `MAX_STAGE_GAIN_PER_SCENE` 与不存在地点 100% 拦截；带错重试裁判最多 2 次，耗尽则丢弃非法部分并保留叙事+标记「规则冲突已拦截」；死亡、易主与顺阶突破一律生成提案经 `POST /api/scenes/{id}/proposals/{proposal_id}` 审批落盘并写事件库；支持 `undo_turn` 同步回滚提案）及确定性命运骰（受境界差与异宝修正，写入 `SceneEvent` 支持撤回/同种子重骰精确复现）；前端增加命运骰开关、事件命运骰徽标、规则冲突拦截告警与舞台高影响提案审批卡片。验证：后端 `pytest -v` **367 passed**（含新增 `tests/test_v17_m20_rules.py` 4 项）、`ruff check app tests scripts`、`mypy app`、前端 `npm run build` 与三个离线脚本全部零报错通过，V1.7 正式收口。

### 🚫 V1.7 明确不做（Out of Scope）
- ❌ 数据库、向量库
- ❌ 镜头外世界模拟、多舞台并行（留待 V2.0）
- ❌ 硬核数值战斗引擎
- ❌ 用户登录、多租户、云端部署

---

## V2.0：活世界（已完成，M21–M25）

**核心目标**：让镜头外的世界自行运转、多条线并行推进、叙事有卷与弧线的骨架，并以一套原创“斗破风格”大世界完成量级验收。

### Milestone 21：分级世界模拟
- [x] **LOD 分级推演**：主要角色推进议程（批量调用）、势力意志推进势力议程、次要角色随势力 / 地点附带描述、群演开场时按需生成并可晋升。
- [x] **预算化快进流水线**：确定性阶段（时钟 / 传闻 / 轻伤恢复 / 约定 / 移动）→ 势力 → 角色 → 冲突检测 → 写回；`TIMESKIP_MAX_CALLS` 预算、执行前预估与降级名单。
- [x] **冲突钩子与提案队列**：同地相遇 / 争夺 unique 物品 / 敌对势力相遇 / 约定到期 → 预填开台钩子；死亡 / 易主 / 破境 / 势力变动 / 公开化 / 蜕变统一进入 `proposals/` 审批；天道视角输出写回角色前二次安检。
- **验收标准（DoD）**：快进 30 天调用数不超预算并产出可一键开台的钩子；高影响结果只生成提案；批量输出隔离负向测试通过。
- **完成记录（2026-12-09）**：`APP_VERSION` / `SCHEMA_VERSION` 升级至 `2.0.0`（支持 `1.7.0 → 2.0.0` 无损迁移与旧字符串 `Faction.agenda` 兼容）；新增 `schemas/agenda.py`、`schemas/proposals.py`、`schemas/sim.py`、`services/proposal_service.py`、`services/world_sim_service.py`、`api/proposals.py`、`api/sim.py` 及 `sim_faction_batch.j2` / `sim_character_batch.j2`（已注册 `prompts.json` 并配齐样张）；扩展 `StateManager`（`proposals/` 目录、事务写删、地点删除清理 `agenda.location_intent_id` 与引用完整性校验）、`WorldRepository`（`_CACHE_VERSION = 4`、`proposals_by_status`、`character_last_active_day`）、`TemplateService`（仅 `include_history=true` 导出 `pending` 提案，严格排除已处理提案）、`HistoryService` 与 `SettleService`（结算建议同步入队）；实现 LOD 分级与先降 L1 再合并 L2 预算裁剪（`operation="timeskip_sim"`）、5 阶段快进流水线（含确定性轻伤恢复、Dijkstra 最短路跨快进位移、3 类确定性冲突钩子、ADR-V17-05 观察者二次安检拦截交叉泄密与 `agenda` 隔离）及 L4 群演按需生成与晋升；前端新增 `TimeskipDialog`（预算预估/降级名单/手动调整）、`ProposalsDialog`（统一提案审批收件箱）、`TopBar` 提案角标、`MacroTimeline` 势力动向与冲突钩子一键开台、`CreateSceneDialog` 召唤路人及 `InspectorPanel` 角色议程编辑与晋升。验证：后端 `pytest -v` **376 passed**（含新增 `tests/test_v20_m21_world_sim.py` 9 项）、`ruff check app tests scripts`、`mypy app`（74 源文件）、前端 `npm run build`（`vite build && tsc --noEmit`）以及三个离线脚本（`demo_flow` / `demo_http_flow` / `playtest --offline`）全部零报错通过，`backend/data/` 未被测试污染。

### Milestone 22：多舞台并行
- [x] **多场景状态**：`ACTIVE / SUSPENDED / SETTLED`，同一角色同时只在一个场景；快进要求无进行中场景。
- [x] **按场景加锁**：`scene_lock` + `world_lock` 固定加锁顺序；跨场景状态变更即时生效并由规则校验兜底。
- [x] **前端多舞台 Tab**：每个 Tab 独立自动播放，暂停 / 注入仍等待本场 `turn_done`。
- **验收标准（DoD）**：两个以上场景交替推演无状态冲突；并发与锁顺序测试通过。
- **完成记录（2026-12-09）**：细化 `docs/07_Grand_World_Design.md` §11 契约；扩展 `SceneStatus`（`ACTIVE | SUSPENDED | SETTLED`）与 `Scene.start_day / end_day`（`start_day` 写入开台时钟天数、`end_day` 于结算对齐且校验 `end_day >= start_day`）、`TimeskipPreviewResponse.suspended_scene_ids` 及 `POST /api/scenes/{id}/suspend`、`POST /api/scenes/{id}/resume`（支持挂起态直接结算）；`StateManager.commit()`、`WorldRepository`（`_CACHE_VERSION = 5`、`suspended_scene_ids`、`open_scene_by_participant`）、`StageService`、`TemplateService`、`api/world.py` 与 `api/characters.py` 协同守卫同角色仅能存在于单一未结算舞台；`WorldSimService` 与 `DailyService` 仅阻塞于 `ACTIVE` 场景并完整冻结 `SUSPENDED` 场景参与者（归入 L0）与副本倒计时；`SceneLocks` 拆分为 `scene_lock(scene_id)` / `scene_locks(scene_ids)` + `world_lock()` 并按协程任务追踪持锁栈强制 `scene_lock(升序) -> world_lock` 顺序防死锁；`StageService.next_turn / regenerate_turn` 与 `SettleService.settle` 在 `scene_lock` 内并发跑 LLM、仅在提交期短暂获取 `world_lock` 重读最新世界/角色并对原始 `raw_diff` 重校验跨场景冲突，`UsageTracker` 通过 `contextvars` + `scene_id` 避免并发分账串台；前端重构为按 `scene_id` 隔离的 `sceneStates` 运行态与独立多定时器调度，升级 `MicroStage` 顶部多场景 Tab 栏、挂起/恢复控制、`DivineConsole` 单 Tab 独立控制及 `CreateSceneDialog / EditSceneDialog` 跨舞台角色占用互斥提示。验证：后端 `pytest -v` **384 passed**（含新增 `tests/test_v20_m22_multi_stage.py` 8 项）、`ruff check app tests scripts`、`mypy app`（74 源文件）、前端 `npm run build`（`vite build && tsc --noEmit`）以及三个离线脚本（`demo_flow` / `demo_http_flow` / `playtest --offline`）全部零报错通过，`backend/data/` 未被测试污染。

### Milestone 23：叙事层
- [x] **卷 / 弧线**：开台归属弧线、弧线进度与摘要。
- [x] **世界级约定**：如“三年之约”，到期前与到期当天自动生成高优先级钩子（关闭 `open_questions` 遗留的世界级倒计时问题）。
- [x] **伏笔追踪与按弧线成书**：伏笔埋下 / 提示 / 回收状态流转；作家室按卷 → 弧线组织章节并提示可回收伏笔。
- **验收标准（DoD）**：约定到期自动触发；作家室按弧线成书且通过限知 POV 安检。
- **完成记录（2026-12-09）**：细化 `docs/07_Grand_World_Design.md` §12 契约；新增 `schemas/narrative.py`（`Volume`、`Arc`、`VolumeLibrary`、`Commitment`、`Thread`、`ThreadSuggestion`）、`services/narrative_service.py` 与 `api/narrative.py`；扩展 `Scene.arc_id`、`ChapterMeta.arc_id`、`SummaryNode.arc_id / volume_id`、`ConflictHook.related_commitment_id / arc_id`、`AftermathSummaryOutput.thread_suggestions`、`StateManager`（`narrative/` 事务读写与第 9 条引用完整性校验）、`WorldRepository`（`_CACHE_VERSION = 6`、叙事索引增量刷新）、`TemplateService` 与 `HistoryService`；打通 `StageService` 开台/改局弧线联动、`SettleService` 自动弧线摘要与伏笔建议、`WorldSimService` 约定提前 N 天预警与到期触发钩子（含秘密约定隔离）、`MemoryService` 第 ④ 路卷/弧线摘要召回及 `WriterService` 按弧线成书 + 伏笔回收提示 + 限知 POV 422 隔离拦截；前端新增 `NarrativeDialog`（并在 `TopBar` 展示到期倒计时徽标），升级 `CreateSceneDialog`、`SettleDialog`（伏笔建议审批 Tab）与 `WriterRoomDialog`（按弧线成书、伏笔多选、按卷›弧线分组章节库）。验证：后端 `pytest -q` **388 passed**（含新增 `tests/test_v20_m23_narrative.py` 4 项）、`ruff check app tests scripts`、`mypy app`（77 源文件）、前端 `npm run build` 与三个离线脚本（`demo_flow` / `demo_http_flow` / `playtest --offline`）全部零报错通过，`backend/data/` 未被测试污染。

### Milestone 24：大世界工作台与设定导入
- [x] **实体浏览器与全局搜索**：跨角色 / 地点 / 势力 / 物品 / 事实 / 事件检索与引用关系。
- [x] **可视化视图**：地点树 / 地图（角色分布与控制势力）、势力格局图、人物关系图谱（由 M16 移入，支持子图筛选）。
- [x] **钩子与提案收件箱**：一键开台、批量审批。
- [x] **AI 设定批量导入**：长文本分块抽取实体草稿 → 去重合并 → 引用解析 → 人工审阅 → 单事务落盘；秘密内容落为 secret Fact；遵守导入预算。
- **验收标准（DoD）**：从一份设定集文本导入 50+ 实体并无重复、可整体撤销；300 节点下图谱筛选流畅；`npm run build` 零报错。
- **完成记录（2026-12-09）**：细化 `docs/07_Grand_World_Design.md` §13 契约；新增 `schemas/workbench.py`、`schemas/lore_import.py`、`services/workbench_service.py`、`services/import_service.py`、`api/workbench.py` 与 `assist_import.j2`（已注册 `prompts.json` 并更新 `test_prompt_api` 16 项校验）；扩展 `ProposalService.batch_resolve`、`POST /api/proposals/batch-resolve` 及 `config.py`（`import_max_calls=12`、`import_chunk_chars=4000`）；实现 6 类实体统一索引与双向引用、地点层级舆图、势力外交格局、300 角色高密度关系子图筛选、收件箱冲突钩子汇聚及分块预算抽取→交叉去重复用→引用解析→秘密安全路由→单事务落盘与时光机整批撤销；前端新增 `WorldWorkbenchDialog`（实体浏览器 / 地点舆图 / 势力格局图 / 人物关系图谱 / 叙事脉络 / AI 设定导入 6 大 Tab），升级 `ProposalsDialog`（多选批量审批与冲突钩子一键预填开台）并接入 `TopBar` 与 `SystemMenu`。验证：后端 `pytest -q` **390 passed**（含新增 `tests/test_v20_m24_workbench_import.py` 2 项）、`ruff check app tests scripts`、`mypy app`（82 源文件）、前端 `npm run build`（`vite build && tsc --noEmit`）以及三个离线脚本（`demo_flow` / `demo_http_flow` / `playtest --offline`）全部零报错通过，`backend/data/` 未被测试污染。

### Milestone 25：量级验收
- [x] **原创大世界内置剧本**：≥ 10 阶境界、40 地点、12 势力、60 名角色（12 名 major）、30 件关键物品、20 条初始秘密、1 卷 3 弧线开局。
- [x] **规模压测与一致性审计**：压测记录写回 `docs/07` §14；`scripts/audit_consistency.py` 检查引用完整性、物品唯一、死者行动、境界跳变、化名与秘密泄露。
- [x] **长线试玩**：连续推演一卷（≥ 50 场景、≥ 20 次快进、≥ 3 次多舞台并行），审计零硬错误。
- **验收标准（DoD）**：以上全部完成并记录。
- **完成记录（2026-12-09）**：通过 `scripts/build_grand_martial_fixture.py` 生成原创东方玄幻大世界内置剧本《焚天炎域录》（`backend/fixtures/grand_martial` 与 `grand_martial_template.json`：10 重境界 × 9 阶、42 地点、12 势力、60 角色含 2 名主角与 12 名 `major`、30 件关键物品、22 条秘密/受限事实、1 卷 3 弧线 + 3 项约定 + 3 条伏笔 + 3 条初始事件），接入 `TemplateService` 只读发现与激活；新增 `scripts/audit_consistency.py` 审计 6 类硬约束并验证可 100% 检出注入故障；升级 `scripts/gen_stress_world.py`（支持 20,000 事件与 `--benchmark`），同时定位并优化了 `MemoryService.recall` 未命中缓存时对 3,136 条关联事件重复安全校验及 `WorldRepository.events_for_entities(..., copy=False)` 的热点（召回与拼装从 `3539.44ms` 降至 `11.30ms`），300 角色 / 1000 场景 / 20,000 事件实测冷启动 `0.4904s`（≤3s）、单角色上下文 `11.30ms`（≤50ms）、单轮非 LLM 开销 `108.34ms`（≤200ms）；新增 `scripts/playtest_volume.py` 完成一卷长线试玩（50 场结算、21 次快进至第 106 天、6 次约定钩子、3 路并行舞台同时推演、第 50 场成功召回第 1 场核心事件、限知 POV 按弧线成书、全盘审计 `audit_ok=True` / 0 硬错误），结果已写入 `docs/07_Grand_World_Design.md` §14。验证：后端 `pytest -v` **394 passed**（含新增 `tests/test_v20_m25_scale_acceptance.py` 4 项）、`ruff check app tests scripts`、`mypy app`（82 源文件）、前端 `npm run build`（`vite build && tsc --noEmit`）以及 5 个离线脚本（`demo_flow` / `demo_http_flow` / `playtest --offline` / `audit_consistency` / `playtest_volume`）全部零报错通过，`backend/data/` 未被任何测试或脚本污染，**V2.0 正式收口**。

### 🚫 V2.0 明确不做（Out of Scope）
- ❌ 数据库、向量库（向量召回作为 V2.x 之后的可选增强再评估）
- ❌ 后台常驻自动世界循环（世界只在作者快进时运转）
- ❌ 用户登录、多租户、云端部署、在线模板市场

---

## V3.0：生态与深度创作工作流（远期探索）

- [ ] **可选向量召回**：当存档突破 V2.0 量级时，评估在实体召回之外接入本地向量检索（需先修订 `AGENTS.md` 存储红线）。
- [ ] **本地模型深度适配**：针对 Ollama / vLLM 等本地部署模型优化并发与 JSON 约束，实现零 API 成本推演。
- *注：原 V2.0 的“长期记忆检索 / 多线并行 / 混合裁判”已分别重新规划为 M19 / M21–M22 / M20；原 V3.0 的“伏笔追踪 / 多章节连贯成书”已前移至 M23。*
