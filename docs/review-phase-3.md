# Milestone 3（Phase 3）前端三栏天道控制台 Review 报告

> **复核对象**：当前工作区未提交内容 —— `frontend/`（全新）、`ROADMAP.md` 的 Milestone 3 勾选与完成记录、`.gitignore`。
> **复核基准**：`ROADMAP.md`、`docs/01_PRD.md`、`docs/02_Architecture.md`、`docs/03_Detailed_Design.md`、`docs/04_Frontend_and_Interaction_Design.md`、`AGENTS.md`，以及 `backend/app/schemas/*` 与 `backend/app/api/*` 的实际契约。
> **复核日期**：2026-12-04。
> **复核方式**：逐文件静态审查 + 前后端契约对照 + 实际执行构建/类型检查/后端测试；未修改任何代码与存档。
> **结论：PASS（Milestone 3 功能面与 DoD 达标；发现 6 个 Major 级状态一致性/交互缺陷与若干 Minor，建议在 Milestone 4 联调前修复）。**

---

## 0. 验证记录

| 项目 | 命令 | 结果 |
| :--- | :--- | :--- |
| 前端构建 | `cd frontend && npm run build` | **成功**：`vite build` 退出码 0；随后 `tsc --noEmit` 退出码 0 |
| TypeScript | `cd frontend && npx tsc --noEmit` | **TSC_EXIT=0**，无类型错误/警告 |
| 后端测试 | `cd backend && .venv/bin/python -m pytest -q` | **182 passed in 1.46s** |
| 存档污染 | `git status --short backend/data` | **无输出**，`backend/data/` 未被构建或测试污染 |
| 忽略规则 | `git check-ignore -v ...` | `frontend/node_modules` / `.tanstack` / `.output` / `.nitro` 均已被 `.gitignore` 覆盖 |
| 服务端越界 | `grep -rn "createServerFn" frontend/src` | **无匹配**；前端全部数据交互走 `fetch → http://localhost:8000/api/*` |

补充说明：

- `vite build` 输出中的 Rollup/Nitro 提示（external module unused、sourcemap 偏差）来自上游依赖，属于非致命 warning，不是项目类型错误，不影响 DoD。
- `PATCH /api/world` 只提交 `dynamic_state.public_rumors` 时，经实测不会清空 `locations` / `key_items`（`WorldPatch.apply` 的 `exclude_unset` 递归行为成立）。
- 仓库内没有可复现 M3 完成记录中“临时目录 + Mock OpenAI + 浏览器全链路”的脚本/测试，该段验证无法从当前仓库复跑（见 §4.4）。

---

## 1. 结论摘要

| 严重度 | 数量 | 说明 |
| :--- | :--- | :--- |
| Blocker | 0 | 无阻断性缺陷；构建、测试、主流程均可运行 |
| Major | 6 | 排队操作与场景绑定错误、结算并发竞态、点名持久化、审批建议单丢失、失败后残留注入、作家室无效选择 |
| Minor | 8 | `visible_to=[]` 语义、审批非原子、列表排序、初始勾选、提示噪音、切场景 SSE 串台、倒计时位置、建场人数 |
| 文档/范围冲突 | 4 | PRD 与 docs/04 对可编辑字段不一致、世界配置编辑入口缺失、`+ 新建角色` 无后端支撑、E2E 不可复现 |

Milestone 3 的六项复选框均有对应实现，建议保留 `[x]`；但 §2 的 Major 问题会在 Milestone 4 的“自动播放/暂停/inject 防并发”验收中被直接触发。

---

## 2. Major 问题

### [Major] R3-M1：排队 inject 绑定“执行时的当前场景”，可能注入到错误的场景

**位置**

- `frontend/src/hooks/use-stage-runner.ts:84-97` `submitInject` —— 把 payload 存入全局 `pendingInject`
- `frontend/src/hooks/use-stage-runner.ts:181-185` —— 本轮 `turn_done` 后才执行队列
- `frontend/src/hooks/use-stage-runner.ts:40-44` `executeInject` —— 执行时才读取 `state.currentSceneId`
- `frontend/src/store/sandbox-store.ts:206-215` `selectScene` —— 不清理 `pendingInject`

**触发场景**

1. 场景 A 自动播放中，用户输入天道事件并发送；因 `isGenerating === true`，事件进入队列。
2. 用户点击左侧角色池中的场景 B（`selectScene` 不拦截、不清队列）。
3. A 的 `turn_done` 到达，`runTurn` 调用 `executeInject`，读取到的 `currentSceneId` 已是 B。

**影响**

- 原本针对 A 的事件被写入 B：轻则 422（可见角色/秘密不匹配），重则把 A 的局势变量投进 B，破坏叙事状态。
- 与 `docs/04` §3 流程二“注入属于当前场景”的语义不符。

**修复建议**

- `pendingInject` 改为 `{ sceneId, payload }`，执行前校验 `sceneId === currentSceneId`；不一致则丢弃并提示。
- `selectScene` 中同时清空 `pendingInject`（以及 `isInjecting` 相关的残留提示）。

---

### [Major] R3-M2：喊卡确认弹窗未停止自动播放，`next_turn` 与 `settle` 可能并发

**位置**

- `frontend/src/components/divine-console.tsx:113-116` `openSettle` —— 只打开确认框，未 `setAutoPlaying(false)`
- `frontend/src/hooks/use-stage-runner.ts:190-197` —— 自动播放 1.5s 定时器在确认框打开期间仍会触发
- `frontend/src/components/divine-console.tsx:484-498` —— 确认按钮仅受 `isSettling` 约束，未考虑 `isGenerating`
- `frontend/src/hooks/use-stage-runner.ts:216-238` `settleScene` —— 直到确认时才停表

**触发场景**

1. 自动播放两轮之间（`isGenerating === false`）点击“喊卡结算”，确认框打开但播放未停。
2. 1.5s 后定时器触发下一轮 `next_turn`。
3. 用户点击“确认喊卡”，`settle` 请求与 `next_turn` 在全局写锁上竞争。

**影响**

- 后端写锁可保证落盘不损坏，但用户会看到“确认喊卡后还多演了一轮”。
- 若 `settle` 先拿到锁并把场景置为 `SETTLED`，随后到达的 `next_turn` 会返回 409，前端弹出“场景已结算，无法继续推演”的错误，与结算成功提示同时出现。
- 违反 `docs/04` §3“中途暂停/干预必须等本轮 `turn_done` 落盘”的防冲突原则。

**修复建议**

- `openSettle` 立即 `setAutoPlaying(false)`；或让确认按钮在 `isGenerating` 时显示“等待本轮结束”并禁用。
- 与“开新场景 / 作家室”保持一致 —— 这两处都已通过 store 停表（`sandbox-store.ts:257-271`），唯独喊卡确认漏掉。

---

### [Major] R3-M3：`forcedNextActorId` 永久生效，自动播放会一直点名同一角色

**位置**

- `frontend/src/store/sandbox-store.ts:235-251` `applyTurn` —— 仅当被点名角色死亡时才清空
- `frontend/src/hooks/use-stage-runner.ts:116` —— 每轮都发送当前 `forcedNextActorId`

**影响**

- “指定发言”一旦选择，后续每一轮都会强制该角色，自动播放退化为单人循环。
- PRD 4.3 的语义是“手动指定**下一轮**发言角色，或交给裁判自动选角”；当前实现与该措辞不符。

**修复建议**

- 在 `turn_done` 应用后把 `forcedNextActorId` 复位为 `null`（即“点名只作用于下一轮”）。
- 若产品实际想要“锁定焦点角色”，应改为显式锁定开关并在 UI 上说明，而不是沿用“指定发言”文案。

---

### [Major] R3-M4：结算结果弹窗一旦关闭，蜕变/破境建议单永久丢失

**位置**

- `frontend/src/components/modals/settle-dialog.tsx:243` —— `onOpenChange` 允许 Esc / 遮罩关闭
- `frontend/src/components/modals/settle-dialog.tsx:569-577` —— “稍后再议”直接关闭
- `backend/app/services/settle_service.py:143-146` —— 返回前场景已落盘为 `SETTLED`
- `backend/app/services/guards.py:47-49` —— 已结算场景无法再次 `settle`

**影响**

- 建议单只存在于本次 HTTP 响应的内存中；`GET /api/world` 不带 `evolution_proposals` / `progression_proposals`。
- 用户关闭弹窗后，余波传闻还能从 `scene.aftermath` 找回，但蜕变与破境的 `reason`、`current/proposed` 提案无法再取回，只能去 X 光手动重填。
- “稍后再议”这一按钮文案暗示可以延后处理，实际是“放弃审批”。

**修复建议**

- 二选一：
  1. 在 `saving` 之外也阻止 Esc/遮罩关闭，移除或改写“稍后再议”为“放弃本次建议”并二次确认；
  2. 将建议单临时持久化（localStorage 或以 `PENDING` 字段写入场景文件），提供重开入口。
- 若产品接受“仅本次审批”，至少要把关闭行为改为显式确认，避免误触丢失。

---

### [Major] R3-M5：`pendingInject` 在失败路径不清空，可能在后续轮次“迟到执行”

**位置**

- `frontend/src/hooks/use-stage-runner.ts:137-147`、`149-159`、`161-176` —— 三条 `turn` 失败分支均未清 `pendingInject`
- `frontend/src/hooks/use-stage-runner.ts:40-82` `executeInject` —— 直接发送路径也不清 `pendingInject`

**触发场景**

1. 推演进行中提交事件 X，进入队列。
2. 本轮失败（网络/SSE/JSON 校验），`pendingInject` 仍为 X。
3. 用户直接再次发送事件 Y（此时 `isGenerating === false`，走 `executeInject`），成功后 X 仍残留。
4. 下一次成功推演结束时，旧的 X 被自动执行一次 —— 产生重复或过期事件。

**修复建议**

- `turn` 失败时清空队列，或保留但要求用户显式“重试排队事件”。
- `executeInject` 成功后也清空同一场景的残留队列。
- 队列项带 `sceneId` 后可顺带解决 R3-M1。

---

### [Major] R3-M6：作家室允许选择“进行中”场景与任意 POV，提交必被后端拒绝

**位置**

- `frontend/src/components/modals/writer-room-dialog.tsx:60-63` —— `renderableScenes` 只过滤 `events.length > 0`
- `frontend/src/components/modals/writer-room-dialog.tsx:65-71` —— 任意场景可勾选
- `backend/app/services/writer_service.py:41-45` —— 非 `SETTLED` 场景返回 422
- `frontend/src/components/modals/writer-room-dialog.tsx:218-231` —— POV 下拉列出全部角色
- `backend/app/services/writer_service.py:123-127` —— POV 角色必须参与所选场景，否则 422

**影响**

- 用户可以把“进行中”场景勾上，点击渲染后只得到一条错误 toast；与 `docs/04` §1“勾选已完成的 1~N 个场景”不一致。
- POV 角色若不在所选场景中，同样必失败。

**修复建议**

- 左侧列表只展示 `status === 'SETTLED'` 的场景（保留“进行中”徽标仅作提示、不可勾选）。
- POV 选项按已选场景的 `participants` 并集过滤，`omniscient` 永远保留；无有效 POV 时禁用渲染。

---

## 3. Minor 问题

| 编号 | 位置 | 问题 | 建议 |
| :--- | :--- | :--- | :--- |
| R3-m1 | `divine-console.tsx:101-105`、`366-431` | `visible_to` 空数组被转成 `null`（全场广播），UI 无法表达 `docs/03` §2.3 的“显式 `[]` = 无人可见”；且 `visibleTo` 切换场景不重置，可能携带旧场景角色 ID 触发 422 | 空选择保持 `[]` 或显式提供“无人可见”选项；场景切换时清空选择 |
| R3-m2 | `settle-dialog.tsx:202-213` | 角色 PATCH 与世界 PATCH 用 `Promise.all` 并发，任一失败时可能部分落盘，界面只报单条错误 | 改用 `allSettled` 并汇总失败项，或先写世界传闻再写角色 |
| R3-m3 | `left-panel.tsx:172`、`state_manager.py:152-158` | `list_scenes` 按随机 `scene_<hex>` 文件名排序，刷新后“舞台”列表顺序不稳定 | 后端按创建时间排序，或前端不再依赖数组顺序；`hydrate` 的 fallback 场景同理 |
| R3-m4 | `writer-room-dialog.tsx:49-58` | 初始勾选包含“已结算但 0 事件”的场景，这些场景不出现在可见列表中却会被提交 | 初始勾选改为可见的 `settledScenes` |
| R3-m5 | `use-stage-runner.ts:250-256` | 每次快进都对已锁定的瓶颈重复弹“急需机缘突破”警告 | 仅对本轮新触发 `bottleneck_locked` 的角色提示 |
| R3-m6 | `micro-stage.tsx:286-326`、`sandbox-store.ts:206-215` | 生成中切换场景不会中止在途 SSE，后续 `char_acted` / `pendingActor` 会渲染到新场景上；`isGenerating` 全局锁会让新场景按钮短暂不可用 | SSE 事件带 `scene_id` 校验后再写入 store；切换场景时允许忽略旧场景事件 |
| R3-m7 | `micro-stage.tsx:89-157`、`top-bar.tsx:76-111` | `docs/04` §1 要求微观舞台顶部显示副本倒计时，当前只在全局顶栏显示 | 功能可达，属于位置偏差；可在舞台头部复用 `ticking_clocks` |
| R3-m8 | `create-scene-dialog.tsx:99-103` | 提交下限为 1 人，`docs/04` 写 2~5 人 | 明确“拉入舞台”预填 1 人是否允许直接开演；若不允许，提交时校验 ≥2 |

---

## 4. 文档与范围对齐

### 4.1 X 光可编辑字段

- PRD 4.1 要求可手动编辑 `immutable_core`、`evolving_profile`、`progression`、`cognitive_card`、`relationships`、`private_memory`。
- `docs/04` §1 把 `immutable_core` 标为只读、`evolving_profile` 标为可编辑。
- 当前实现遵循 `docs/04`：`inspector-panel.tsx:261-274` 只读展示内核，`inspector-panel.tsx:508-529` 只读展示私有记忆；后端 `PATCH` 实际支持两者（`schemas/api.py:86-103`）。
- **需要产品确认以哪份文档为准**；若按 PRD，需补 `private_memory` 编辑入口（至少支持增删条目）并明确 `immutable_core` 的编辑例外。

### 4.2 世界配置编辑入口缺失

- PRD 4.1 的“世界观配置”要求维护基调、主题、静态规则、隐藏真相、时钟与动态世界状态。
- 当前前端只展示世界状态；`PATCH /api/world` 仅被结算传闻使用（`settle-dialog.tsx:207-211`）。
- M3 复选框未列此项，但 PRD 将其视为 V1 功能。建议明确写入 ROADMAP 的后续里程碑或纳入 M4 前补齐，避免 V1 验收时出现“功能缺失”。

### 4.3 `[+ 新建角色]` 与后端能力不一致

- `docs/04` §1 的左侧布局包含 `[+ 新建角色]`。
- 后端只有 `PATCH /api/characters/{id}`，没有创建角色的路由；当前前端未实现该按钮是合理的。
- 建议同步修正 `docs/04`，或在 V1.5 规划角色创建，避免文档与实现长期漂移。

### 4.4 M3 完成记录中的端到端验证不可复现

- `ROADMAP.md` Milestone 3 完成记录描述了“临时数据目录 + 本地 Mock OpenAI 服务 + 浏览器全链路”的验证。
- 仓库中只有 M2 的 `backend/scripts/demo_flow.py`，没有对应的前端 E2E 脚本、Mock 服务启动脚本或截图/日志。
- 这不影响 DoD（DoD 只要求构建），但 Milestone 4 需要重复该联调。建议把“临时数据目录 + Mock LLM + 浏览器自动播放/暂停/inject”固化为可重复执行的脚本。

---

## 5. 已确认无问题的部分

- **契约一致性**：`frontend/src/types/api.ts` 与 `backend/app/schemas/api.py`、`scene.py`、`character.py`、`world.py`、`timeline.py` 的字段/可空性一致；`turn_done`、`SettlePayload`、`TimeskipPayload`、`WriterPayload` 均与后端响应模型对齐。
- **构造路径**：`POST /api/scenes` 可省略 `scene_id`，前端未传；`inject` 的 `reveal_phrases`、`visible_to`、`settle` 的 `trigger_evolution_ids` 均按契约发送。
- **深合并**：`PATCH /api/world` 只传 `dynamic_state.public_rumors` 不会清空 `locations` / `key_items`（已实测）。
- **架构红线**：前端没有 TanStack Server Functions、没有文件读写、没有 LLM 调用；后端仍是唯一存档读写方。
- **信息隔离**：前端展示隐藏机缘与世界状态属于“天道/作者视角”，未将其注入任何角色上下文；角色隔离仍由后端 `ContextBuilder` 保证。
- **安全暂停**：暂停只置 `isAutoPlaying=false`，不中断当前 SSE，符合 `docs/04` §3 流程一。
- **X 光未保存保护**：`inspector-panel.tsx:160-172` 通过 `syncedRef` 避免推演更新覆盖用户正在编辑的表单。
- **SSE 解析**：`lib/sse.ts` 以 POST + fetch stream 手工解析 `event:` / `data:` 帧，能正确处理跨 chunk 边界与 `\r\n`。
- **存档隔离**：构建与测试均未改动 `backend/data/`；`.output` / `.nitro` 已正确忽略。

---

## 6. 建议处理顺序

1. **R3-M1 / R3-M5**（同一个根因）：给注入队列加 `sceneId` 并统一清理失败残留。
2. **R3-M2 / R3-M3**：喊卡前停表、点名仅生效一轮 —— 两处都是小改动，直接决定 M4 自动播放联调体验。
3. **R3-M4**：决定“结算建议单是否允许延后审批”；若不允许，收紧弹窗关闭行为。
4. **R3-M6**：作家室过滤，避免用户走进必然失败的路径。
5. **Minor 与文档对齐**：可在 M4 试玩阶段按实际体验批量处理。

完成以上 1~4 后，Milestone 4 的“自动播放 / 暂停 / inject 防并发锁”验收会稳定很多。
