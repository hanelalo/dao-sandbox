# 天道沙盒（DaoSandbox）V1.5

本地部署的交互式多 Agent 故事推演沙盒。你扮演「天道 / 作者」，控制宏观节奏与变量投放；AI 角色在严格的信息隔离下自主演戏，必要时离线成文。

- **宏观日常**：按天 / 月快进，角色修炼、养伤、打探消息，攒经验并在瓶颈处锁死。
- **微观舞台**：拉 2~5 名角色进入场景或副本，逐轮推演，随时暂停、点名或降下天道事件。
- **软着陆结算**：喊卡后并发复盘，更新记忆 / 认知 / 关系；破境与质变只生成建议单，由你审批后落盘。
- **离线作家室**：把已结算的场景日志按指定 POV 渲染为 Markdown 小说章节。

> 当前版本 **V1.5**：在 V1.0 核心闭环之上新增可视化时光机、Token / 成本仪表盘、Lorebook、剧本模板管理与 Prompt 热更新。数据库、RAG、多线并行、登录系统仍不在范围内；V1.5 设计基线见 `docs/05_V1.5_Design.md`。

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
STRONG_MODEL=deepseek-chat       # 角色演戏 / 裁判 / 蜕变 / 成文
FAST_MODEL=deepseek-chat         # 选角 / 复盘 / 日常快进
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

## 3. 第一次试玩

1. 打开前端，默认进入**宏观日常时间轴**；点击底部「推进 7 天 / 30 天」观察日常简报与瓶颈提示。
2. 点击左侧「+ 开启新场景」，选择「秘境石室」与 2~3 名角色，填写初始冲突；副本模式可追加临时规则与隐藏机缘。
3. 在微观舞台点击「下一轮」或「自动播放」。自动播放期间：
   - 点击「安全暂停」只会停止后续轮次，当前轮会完整执行到 `turn_done` 落盘；
   - 输入天道事件后发送，会自动暂停并在当前轮落盘后排队注入，避免并发写冲突。
4. 点击「喊卡结算」，审阅余波单、蜕变 / 破境建议单，确认后回到日常。
5. 点击顶部「作家室」，勾选已结算场景、选择 POV 与字数，渲染并导出第一章。

初始剧本「落日残碑」位于 `backend/data/`：

- `world.json`：世界基调、世界常识、宏观时钟、大势力格局与结构化公开传闻（`id` / `content` / `created_day` / `expires_day`，不含本场秘密）；
- `characters/char_lin.json`、`char_zhao.json`、`char_su.json`：三名初始角色（含各自 `inventory`）。
- 本场隐藏真相、局部布景与副本倒计时属于场景，通过「开启新场景 / 副本」时填写；可用「填入落日残碑秘境」一键带入初始配置。
- 公开传闻带生命周期：快进超过 `expires_day` 会自动清理；喊卡余波单会建议下架旧传闻并生成带有效天数的新传闻。左侧「市井传闻」面板可随时删除或手动投放。

---

## 3.1 V1.5 工具入口（顶部「系统」菜单）

- **世界观词条（Lorebook）**：维护关键词触发的世界设定。`public` 词条进入角色上下文，`referee_only` 只进入裁判/作者侧；写入与注入前都会拒绝隐藏真相、未公开机缘的 name/trigger/reward、秘密关键词与他人内心。匹配经受归一化处理（大小写、空白、中英文标点、字段拆分），避免绕过；新建场景时会用现有场景重校验已有词条。
- **时光机**：查看数据 Git 提交与分支，回滚到任意提交或从提交开平行分支。破坏性操作有二次确认，并在执行前自动提交当前状态。
- **消耗与成本**：查看今日 / 7 天 / 30 天 / 全部 Token、缓存命中与预估费用；单轮、快进、成文也会就地显示本次消耗。价格表位于 `backend/pricing.json`（可用 `PRICING_FILE` 覆盖）。
- **剧本管理**：把当前世界保存为模板、导出 / 导入 zip、从模板开始新游戏。保存当前存档为模板前会执行与 Lorebook 相同的隔离安检（即使不包含历史场景）；导出是只读动作，导入 / 激活会再次校验。内置模板 `initial` 只读；激活会覆盖当前故事树，并自动备份与提交 Git（Git 不可用时仍执行磁盘备份并继续）。
- **Prompt 热更新**：编辑 10 个 Jinja2 模板，保存后下一轮生效。保存前校验语法、变量白名单、禁变量、必需 JSON 字段与样张渲染；失败不会覆盖旧版本。

---

## 4. 测试与验证

### 4.1 后端

```bash
cd backend
.venv/bin/pytest -v
.venv/bin/ruff check app tests scripts
.venv/bin/mypy
```

测试从 `backend/fixtures/initial/` 复制固定基线到 `tmp_path`，**不读取也不写入运行时存档 `backend/data/`**。因此正常游玩、快进或结算不会改变测试结果；修改初始剧本时需同步更新 `backend/fixtures/initial/` 与 `backend/data/`。

### 4.2 前端

```bash
cd frontend
npm run build        # vite build + tsc --noEmit
npm run typecheck
```

### 4.3 可复现脚本

`demo_flow` 默认使用确定性离线桩（不调用模型），加 `--real` 才会读取 `backend/.env` 发起真实请求；`demo_http_flow` 始终使用离线桩（仅验证 REST/SSE 契约），真实模型联调请用 `demo_flow --real`。`playtest` 默认走真实模型，加 `--offline` 可切换离线桩。三者都以 `backend/fixtures/initial/` 的固定初始剧本为种子，不依赖 `backend/data/` 的当前游玩进度。

```bash
cd backend

# M2 服务层闭环：3 轮演戏 + 注入 + 结算 + 30 天快进
.venv/bin/python -m scripts.demo_flow

# M3 HTTP / SSE 闭环：REST + SSE + 审批 + 成文
.venv/bin/python -m scripts.demo_http_flow

# M4 完整试玩：日常 → 秘境 → 注入 → 结算/蜕变 → 成文
# 默认调用 backend/.env 中配置的真实模型；只想验证流程时加 --offline
.venv/bin/python -m scripts.playtest --data-dir /tmp/dao_playtest
```

真实试玩会消耗 Token，建议先加 `--turns 3` 控制规模；脚本结束时会校验全部 JSON 可解析且无 `.tmp` 残留。

---

## 5. 使用真实模型联调

应用运行时始终读取 `backend/.env` 中的 `OPENAI_BASE_URL`、`OPENAI_API_KEY`、`STRONG_MODEL`、`FAST_MODEL`，不需要额外启动代理服务。联调时同时启动后端与前端即可：

```bash
cd backend && .venv/bin/uvicorn app.main:app --reload --port 9000
cd frontend && npm run dev
```

只要 `backend/.env` 配置正确，建场、推演、结算与成文都会直接调用你配置的大模型。

---

## 6. 数据与重置

- **运行时存档目录**：`backend/data/`：
  - 故事状态（进入数据 Git）：`manifest.json`、`world.json`、`timeline.json`、`lorebook.json`、`characters/`、`scenes/`、`chapters/`；
  - 工具与产物（不进入数据 Git）：`prompts/`、`templates/`、`exports/`、`backups/`、`snapshots/`、`imports/`、`usage.json`、`.transactions/`、`.git/`。
- **固定初始剧本基线**：`backend/fixtures/initial/`，供测试、离线脚本与内置模板 `initial` 使用，运行时只读。
- **新克隆 / 清空后自动引导**：后端启动时若 `world.json` 缺失且数据目录没有任何故事文件，`StateManager.seed_initial_if_missing()` 会从 `backend/fixtures/initial/` 原子复制初始剧本。只写缺失文件、绝不覆盖；若已有部分故事文件则跳过并记录 warning。因此 `rm -rf backend/data` 后直接重启后端即可，无需手动复制。
- **数据 Git 仓库**：`backend/data/.git` 由后端启动时自动初始化，用于时光机。提交点包括建场、天道注入、喊停结算、宏观快进、手动保存、模板激活与回滚。恢复内容通过 `StateManager.replace_story_tree()` 事务写入，**不使用 `git checkout` / `reset --hard` / `clean`**。
- **主仓库边界（V1.5 迁移）**：`backend/data/` 已加入根 `.gitignore`。若你的主仓库此前跟踪过运行时存档，请先备份，再执行一次（本仓库交付时未自动执行，避免影响工作区）：
  ```bash
  git rm -r --cached backend/data
  git add .gitignore
  ```
  之后真实游玩数据只进入 `backend/data/.git`，不进入代码仓库。
- **manifest 版本**：`data/manifest.json` 声明 `schema_version` / `app_version`。旧版 `1.x` 会在启动时迁移并备份到 `backups/migrate_*`；高于当前版本会拒绝启动并提示升级后端。
- **快照策略**：V1.5 起 `create_scene` 不再自动生成全量快照；手动快照保留最近 10 个或 30 天。场景前保护由事务 journal + Git 提交承担。
- 单文件写入为 `.tmp` + `os.replace` 原子替换；`next_turn / settle / timeskip / inject / 模板激活 / 时光机回滚` 的多文件变更由 `StateManager` 以事务提交（先备份、再写 COMMITTED、崩溃后启动时自动回滚）。
- `GET /api/world` 与作家室读取使用一致性读快照，不会读到“角色已更新、场景未更新”的半提交状态。
- 想重开一局：停止后端后执行：

```bash
# 方式一：从固定初始基线完全重置（推荐；同时清空数据 Git 历史）
rm -rf backend/data
# 下次启动会自动从 backend/fixtures/initial/ 引导 world.json / characters/，
# 并创建 manifest.json 与 data/.git；也可手动复制基线文件。

# 方式二：保留 data/.git，仅把工作区恢复到某个检查点
# 推荐在前端「系统 → 时光机」中回滚；不要在 data/ 上使用 git checkout/reset --hard。
```

> `usage.json` 可随时删除，删除后仪表盘重新开始，不影响故事状态。
> `prompts/`、`templates/`、`exports/`、`backups/`、`snapshots/`、`imports/` 永远不会被时光机回滚。
>
> 不要把 `.env`、真实 API Key 或运行时存档提交到公开仓库。

---

## 7. 目录结构

```text
dao-sanbox/
├── backend/
│   ├── app/
│   │   ├── api/          # REST / SSE 路由
│   │   ├── core/         # StateManager / ContextBuilder / LLMGateway
│   │   ├── prompts/      # Jinja2 Prompt 模板
│   │   ├── schemas/      # Pydantic v2 数据模型
│   │   └── services/     # 舞台 / 结算 / 日常 / 作家服务
│   ├── data/             # 运行时存档；data/.git 为独立故事仓库
│   │   ├── .git/         # 时光机数据仓库（主仓库忽略 data/）
│   │   ├── prompts/      # Prompt 覆盖层与 .history/
│   │   ├── templates/    # 用户模板
│   │   ├── exports/      # 导出 zip
│   │   ├── backups/      # 模板激活 / 迁移备份
│   │   ├── snapshots/    # 手动快照（保留最近 10 个 / 30 天）
│   │   └── usage.json    # Token / 成本遥测（有界）
│   ├── fixtures/initial/ # 固定初始剧本基线（测试 / 离线脚本种子）
│   ├── pricing.json      # 模型价格表（可编辑）
│   ├── scripts/          # 演示与试玩脚本
│   └── tests/
├── frontend/             # TanStack Start + React + Tailwind + Zustand
├── docs/                 # PRD / 架构 / 详细设计 / 前端设计 / 开放问题
├── start.sh              # 前后端一键启动
├── ROADMAP.md
└── README.md
```

---

## 8. 常见问题

**`无法连接 FastAPI 后端`**  
确认后端已在 `9000` 端口启动，且 `frontend/.env` 的 `VITE_API_BASE_URL` 指向正确地址。后端 CORS 放行 `localhost` / `127.0.0.1` 的 `9000~9002`。

**`OPENAI_API_KEY 未配置` / 模型调用 502**  
检查 `backend/.env` 是否存在、Key 与 `OPENAI_BASE_URL` 是否匹配；`STRONG_MODEL` / `FAST_MODEL` 必须非空。服务启动本身不校验 Key，只有真正调用 LLM 时才会报错。

**注入事件返回 422**  
事件文本命中了世界真相、秘密关键词或他人内心。若确为合法揭示，请在「高级」中填写 `reveal_phrases`（必须原样出现在事件正文中）；他人内心请改写为公开可观察的表述。

**保存世界 / 角色 / 建场返回 422**

写入时会提前检查会进入角色上下文的字段（世界基调、时间描述、公开传闻、场景地点 / 初始冲突 / 局部布景 / 倒计时名称、角色可见字段与随身物品）。命中场景隐藏真相、秘密关键词、他人内心或未公开机缘名时直接拒绝，不再等到下一轮推演才报 500。错误信息会指出具体字段；合法揭示请走 `inject.reveal_phrases` 或角色的 `revealed_phrases`。

**建场返回 409**

V1 为单舞台：同一时间只允许一个 `ACTIVE` 场景。先对当前场景「喊卡结算」，再开启新场景。副本模式至少需要 2 名参与者；普通场景/余韵小剧场允许 1 名。

**角色 / 世界数据看起来没更新**  
推演、结算、快进期间全局写锁会串行化写入；多文件变更以事务提交。前端在忙时会暂缓 X 光保存、刷新与作家室入口。等待当前轮 `turn_done` 后再刷新即可。

**时光机显示「Git 不可用」**  
后端未找到 `git` 可执行文件，或设置了 `DATA_GIT_ENABLED=false`。安装 Git 后重启即可；其他功能不受影响。不要手工在 `backend/data/` 上执行 `git checkout` / `reset --hard` / `clean`——请使用产品内时光机。

**费用显示「未配置价格」**  
在 `backend/pricing.json` 中为对应模型补充 `input_per_1m` / `cached_input_per_1m` / `output_per_1m`，或通过 `PRICING_FILE` 指向其他价格表。未知模型只显示 Token，不估算费用。

**模板导入失败**  
导入会拒绝路径穿越、绝对路径、符号链接、非 `.json` / `.md` 文件、超过 50MB 或 500 个文件的 zip，以及 `schema_version` 高于当前版本的模板。错误信息会指出具体原因，失败不会留下半成品。

**Prompt 保存 422**  
覆盖模板必须通过语法、变量白名单、角色可见模板禁变量、`required_tokens` 与样张渲染校验。错误会指出具体变量或行号；修正后旧版本仍可继续使用，也可点「恢复默认」。

---

## 9. 工程红线（摘要）

- `ContextBuilder` 物理隔离 `scene.hidden_truth`、隐藏机缘、未参与事件与他人 `private_thought`；隔离逻辑有独立 pytest 覆盖。角色 `inventory` 等场内动态状态放在置底 User 消息，避免破坏前缀缓存。世界 / 场景 / 角色写入时提前执行同一套安检，避免推演中途才失败。
- `next_turn / settle / timeskip / inject` 的多文件变更通过 `StateManager.commit()` 事务落盘；崩溃后启动时自动回滚未完成事务，读接口使用一致性快照。
- 普通结算只更新记忆 / 认知卡 / 关系，**不直接修改** `evolving_profile`；破境与蜕变必须经建议单审批。
- 后端不跑长循环：每次 `next_turn` 只推进 1 轮，SSE 依次推送 `actor_picked → char_acted → turn_done`。
- 不使用数据库、向量库、Redis；`StateManager` 是 `backend/data/` 的唯一读写入口。

更完整的业务与技术细节见 `docs/` 与 `ROADMAP.md`。
