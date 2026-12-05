# 天道沙盒（DaoSandbox）V1.0

本地部署的交互式多 Agent 故事推演沙盒。你扮演「天道 / 作者」，控制宏观节奏与变量投放；AI 角色在严格的信息隔离下自主演戏，必要时离线成文。

- **宏观日常**：按天 / 月快进，角色修炼、养伤、打探消息，攒经验并在瓶颈处锁死。
- **微观舞台**：拉 2~5 名角色进入场景或副本，逐轮推演，随时暂停、点名或降下天道事件。
- **软着陆结算**：喊卡后并发复盘，更新记忆 / 认知 / 关系；破境与质变只生成建议单，由你审批后落盘。
- **离线作家室**：把已结算的场景日志按指定 POV 渲染为 Markdown 小说章节。

> 当前仅实现 **V1.0**。数据库、RAG、多线并行、登录系统等 V1.5+ 特性均不在范围内。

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

- `world.json`：世界基调、隐藏真相、时钟与公开传闻；
- `characters/char_lin.json`、`char_zhao.json`、`char_su.json`：三名初始角色。

---

## 4. 测试与验证

### 4.1 后端

```bash
cd backend
.venv/bin/pytest -v
.venv/bin/ruff check app tests scripts
.venv/bin/mypy
```

测试使用 `tmp_path` 复制初始存档，**不会污染 `backend/data/`**。

### 4.2 前端

```bash
cd frontend
npm run build        # vite build + tsc --noEmit
npm run typecheck
```

### 4.3 可复现脚本

`demo_flow` 默认使用确定性离线桩（不调用模型），加 `--real` 才会读取 `backend/.env` 发起真实请求；`demo_http_flow` 始终使用离线桩（仅验证 REST/SSE 契约），真实模型联调请用 `demo_flow --real`。`playtest` 默认走真实模型，加 `--offline` 可切换离线桩。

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

- 唯一存档目录：`backend/data/`（`world.json`、`timeline.json`、`characters/`、`scenes/`、`chapters/`、`snapshots/`）。
- 所有 JSON 写入均为 `.tmp` + `os.replace` 原子替换；场景创建前会生成快照。
- 备份 / 回滚直接使用 Git 或复制目录即可，无需数据库。
- 想重开一局：停止后端，执行 `git checkout -- backend/data`（仅当初始存档已提交）或从备份恢复 `backend/data/`。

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
│   ├── data/             # 本地存档（初始剧本）
│   ├── scripts/          # 演示与试玩脚本
│   └── tests/
├── frontend/             # TanStack Start + React + Tailwind + Zustand
├── docs/                 # PRD / 架构 / 详细设计 / 前端设计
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

**角色 / 世界数据看起来没更新**  
推演、结算、快进期间全局写锁会串行化写入；前端在忙时会暂缓 X 光保存。等待当前轮 `turn_done` 后再刷新即可。

---

## 9. 工程红线（摘要）

- `ContextBuilder` 物理隔离 `hidden_truth`、未参与事件与他人 `private_thought`；隔离逻辑有独立 pytest 覆盖。
- 普通结算只更新记忆 / 认知卡 / 关系，**不直接修改** `evolving_profile`；破境与蜕变必须经建议单审批。
- 后端不跑长循环：每次 `next_turn` 只推进 1 轮，SSE 依次推送 `actor_picked → char_acted → turn_done`。
- 不使用数据库、向量库、Redis；`StateManager` 是 `backend/data/` 的唯一读写入口。

更完整的业务与技术细节见 `docs/` 与 `ROADMAP.md`。
