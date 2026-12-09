# 天道沙盒（DaoSandbox）研发规范与架构宪法

## 1. 项目定位与当前范围
- **项目名称**：天道沙盒（DaoSandbox）V2.0 — 本地部署的交互式多 Agent 故事推演沙盒。
- **核心模式**：人（作者境/天道）控宏观节奏与变量投放，AI 角色在严格信息隔离下自主演戏，按需离线成文。
- **唯一事实来源（冲突时以本文件技术栈为准）**：
  1. `ROADMAP.md`（当前开发里程碑、验收标准 DoD 及 Out of Scope 禁令）
  2. `docs/01_PRD.md`（业务闭环与角色三层成长体系）
  3. `docs/02_Architecture.md` & `docs/03_Detailed_Design.md`（目录结构、JSON Schema、核心算法与 Jinja2 Prompt 模板）
  4. `docs/04_Frontend_and_Interaction_Design.md`（三栏工作台布局与 SSE 时序交互）
  5. `docs/05_V1.5_Design.md`（V1.5 唯一设计基线：时光机、usage、Lorebook、模板、Prompt 热更新及 ADR）
  6. `docs/06_V1.6_Design.md`（V1.6 唯一设计基线：M12–M16 自由创世、舞台导演手感、章节库与工作台质感及 ADR；其中 M15 已取消、M16 关系图谱已移至 M24，以 `docs/07` §2 为准）
  7. `docs/07_Grand_World_Design.md`（V1.7 / V2.0 唯一设计基线：M17–M25 大世界底座与活世界——实体化世界、事实账本与身份面具、事件库记忆召回、规则护栏、分级世界模拟、多舞台、叙事层及 ADR；项目最终目标为《斗破苍穹》量级长篇推演）
  8. `backend/fixtures/`（4 套只读内置剧本基线：`initial`、`court_intrigue`、`fog_manor`、`grand_martial`；`backend/data/` 为运行时存档）
  9. `docs/tutorial/` 与 `docs/tutorial/manifest.json`（系统内置图文使用手册及源码改动影响映射清单）
- **严格范围边界**：V1.0–V2.0（M1–M25，其中 M15 已取消）均已正式收口，当前处于 **V2.0 稳定维护与体验打磨期**。未经用户明确确认规划前，严禁擅自引入 V3.0 特性；数据库、向量检索、后台常驻自动循环、登录系统在当前版本中均不做。

## 2. 技术栈与工程约定（最高优先级）
- **Backend**：`Python 3.11+`、`FastAPI`、`Pydantic v2`、`Jinja2`、`openai`（AsyncOpenAI 客户端）。
- **Storage**：**纯本地 JSON / Markdown 文件存储**（位于 `backend/data/`），严禁引入 SQLite、PostgreSQL、Redis 或任何向量库。仅 `StateManager` 允许读写 `data/` 文件；读查询与推演热路径必须走 `WorldRepository` 内存索引（派生缓存 `.cache/` 随事务增量更新、损坏可自动重建），禁止在推演热路径全量扫盘。
- **Frontend**：**`TanStack Start` + `shadcn/ui` + `Tailwind CSS`**（TypeScript strict）。
  - **架构边界**：TanStack Start 仅作为前端应用层使用（文件路由 + 客户端状态管理 + UI 渲染），**严禁**在 TanStack Server Functions 中编写文件读写或 LLM 调用；所有数据交互统一请求 FastAPI（`http://localhost:9000/api/...`）。
  - UI 组件优先基于 `shadcn/ui` 构建（Drawer、Dialog、Tabs、Badge、Toast 等），保持三栏工作台克制质感。

## 3. 不可违背的工程红线
1. **原子落盘与事务完整性防损坏**：
   - 所有 JSON 写入必须先写 `.tmp` 文件再执行 `os.replace()` 原子替换；多文件变更统一通过 `StateManager.commit()` journal 事务提交并执行实体引用完整性校验，防止中途异常损坏存档。
2. **绝对信息隔离（观察者安检，防上帝视角穿帮）**：
   - `ContextBuilder` 与 `KnowledgeService` 组装角色上下文时，**绝对禁止**注入 `scene.hidden_truth`、`scene.hidden_opportunities`、`scene.secret_keywords`、该角色无权知晓的 `secret / restricted` 事实、未识破的化名真身、非知情者的 `hidden_presence`、未参与的事件，以及其他角色的 `private_thought`。
   - 此隔离逻辑必须有独立的 `pytest` 负向单元测试覆盖，且 LLM 输出与 API 写入落盘前均须通过观察者安检。
3. **三层成长、统一提案审批与防漂移机制**：
   - 角色数据严格区分 `immutable_core`（不可变内核）与 `evolving_profile`（可演化表层）。
   - 普通场景结算（`reflect`）只写入事件库记忆、认知卡与关系网，**严禁直接修改 `evolving_profile`**；破境、蜕变、死亡、关键物品易主、势力变动与事实公开化等高影响变更统一生成提案进入 `proposals/` 队列，经前端用户审批后方可单事务落盘。
4. **LLM 网关与 Prompt Caching 优化**：
   - 通过 `.env` 读取 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`STRONG_MODEL`、`FAST_MODEL`，按 `docs/02_Architecture.md` 执行强/快模型分级路由。
   - 强制使用 Structured Outputs / JSON Mode 解析返回结果，Pydantic 校验失败时附带报错信息自动重试最多 2 次。
   - 组装 Messages 严格遵循“静态/低频在前，动态/高频在后”（场内记忆召回与静态设定前置、动态状态与 Lorebook 置底），最大化命中模型前缀缓存。
5. **无阻塞单步推演与多舞台并发安全**：
   - 后端不跑长循环，每次 `POST /api/scenes/{id}/next_turn` 仅推进 1 轮，并通过 SSE 依次推送 `actor_picked` ->（流式增量）-> `char_acted` -> `turn_done`。
   - 支持多舞台（`ACTIVE / SUSPENDED`）并行，同一角色同时只允许存在于一个未结算舞台；锁获取严格遵循 `scene_lock(升序) -> world_lock` 顺序防死锁。
   - 前端自动播放期间点击“暂停”或“投放天道事件”，必须等待当前场景该轮 `turn_done` 落盘后再执行后续操作，避免状态写冲突。

## 4. 常用开发与验证命令
- **一键启动 / 停止**（在仓库根目录执行）：`./start.sh`（前台一起启停）；`./start.sh start|stop|status [all|backend|frontend]` 支持后台一起或单独管理前后端。端口默认后端 `9000`、前端 `9001`，可用 `BACKEND_PORT` / `FRONTEND_PORT` 在 `9000~9002` 内覆盖。
- **后端**（在 `backend/` 下执行）：
  - 运行测试：`pytest -v`（测试必须使用 `tmp_path` 临时目录，不污染 `backend/data/` 存档）
  - 静态检查：`ruff check app tests scripts`；`mypy app`
  - 教程同步评估：`.venv/bin/python -m scripts.check_tutorial_sync`（支持 `--staged` / `--base <ref>` / `--strict` / `--ack-no-update "<原因>"`）
  - 启动服务：`uvicorn app.main:app --reload --port 9000`
- **前端**（在 `frontend/` 下执行）：
  - 类型检查与构建：`npm run build`
  - 启动开发服务器：`npm run dev`

## 5. 工作流与跨会话纪律
- **按 Milestone 推进**：严格按照 `ROADMAP.md` 的顺序交付（V1.0 M1–M5，V1.5 M6–M11，V1.6 M12–M16（M15 取消），V1.7 M17–M20，V2.0 M21–M25），每完成一个 Milestone 必须亲自运行测试/构建命令验证通过，并更新 `ROADMAP.md` 中的复选框状态。
- **教程同步评估（Tutorial Sync DoD）**：凡涉及前端 UI、交互流程、快捷键、环境配置、API 契约、Prompt 模板或内置剧本的改动，交付或提交前必须执行以下三步：
  1. **评估**：在 `backend/` 运行 `.venv/bin/python -m scripts.check_tutorial_sync`（或 `--base` / `--staged`），判断本次改动是否影响用户可见功能以及具体命中了哪些章节与截图。
  2. **同步**：按评估报告逐项核对 `check_points`，同步更新受影响的 `docs/tutorial/*.md`；若界面布局或交互入口变更导致关联截图过期，必须在隔离临时 `DATA_DIR` 下重截对应 `docs/tutorial/images/*.png`（严禁污染 `backend/data/`）；若新增弹窗（`frontend/src/components/modals/*.tsx`）或后端路由（`backend/app/api/*.py`），必须同步登记到 `docs/tutorial/manifest.json`。
  3. **门禁**：运行 `.venv/bin/python -m scripts.check_tutorial_sync --strict` 确认零阻断项后方可视为完成（若确属纯内部重构/修 Bug 且用户可见行为未变，须使用 `--ack-no-update "<原因>"` 复核通过并在交付说明中注明结论）。
- **默认在 `main` 分支开发**：除非用户明确指定分支，或任务中专门说明了分支策略，否则一律直接基于 `main` 分支开发、提交与合并；不要自行新建或切换到特性分支。
- **代码质量**：保持类型注解完备，禁止留 `TODO` 占位符或假数据逻辑。
