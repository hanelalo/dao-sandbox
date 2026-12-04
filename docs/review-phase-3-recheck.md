# Milestone 3（Phase 3）二次复核与遗留项处理记录

> **复核对象**：`docs/review-phase-3.md` 首轮 Review 之后的当前工作区（含 R3-M1 ~ R3-M6 修复、二次复核修复与遗留项处理）。
> **复核基准**：`ROADMAP.md`、`docs/01~04`、`AGENTS.md`、`backend/app/schemas/*` 与 `backend/app/api/*`。
> **复核日期**：2026-12-04。
> **结论：PASS。首轮 Major / Minor 全部关闭；二次复核发现的 R3-M7 ~ R3-M9 与遗留项已处理；M3 可保留 `[x]`，进入 M4。**

---

## 0. 验证记录

| 项目 | 命令 | 结果 |
| :--- | :--- | :--- |
| 前端构建 + 类型 | `cd frontend && npm run build`（含 `tsc --noEmit`） | **退出码 0** |
| 后端测试 | `cd backend && .venv/bin/python -m pytest -q` | **184 passed** |
| Ruff | `.venv/bin/ruff check app tests scripts` | **All checks passed** |
| mypy | `.venv/bin/mypy` | **Success: no issues found in 31 source files** |
| HTTP / SSE E2E | `.venv/bin/python -m scripts.demo_http_flow` | **全流程通过**：建场 → 3 轮 SSE → inject（普通 / 422 / reveal）→ settle → 蜕变/破境 PATCH → 余波传闻 → 7 天快进 → 作家室 |
| 存档污染 | `git status --short backend/data` | 无输出 |

---

## 1. 二次复核问题关闭

### R3-M7：X 光旧快照覆盖新状态 —— ✅ 已修复

- 新增字段级合并（`frontend/src/components/inspector-panel.tsx:133-225`）：
  - 外部推演 / 结算 / inject / 快进到达时，用户**没改过**的字段吸收最新值；
  - 用户**改过**的字段保留编辑；
  - 关系网按 `trust` / `impression` 逐字段合并。
- 保存期间（`isGenerating / isSettling / isInjecting / isTimeskipping`）禁用保存，并用实时 store 二次校验（`inspector-panel.tsx:323-332`）。
- 保存响应按提交快照为基线合并保存期间的新编辑（`inspector-panel.tsx:360`）。
- 附带修复：`turn_done` 不带 `world`，但裁判的 `state_diff.key_items` 现在会同步进 Store（`sandbox-store.ts` `applyTurn`），避免世界设定编辑器读到旧物品状态。

### R3-M8：长请求期间控制台仍可发起冲突请求 —— ✅ 已修复

- `use-stage-runner.ts:41-42` 引入统一 `isBusy`；`submitInject` / `runTurn` / `toggleAutoPlay` / `settleScene` / `runTimeskip` 均增加跨操作守卫。
- `divine-console.tsx:82` 引入 `busy`，统一禁用下一轮、自动播放（播放态保留安全暂停）、指定发言、喊卡、inject 与宏观快进按钮。
- 自动播放 effect 等待 `isBusy` 结束（`use-stage-runner.ts:266-269`）。

### R3-M9：结算确认可选已死亡角色作为强制蜕变目标 —— ✅ 已修复

- `divine-console.tsx:479` 的蜕变列表改用 `aliveParticipants`；后端 `guards.py:114-128` 不再收到死者目标。

### Minor

| 编号 | 状态 | 处理 |
| :--- | :--- | :--- |
| R3-m10 422 提示不区分来源 | ✅ | `divine-console.tsx:330`、`micro-stage.tsx:243` 仅在 `stageError.source === 'inject'` 时显示揭示提示 |
| R3-m11 旧场景失败后新场景排队事件悬挂 | ✅ | `use-stage-runner.ts:157-163` 新增 `flushCurrentSceneQueue`，三条失败路径均补发当前场景的排队事件 |
| R3-m12 余韵 1~2 人与建场下限冲突 | ✅ | 创建弹窗支持 `minParticipants` / `maxParticipants`（`create-scene-dialog.tsx`）；余韵预填 `1~2`（`settle-dialog.tsx:258-259`），普通建场仍为 2~5 |

---

## 2. 遗留项处理

### 2.1 X 光可编辑字段（PRD 4.1 vs docs/04）

- 按 **PRD 4.1 优先**（AGENTS 冲突优先级：ROADMAP > PRD > docs/03 > docs/04），X 光现在支持：
  - `immutable_core`（姓名 / 出身 / 底层执念）——标注“天道特权编辑”，保存时后端走 `allow_immutable_core_change=True`；
  - `private_memory`（每行一条，可增删改）；
  - 原有 `evolving_profile / progression / cognitive_card / relationships / revealed_phrases / status / location`。
- `docs/04` 的布局、X 光说明与交互细节已同步更新，不再写“不可变内核只读”。

### 2.2 世界设定编辑器（PRD 4.1）

- 新增 `frontend/src/components/modals/world-config-dialog.tsx`，入口在左侧「山河概览」右侧 `⚙`：
  - Tab 1：标题 / 基调 / 主题 / 静态规则 / 隐藏真相 / 秘密关键词；
  - Tab 2：当前天数、时间描述、倒计时增删改；
  - Tab 3：地点、关键物品的增删改；
  - Tab 4：公开传闻（每行一条）。
- 为避免 PATCH 深合并无法删除字典键，新增 **`PUT /api/world`**（`backend/app/api/world.py`）：
  - 完整 `World` 校验后原子覆写；
  - `public_rumors` 去重并执行 `assert_no_world_secret` 秘密安检；
  - 与前端 `api.replaceWorld` 对接。
- 新增测试：`test_put_world_replaces_world_and_removes_nested_keys`、`test_put_world_rejects_secret_rumor_without_writing`（`backend/tests/test_api.py`）。
- `docs/03` API 契约、`docs/04` 视图清单与状态切片、`ROADMAP.md` M3 复选框均已更新。

### 2.3 角色新建（docs/04 的 `[+ 新建角色]`）

- 经核对：ROADMAP M3 与 PRD 均未要求角色创建；后端也没有 `POST /api/characters`。
- 为避免提前扩张 V1 范围，采用**文档对齐**：
  - `docs/04` 移除 `[+ 新建角色]`，注明 V1 使用 `backend/data/characters/` 的初始剧本角色；
  - `ROADMAP.md` Out of Scope 增加“新建/删除角色 API 与角色阵容管理”。
- X 光仍可编辑现有角色全部字段；若后续需要新建角色，应作为独立里程碑与后端 API 一起设计。

### 2.4 可复现 E2E

- 新增 `backend/scripts/demo_http_flow.py`：
  - 使用确定性 `MockGateway`（复用 `scripts.demo_flow`），通过 `httpx.ASGITransport` 走真实 FastAPI 路由与 SSE；
  - 临时数据目录，不触碰 `backend/data`；
  - 覆盖建场、3 轮 `actor_picked → char_acted → turn_done`、inject 的 200/422/reveal、settle、蜕变/破境 PATCH、世界传闻 PATCH、7 天快进、作家室；
  - 最后校验场景 `SETTLED`、事件数、`revealed_phrases`、角色蜕变/破境、章节文件与无 `.tmp` 残留。
- 运行：`cd backend && .venv/bin/python -m scripts.demo_http_flow`（可选 `--data-dir` 保留存档供检查）。
- 该脚本覆盖前端使用的 REST/SSE 契约；UI 构建由 `npm run build` 验证。真正的浏览器自动化留待 M4 首次试玩。

---

## 3. 残余边界与说明

1. **浏览器自动化仍缺失**：`demo_http_flow.py` 是 API/SSE 级 E2E，不替代真实浏览器对自动播放、拖拽、弹窗焦点的验证；M4 的首轮试玩仍需人工或后续引入 Playwright。
2. **世界编辑器是整体覆写**：`PUT /api/world` 以提交内容为准，适合单机单用户；多人/多标签同时编辑时是 last-write-wins，V1 不引入版本冲突检测。
3. **X 光字段级合并的语义**：用户显式编辑的同一字段优先覆盖外部更新；这是作者意图，不是静默覆盖。未编辑字段吸收最新状态。
4. **不可变内核编辑无独立审计日志**：仍通过 `StateManager` 原子落盘，并由 Git 承担版本回溯（V1 设计）。
5. **角色新建不在 V1**：已同步 docs/04 与 ROADMAP Out of Scope，不留下“文档要求但 API 不存在”的悬空项。

---

## 4. 结论

- 首轮 R3-M1 ~ R3-M6 与二次复核 R3-M7 ~ R3-M9、Minor 全部关闭。
- X 光可编辑字段、世界设定编辑器、余韵 1~2 人、可复现 HTTP/SSE E2E 均已落地；角色新建以 V1 范围文档对齐的方式关闭。
- `npm run build`、`pytest`（184）、`ruff`、`mypy` 与 `demo_http_flow` 全部通过，`backend/data/` 未被污染。
- **Milestone 3 完成，可进入 Milestone 4 端到端试玩。**
