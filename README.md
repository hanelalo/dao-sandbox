# 天道沙盒（DaoSandbox）V2.0

本地部署的交互式多 Agent 故事推演沙盒。你扮演「天道 / 作者」，控制宏观节奏与变量投放；AI 角色在严格的信息隔离下自主演戏，按需离线成文。项目面向长篇大世界推演（300+ 角色、50+ 地域、20+ 势力、多卷多弧线、多舞台并行），全程坚持**纯本地 JSON / Markdown 存储**（无数据库、无向量库）。

- **实体化大世界**：有序境界体系、地点树、势力格局、关键物品、事实账本（`secret → restricted → public`）、身份面具（`Persona`）与全局事件库四路记忆召回。
- **分级世界模拟（宏观）**：按天 / 月快进，按 LOD 分级与调用预算推进势力与主要角色议程，自动检测同地相遇、争夺唯一物品、敌对势力、世界级约定到期等冲突钩子并支持一键开台。
- **多舞台并行推演（微观）**：支持多场 `ACTIVE / SUSPENDED` 舞台并行（同一角色互斥）、流式打字机演出、单轮撤回与重骰、场内动态改局、倒计时真实流逝与到期危机钩子、规则硬校验与可选命运骰。
- **软着陆与统一提案收件箱**：喊卡后并发复盘写入主观事件记忆；破境、蜕变、死亡、物品易主、势力变动、事实公开化等高影响结果全部进入提案收件箱，经人工审批后单事务落盘。
- **叙事层与离线作家室**：按卷 › 弧线组织场景与章节，追踪世界级约定与伏笔（埋下 / 提示 / 回收）；双栏连载章节库支持限知 POV 流式成文、跨章衔接、Markdown 排版阅读/精修与合集导出。
- **大世界工作台与创作工具**：实体浏览器、地点舆图、势力格局图、人物关系图谱、AI 创世向导与长文本批量设定导入、Lorebook、Git 时光机、Token 成本仪表盘、Prompt 热更新、内置图文手册与护眼双主题。

> 当前版本 **V2.0**（M1–M25 已全部收口，M15 已取消并拆并入 M19 / M21）。数据库、向量检索、后台常驻自动循环与登录系统不在当前范围内；架构总览见 `docs/02_Architecture.md`，大世界设计基线见 `docs/07_Grand_World_Design.md`，图文手册见 `docs/tutorial/`（也可在应用顶部「手册」直接阅读）。

---

## 1. 环境要求

| 依赖 | 版本 |
| :--- | :--- |
| Python | 3.11+（开发验证使用 3.13） |
| Node.js | 20+ |
| npm | 10+ |
| LLM | 任意兼容 OpenAI `/v1/chat/completions` 的服务（OpenAI / DeepSeek / Moonshot / 本地 vLLM 等） |

端口约定（均可在启动命令 / 环境变量中覆盖）：

| 服务 | 默认端口 |
| :--- | :--- |
| FastAPI 后端 | `9000` |
| TanStack Start 前端 | `9001` |

如端口被占用，可在 `9000~9002` 内覆盖，例如：

```bash
BACKEND_PORT=9002 FRONTEND_PORT=9000 ./start.sh
```

---

## 2. 快速开始

### 2.1 后端

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # 含运行与开发依赖
cp .env.example .env
```

编辑 `backend/.env`，至少填写：

```dotenv
OPENAI_API_KEY=sk-...
OPENAI_BASE_URL=https://api.deepseek.com
STRONG_MODEL=deepseek-chat       # 角色演戏 / 裁判 / 蜕变 / 成文 / AI 创世
FAST_MODEL=deepseek-chat         # 选角 / 复盘 / 世界模拟 / 记忆摘要 / 批量导入
```

> `STRONG_MODEL` / `FAST_MODEL` 可以相同；网关仍按调用场景分级路由。

启动 API：

```bash
cd backend
.venv/bin/uvicorn app.main:app --reload --port 9000
```

健康检查：<http://localhost:9000/api/health>  
交互式 API 文档：<http://localhost:9000/docs>

### 2.2 前端

```bash
cd frontend
npm ci
cp .env.example .env   # 可选；默认就是 http://localhost:9000
npm run dev
```

打开 <http://localhost:9001>。

前端只通过 `VITE_API_BASE_URL`（默认 `http://localhost:9000`）请求 FastAPI；TanStack Start 不承担文件读写或 LLM 调用。

### 2.3 一条命令启动（推荐）

确认后端 `.venv` 与前端 `node_modules` 已安装后，在仓库根目录：

```bash
./start.sh                 # 前台一起启动，Ctrl+C 一起停
```

常用管理命令：

```bash
./start.sh start all       # 后台一起启动
./start.sh stop all        # 一起停止
./start.sh status          # 查看 PID 与端口
./start.sh start backend   # 只启后端
./start.sh stop backend    # 只停后端
./start.sh start frontend  # 只启前端
./start.sh stop frontend   # 只停前端
./start.sh restart all     # 后台重启
```

`start` / `stop` 通过 `.run/*.pid` 管理进程，日志在 `.run/backend.log` 与 `.run/frontend.log`。端口被占用时可用 `BACKEND_PORT` / `FRONTEND_PORT` 在 `9000~9002` 内覆盖。

---

## 3. 第一次试玩与内置剧本

### 3.1 四套开箱即用内置剧本（位于 `backend/fixtures/`，运行时只读）

可在应用顶部「系统 → 剧本管理」一键切换，或使用「从零创世 + AI 向导」创建原创世界：

| 模板 ID | 剧名 | 题材与定位 |
| :--- | :--- | :--- |
| `initial` | 《落日残碑》 | 低魔写实修仙（默认初始剧本，3 人局，适合快速上手） |
| `court_intrigue` | 《雪夜金殿》 | 古风权谋（朝堂博弈与密谋） |
| `fog_manor` | 《雾港孤宅》 | 古典悬疑（暴风雪山庄式推理与身份秘密） |
| `grand_martial` | 《焚天炎域录》 | 东方玄幻大世界（10 阶境界、42 地点、12 势力、60 角色、30 件关键物品、22 条事实、1 卷 3 弧线 + 约定/伏笔） |

### 3.2 核心游玩闭环

1. **宏观推进**：默认进入**宏观日常时间轴**；点击「推进 7 天 / 30 天」或打开预算化快进弹窗，查看预估 LLM 调用次数与降级名单后推进时间，观察势力动向、日常简报与冲突钩子。
2. **开启舞台**：从冲突钩子一键开台，或点击左侧「+ 开启新场景」选择地点、角色（支持配置出场化名、隐匿存在 `hidden_presence`、召唤群演、归属弧线与可选命运骰）。同一角色互斥的前提下可同时开启多个舞台 Tab，支持挂起（`SUSPENDED`）与恢复。
3. **微观演戏**：点击「下一轮」或「自动播放」（支持实时流式预览、单轮撤回与重骰、场内动态改局拉人/退场）。自动播放期间点击「安全暂停」或发送天道事件，都会等待当前轮 `turn_done` 落盘后再执行。
4. **软着陆与审批**：点击「喊卡结算」，审阅认知与关系更新、战后余波传闻与伏笔建议；高影响结果（破境、蜕变、死亡、易主、势力变动、事实公开化）统一进入顶部「提案收件箱」支持单条或批量审批。
5. **连载成文**：点击顶部「作家室」，按场景或按卷 › 弧线勾选已结算场次，选择限知 POV / 上帝视角、文风与跨章衔接，流式渲染并在线精修、导出单章或合集 Markdown。

---

## 4. 主要工作台与系统工具入口

- **大世界工作台**（顶部入口）：6 大 Tab 一站式浏览与管理——实体浏览器（6 类实体全局搜索与双向引用）、地点舆图、势力格局图、人物关系图谱（支持按势力/弧线/地点筛选子图）、叙事脉络、AI 设定批量导入（长文本分块抽取 → 去重 → 审阅 → 单事务落盘）。
- **叙事管理**（顶部入口）：管理卷（Volume）、弧线（Arc）、世界级约定（到期预警与自动钩子）与伏笔（埋下 / 提示 / 回收）。
- **提案收件箱**（顶部角标）：统一审批破境、蜕变、死亡、物品易主、势力变动与事实公开化提案，支持多选批量审批与冲突钩子一键开台。
- **使用手册 & 主题切换**（顶部入口）：内置图文使用手册（同步 `docs/tutorial/`，快捷键 `H` 唤出），支持护眼日间 / 夜间双主题切换与快捷键面板（`?` 唤出：`1`/`2` 切视图、`Space` 推演/暂停、`I` 降下天道、`N` 开台、`H` 手册）。
- **系统菜单**：
  - **世界观词条（Lorebook）**：关键词触发设定，`public` 与 `referee_only` 严格隔离。
  - **时光机**：查看 `backend/data/.git` 提交与分支，预校验后事务回滚或开平行分支。
  - **消耗与成本**：查看今日 / 7 天 / 30 天 / 全部 Token、缓存命中与预估费用（价格表见 `backend/pricing.json`，可用 `PRICING_FILE` 覆盖）。
  - **剧本管理**：保存当前存档为模板、导出 / 导入 zip、激活内置或自定义剧本。
  - **Prompt 热更新**：编辑全部 **16 个** Jinja2 模板，保存前执行语法、变量白名单、禁变量、必需字段与样张渲染校验。

---

## 5. 测试与验证

### 5.1 后端

```bash
cd backend
.venv/bin/pytest -v
.venv/bin/ruff check app tests scripts
.venv/bin/mypy app
```

测试从 `backend/fixtures/` 复制固定基线到 `tmp_path`，**不读取也不写入运行时存档 `backend/data/`**。

### 5.2 前端

```bash
cd frontend
npm run build        # vite build + tsc --noEmit
npm run typecheck
```

### 5.3 教程同步评估

涉及前端 UI、交互、API、Prompt 或内置剧本改动时，运行教程同步门禁（详见 `AGENTS.md`）：

```bash
cd backend
.venv/bin/python -m scripts.check_tutorial_sync
.venv/bin/python -m scripts.check_tutorial_sync --strict
```

### 5.4 可复现验证与压测脚本

以下脚本均在临时目录或固定基线上运行，不污染 `backend/data/`：

```bash
cd backend

# 服务层闭环（默认离线桩，加 --real 调用真实模型）
.venv/bin/python -m scripts.demo_flow

# HTTP / SSE 契约闭环（离线桩）
.venv/bin/python -m scripts.demo_http_flow

# 完整试玩（默认真实模型，加 --offline 切换离线桩）
.venv/bin/python -m scripts.playtest --offline --data-dir /tmp/dao_playtest

# 一卷长线试玩（50 场景 + 20+ 快进 + 多舞台并行 + 限知成书 + 一致性审计）
.venv/bin/python -m scripts.playtest_volume

# 存档一致性审计（引用完整性 / 唯一物品 / 死者行动 / 境界跳变 / 化名与秘密）
.venv/bin/python -m scripts.audit_consistency --data-dir /tmp/some_world

# 300 角色 / 1000 场景 / 20,000 事件规模压测
.venv/bin/python -m scripts.gen_stress_world --out /tmp/dao_stress --benchmark
```

---

## 6. 数据与重置

- **运行时存档目录**：`backend/data/`（主仓库 `.gitignore` 已忽略）：
  - **故事状态（进入 `backend/data/.git`）**：`manifest.json`、`world.json`、`timeline.json`、`lorebook.json`、`scene_presets.json`、`power_system.json`、`characters/`、`locations/`、`factions/`、`items/`、`facts/`、`events/`、`summaries/`、`proposals/`、`narrative/`、`scenes/`、`chapters/`、`assets/avatars/`；
  - **工具与派生缓存（不进入数据 Git）**：`.cache/`（`WorldRepository` 派生索引，损坏时自动重建）、`prompts/`、`templates/`、`exports/`、`backups/`、`snapshots/`、`imports/`、`usage.json`、`.transactions/`、`.git/`。
- **新克隆 / 清空后自动引导**：后端启动时若 `world.json` 缺失且数据目录无故事文件，会自动从 `backend/fixtures/initial/` 原子引导初始剧本并迁移至当前 Schema 版本（`2.0.0`）。
- **数据 Git 仓库（时光机）**：恢复通过 `StateManager.replace_story_tree()` 单事务写入，**严禁手工在 `backend/data/` 上执行 `git checkout` / `reset --hard` / `clean`**。
- **完全重置存档**（停止后端后执行）：

```bash
rm -rf backend/data
# 下次启动后端会自动重新引导初始剧本并初始化 data/.git
```

> `usage.json` 与 `.cache/` 可随时删除，不影响故事状态。不要把 `.env`、真实 API Key 或运行时存档提交到公开仓库。

---

## 7. 目录结构

```text
dao-sanbox/
├── backend/
│   ├── app/
│   │   ├── api/            # 18 组 REST / SSE 路由
│   │   ├── core/           # StateManager / WorldRepository / ContextBuilder / LLMGateway / 迁移 / 遥测
│   │   ├── prompts/        # 16 个 Jinja2 模板 + prompts.json 元数据
│   │   ├── schemas/        # Pydantic v2 模型（世界/实体/知识/事件/规则/提案/叙事/工作台等）
│   │   └── services/       # 舞台/结算/世界模拟/记忆/知识/规则/提案/叙事/工作台/导入/作家/时光机等服务
│   ├── data/               # 运行时存档（独立 data/.git，主仓库忽略）
│   ├── fixtures/           # 4 套只读内置剧本（initial / court_intrigue / fog_manor / grand_martial）
│   ├── pricing.json        # 模型价格表（可编辑）
│   ├── scripts/            # 演示、长线试玩、一致性审计、压测与教程同步检查脚本
│   └── tests/              # pytest 单元测试与集成测试（全量使用 tmp_path）
├── frontend/               # TanStack Start + React 19 + TypeScript strict + shadcn/ui + Tailwind + Zustand
├── docs/
│   ├── 01_PRD.md ~ 07_Grand_World_Design.md   # 产品、架构与各版本设计基线
│   └── tutorial/           # 系统内置图文使用手册与 manifest.json
├── start.sh                # 前后端一键启动与进程管理
├── AGENTS.md               # 研发规范与架构宪法
├── ROADMAP.md              # 里程碑与验收记录
└── README.md
```

---

## 8. 常见问题

**`无法连接 FastAPI 后端`**  
确认后端已在 `9000` 端口启动，且 `frontend/.env` 的 `VITE_API_BASE_URL` 指向正确地址。后端 CORS 放行 `localhost` / `127.0.0.1` 的 `9000~9002`。

**`OPENAI_API_KEY 未配置` / 模型调用 502**  
检查 `backend/.env` 是否存在、Key 与 `OPENAI_BASE_URL` 是否匹配；`STRONG_MODEL` / `FAST_MODEL` 必须非空。服务启动本身不校验 Key，只有真正调用 LLM 时才会报错。

**注入事件或保存数据返回 422**  
内容命中了当前上下文禁词（场景隐藏真相、秘密事实、未识破真名、未公开机缘或他人内心）。天道注入命中秘密时，前端会弹出候选秘密短语条，支持**一键勾选加入 `reveal_phrases` 并重发**；他人内心不可作为公开事件，请改写为公开可观察表述。

**建场或拉人返回 409**  
V2.0 支持多舞台并行，但**同一角色同时只能存在于一个未结算（`ACTIVE` 或 `SUSPENDED`）场景中**。请先将冲突角色所在场景喊卡结算或移出，再开新台。副本模式至少需要 2 名参与者，普通场景/余韵小剧场允许 1 名。

**快进被阻断（409）**  
宏观快进要求当前没有 `ACTIVE` 场景；处于 `SUSPENDED` 挂起态的场景允许快进，但其参与者与副本倒计时会在快进期间自动冻结。

**时光机显示「Git 不可用」**  
后端未找到 `git` 可执行文件，或设置了 `DATA_GIT_ENABLED=false`。安装 Git 后重启即可，其他功能不受影响。

**费用显示「未配置价格」**  
在 `backend/pricing.json` 中为对应模型补充 `input_per_1m` / `cached_input_per_1m` / `output_per_1m`，或通过 `PRICING_FILE` 指向自定义价格表。

**Prompt 保存或模板导入失败（422）**  
Prompt 覆盖须通过语法、变量白名单、禁变量、`required_tokens` 与样张渲染校验；模板 zip 导入会拒绝路径穿越、符号链接、非法文件类型、超限大小/文件数或高于当前 `schema_version` 的存档。

---

## 9. 工程红线（摘要）

- **观察者信息隔离**：`ContextBuilder` + `KnowledgeService` 按观察者严格隔离 `secret/restricted` 事实、未识破真名、`hidden_presence`、隐藏机缘、未参与事件与他人 `private_thought`，并在写入与落盘前做统一安检。
- **原子事务与内存索引**：`StateManager.commit()` 以 journal 事务保证多文件原子落盘与崩溃自动回滚；`WorldRepository` 维护内存多维索引与 `.cache/` 派生缓存，推演热路径零全量读盘。
- **高影响提案审批**：普通结算只写事件记忆、认知与关系，不直接改 `evolving_profile`；破境、蜕变、死亡、易主、势力变动与事实公开化统一经 `proposals/` 人工审批落盘。
- **无阻塞与并发安全**：每次 `next_turn` 仅推进 1 轮并流式推送 SSE；多舞台严格遵守 `scene_lock(升序) -> world_lock` 加锁顺序防死锁。
- **纯本地极简存储**：不使用数据库、向量库或 Redis；`StateManager` 是 `backend/data/` 的唯一读写入口。

更完整的架构与设计细节见 `docs/02_Architecture.md`、`docs/07_Grand_World_Design.md` 与 `ROADMAP.md`。
