# 天道沙盒（DaoSandbox）V1.0 技术架构方案

## 1. 架构设计原则
1. **确定性代码管账本与隔离，LLM 专注决策与表达**：状态落盘、权限过滤、Diff 校验全部由确定性代码执行。
2. **无阻塞响应式驱动**：后端不跑长循环，完全由前端用户（天道）以单步或定时轮询驱动，随时支持暂停、插手与回滚。
3. **极简本地栈**：V1 不引入数据库、向量库、消息队列等重型中间件，确保单机 5 分钟内可启动，数据目录直接用 Git 做时光机。

## 2. 技术选型
- **后端**：`Python 3.11+` + `FastAPI` + `Pydantic v2` + `Jinja2` + `openai / httpx`（异步并发 + 原生 Structured Outputs 支持最佳）。
- **前端**：`TanStack Start` + `TypeScript strict` + `shadcn/ui` + `Tailwind CSS`（客户端 `EventSource` 接收 SSE 实时流）。
- **存储层**：本地文件系统（JSON + Markdown），通过 `.tmp` + `os.replace` 实现原子落盘。

## 3. 系统分层架构

```text
+-----------------------------------------------------------------------+
|            前端：天道控制台 (TanStack Start + shadcn/ui)              |
|  [左: 世界/角色上帝面板]  [中: 实时舞台/时间轴]  [下: 天道干预操作台]     |
+-----------------------------------+-----------------------------------+
                                    | REST API (指令) / SSE (实时流)
                                    v
+-----------------------------------------------------------------------+
|                    后端：响应式沙盒引擎 (FastAPI)                       |
|  Router Layer: /api/world | /api/characters | /api/scenes | /api/writer|
+-----------------------------------+-----------------------------------+
                                    |
        +---------------------------+---------------------------+
        v                           v                           v
+-----------------+       +-------------------+       +-----------------+
|  StateManager   |       |  ContextBuilder   |       |  AgentService   |
| (原子读写/快照)  |       | (隔离过滤/缓存排序)|       | (无状态LLM封装)  |
| - JSON 校验合并 |       | - 剔除他人thought |       | - CharAgent     |
| - 场景前备份    |       | - 注入evolving表层|       | - RefereeAgent  |
| - 蜕变审批落盘  |       | - 注入副本规则    |       | - ReflectWorker |
+--------+--------+       +-------------------+       | - WriterAgent   |
         |                                            +--------+--------+
         v                                                     |
+-----------------+                                            v
| Local FileStore |                                   +-----------------+
| (data/*.json)   |                                   |   LLMGateway    |
+-----------------+                                   | (路由/重试/校验) |
                                                      +-----------------+
```

## 4. 核心子系统职责
- **`StateManager`（状态存储层）**：唯一有权读写 `data/` 目录的模块。负责 Pydantic Schema 校验、场景前自动快照备份及原子落盘；`state_diff` 合法性拦截在 Milestone 2 由 `StageService` 在落盘前调用 StateManager 执行。
- **`ContextBuilder`（上下文装配器）**：信息隔离的核心安检口。负责剥离 `scene.hidden_truth`、`scene.hidden_opportunities` 和他人的 `private_thought`，并将角色最新的 `immutable_core` + `evolving_profile` 注入 System Prompt；`inventory` 等场内动态状态放入置底的 User 消息。
- **`AgentService`（无状态能力层）**：封装四类 Agent 调用（角色演戏、物理裁判、消化复盘、离线作家），只管输入 Messages 返回强类型对象，不碰文件。
- **`LLMGateway`（模型网关）**：屏蔽底层厂商 API 差异，实现模型分级路由、JSON Schema / JSON Mode 强制约束、指数退避重试与 Pydantic 校验；Token 成本统计属于 V1.5 仪表盘，不在 V1.0 范围内。

## 5. 关键工程决策

### 5.1 双模式结算流（普通结算 vs. 质变蜕变）
- **普通结算（`NORMAL`）**：`SettleService` 并发调用轻量模型更新 `private_memory`、`cognitive_card`、`relationships`，直接原子落盘。
- **质变结算（`EVOLUTION`）**：当角色破境或用户手动勾选蜕变时，额外调用主力模型生成 `evolving_profile` 变更建议单（不直接覆写），返回前端由用户审批确认后再落盘，彻底杜绝角色性格意外漂移。

### 5.2 Prompt Caching 友好排序
`ContextBuilder` 组装 Messages 时严格遵循**“静态/低频在前，动态/高频在后”**，最大化命中主流 LLM API 的前缀缓存：
1. `System`（极高命中）：全局基调 + `immutable_core` + `evolving_profile` + 强制 JSON 协议。（仅在角色发生罕见的“质变蜕变”时失效刷新）
2. `User`（场景级缓存）：历史私有记忆摘要（最近 15 条）+ 当前场景初始设定与副本规则。
3. `History`（逐轮递增）：过滤后的本场景公开对话与裁判结果。
4. `Last User`（每轮变化）：角色当前 `cognitive_card` + `relationships` + `progression` + `status` + `inventory` + `scene.local_state` + `scene.ticking_clocks`。`inventory`、局部布景与倒计时会被裁判逐轮改写，必须留在这一层，不能塞进静态 `System` 或场景级缓存消息。

### 5.3 模型分级路由策略
| 调用场景 | 路由目标 | 原因 |
| :--- | :--- | :--- |
| 角色演戏 (`char_act`) | `STRONG_MODEL` | 需要复杂算计、潜台词与严格遵循人设 |
| 物理裁判 (`referee_resolve`) | `STRONG_MODEL` | 需要严密逻辑防嘴炮开挂、精准输出状态 Diff |
| 角色蜕变评估 (`evolve_profile`) | `STRONG_MODEL` | 决定角色长期气质与格局，需高审美判断 |
| 离线成文 (`writer_render`) | `STRONG_MODEL` | 决定最终小说文笔与“Show, don't tell”质感 |
| 自动选角 (`pick_next_actor`) | `FAST_MODEL` | 简单路由判断，追求低延迟 |
| 普通复盘 (`reflect`) & 日常快进 (`timeskip`) | `FAST_MODEL` | 高并发摘要与数值更新，大幅压低成本 |

### 5.4 异常兜底机制
- **JSON 解析失败**：`LLMGateway` 自动附带报错信息触发最多 2 次自我修正重试；仍失败则向前端返回错误提示，保持当前状态机不动，绝不污染存档。
- **非法状态变更（Milestone 2 实现）**：`StateManager` 拦截试图修改不存在实体或复活已死角色的 `state_diff`，记入 Warning 日志并忽略非法字段。
