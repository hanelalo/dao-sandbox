# 天道沙盒 长篇大世界设计基线（V1.7 / V2.0）

> **文档状态**：已实施收口（V1.7 M17–M20 与 V2.0 M21–M25 均已按本基线完成验收，压测与长线试玩记录见 §14；2026-12-09）。
> **适用范围**：V1.7（M17–M20「大世界底座」）与 V2.0（M21–M25「活世界」）。与 `docs/01~06` 冲突时，本文件对 V1.7 / V2.0 范围优先；V1.6 剩余里程碑仍以 `docs/06_V1.6_Design.md` 为准（M15 与 M16 关系图谱已按 §2 调整）。
> **读者**：后续实现与维护本系统的工程师 / AI Coding Agent。开始任何一个 V1.7+ 里程碑之前，必须通读本文件 §1、§2、§5 以及对应里程碑章节。

---

## 0. 背景：为什么需要这份文档

### 0.1 最终目标量级（以《斗破苍穹》为参照）

| 维度 | 目标量级 | V1.6 实际设计量级 |
| :--- | :--- | :--- |
| 角色 | 主要角色 40+，有名有姓的角色 300+，群演不限 | 3~8 人 |
| 地域 | 50+，层级为 大陆 › 帝国 › 城 › 建筑 | `location` 字符串 |
| 势力 | 20+，带成员、等级、敌友关系 | `factions: dict[str, str]` |
| 力量体系 | 10+ 阶 × 多星的有序境界 | `tier` 自由字符串 + `exp_progress 0~100` |
| 关键物品 | 异火 / 功法 / 斗技 / 丹药，唯一性、归属会变化 | `inventory: list[str]` |
| 时间跨度 | 数年，1000+ 场景，2 万+ 事件 | 数十场景 |
| 叙事结构 | 多卷、多弧线、长期约定（三年之约）、伏笔回收 | 平铺的场景列表 |
| 并行 | 多条线同时推进，镜头外世界自行运转 | 单一 `ACTIVE` 场景，镜头外只有一句日常简报 |

### 0.2 现有系统在大世界下的结构性缺口（代码依据）

1. **记忆遗忘**：`ContextBuilder` 只取 `private_memory[-15:]`（`MEMORY_WINDOW = 15`），而每次快进都会给每个角色追加一条日常记忆，核心剧情很快被挤出窗口。
2. **世界模型扁平**：境界、地点、物品、势力都是自由文本，裁判无法做出确定性判断；`world_rules` 只注入裁判，不注入角色。
3. **身份不可伪装**：`stage_service` / `daily_service` 把**全体角色真名**作为 `known_names` 注入每个角色，无法表达化名、隐藏身份、"藏在戒指里的人"。
4. **秘密单调增长**：所有历史场景的 `hidden_truth`、机缘名在跨场景路径中永久作为禁词，既无法"揭开成为常识"，也会越来越多地误伤合法文本。
5. **全量扫描**：每轮推演都执行 `list_characters()` / `list_scenes()` 全量读盘，并对全部历史场景做禁词和他人内心扫描，开销随存档规模线性增长。
6. **成本不可控**：快进时每个存活角色调用一次 LLM，300 个角色就是 300 次调用，而且没有角色分级。
7. **单线叙事**：同时只能有一个 `ACTIVE` 场景；没有卷、弧线、约定、伏笔等结构。

### 0.3 核心思路

**保留现有微观舞台引擎**（信息隔离、事务落盘、git 时光机、成长审批），作为"镜头内"引擎，并在它周围补齐四层：

```mermaid
flowchart TD
  N["叙事层：卷 / 弧线 / 约定 / 伏笔（M23）"]
  S["镜头内：微观舞台，支持多舞台并行（现有 + M22）"]
  O["镜头外：分级世界模拟 + 冲突钩子（M21）"]
  K["认知层：事实账本 + 身份面具（M18）"]
  M["记忆层：全局事件库 + 按实体召回 + 分层摘要（M19）"]
  R["规则层：境界比较 + state_diff 硬校验（M20）"]
  E["世界底座：实体 + 内存索引 + 角色分级（M17）"]
  N --> S
  N --> O
  S --> K
  O --> K
  S --> R
  K --> M
  M --> E
  R --> E
```

---

## 1. 维护者声明与红线

### 1.1 完全继承的红线（来自 `AGENTS.md`、`docs/05`、`docs/06`）

- **纯本地 JSON / Markdown 存储**，严禁引入 SQLite / Postgres / Redis / 任何向量库；`StateManager` 是 `data/` 的唯一读写入口。
- **原子落盘与多文件事务**：单文件写入必须 `.tmp` + `os.replace()`；跨文件写入必须走 `StateManager.commit()` / `replace_story_tree()` 的事务 journal。**事件库同样不得使用追加写（append）**，按分块文件整体原子覆盖（见 §8.1）。
- **绝对信息隔离**：保留现有全部隔离规则和测试；V1.7 起隔离从"全局黑名单"升级为"按观察者计算"（§7），但**新机制必须是旧机制的超集**，迁移期间旧的负向测试一条都不能删。
- **三层成长与审批制**：普通结算 / 日常 / 世界模拟绝不直接改写 `evolving_profile`；破境、蜕变、**物品易主、角色死亡、势力关系变更、秘密公开化**全部走提案 → 作者审批 → 落盘。
- **Prompt Caching**：静态 / 低频内容在前，动态 / 高频内容在后。记忆召回结果在场景开始时一次算定，作为场景级前缀，场内保持不变（§8.4）。
- **无阻塞单步推演**：`next_turn` 仍然只推进 1 轮；世界模拟按"一次快进一个批次"执行，不跑后台长循环。

### 1.2 V1.7 起新增的红线

1. **实体引用完整性**：所有 `*_id` 引用（地点、势力、物品、境界、事实、事件）在 `StateManager.commit()` 时必须校验存在；删除实体必须在同一事务中清理或迁移全部引用，否则拒绝提交。
2. **禁止每轮全量读盘与全量历史扫描**：服务层只通过 `WorldRepository`（§6.3）访问实体；隔离安检的禁词集合必须按"本场相关实体"划定作用域（§7.4）。新增代码中出现在推演热路径里的 `list_scenes()` / `list_characters()` 视为缺陷。
3. **按观察者计算可见性**：任何注入角色上下文的姓名、事实、事件、记忆，都必须经过 `KnowledgeService.visible_to(observer_id, ...)` 过滤；**禁止直接把真名表或全量事实注入角色 Prompt**。
4. **LLM 调用必须有预算**：快进、世界模拟、批量摘要、设定导入都必须遵守可配置的调用次数 / 金额上限，超出上限时降级处理，绝不静默放大调用量。
5. **"天道视角"输出写回角色前必须二次过滤**：世界模拟、批量摘要等可以看到多人私密信息的环节（天道 / 裁判视角），其输出在写入任何角色的记忆或认知前，必须按目标角色做一次观察者安检（ADR-V17-05）。

---

## 2. 已采纳的规划决策

以下决策已于 2026-12-08 采纳，如需推翻，先修改本节并补充 ADR。

| # | 决策 | 结论 |
| :--- | :--- | :--- |
| D-1 | V1.6 剩余里程碑 | M13、M14 按 `docs/06` 照常交付；**M15 整体取消**，其目标并入 M19（分层记忆）与 M21（日常活力、冲突钩子、势力建议）；**M16 保留"角色视觉辨识度"和"导演工作流 / 上手引导"**，"动态人物关系图谱"移到 M24，基于实体层重新设计。 |
| D-2 | 存储 | 继续使用纯 JSON + 启动时构建的内存索引。目标量级（几千个实体、2 万事件）下不需要数据库。若未来需要支持上万实体，再单独评估，并修改 `AGENTS.md`。 |
| D-3 | 向量检索 | V1.7 / V2.0 不引入。实体倒排索引 + 关键词 + 分层摘要即可覆盖目标量级；向量召回作为 V2.x 之后的可选增强。 |
| D-4 | 内置剧本 | 仓库内置的大世界 fixture 采用**原创的"斗破风格"世界**，不直接内置原著人物与文本；用户可以通过 M24 的设定导入，在本地自行导入任何世界观。 |
| D-5 | 快进成本 | 预算可配置，默认值：单次快进 `TIMESKIP_MAX_CALLS = 24`，`TIMESKIP_MAX_COST_USD` 不设上限（为空）；前端快进弹窗展示预估调用数，超出预算的部分按 §10.4 降级。 |

---

## 3. 范围与非目标

### 3.1 V1.7「大世界底座」（M17–M20）

- **M17 世界底座实体化**：境界体系、地点树、势力、物品实体；角色分级；`WorldRepository` 内存索引；1.6 → 1.7 存档迁移；基础实体管理 UI；规模压测数据生成脚本。
- **M18 事实账本与身份面具**：`Fact` 账本、秘密生命周期、`Persona` 与"相识"建模、按观察者计算的姓名与安检、`hidden_truth` 平滑迁移。
- **M19 全局事件库与记忆召回**：`WorldEvent` 分块存储、角色记忆指针、钉住 / 实体召回 / 近期 / 分层摘要四路召回、上下文预算器。
- **M20 规则护栏与裁判增强**：确定性境界比较提示、`state_diff` 硬校验、可选掷骰。

### 3.2 V2.0「活世界」（M21–M25）

- **M21 分级世界模拟**：角色议程、势力意志、LOD 分级、批量快进、预算、冲突钩子与提案队列。
- **M22 多舞台并行**：多个 `ACTIVE` / `SUSPENDED` 场景、按场景加锁、世界时钟对齐。
- **M23 叙事层**：卷、弧线、世界级约定、伏笔追踪，作家室按弧线成书。
- **M24 大世界工作台与设定导入**：实体浏览器、地点树 / 地图、势力格局图、关系图谱（由 M16 移入）、钩子与提案收件箱、AI 设定批量导入。
- **M25 量级验收**：原创大世界 fixture、规模压测、一致性审计脚本、连续推演一卷的试玩验收。

### 3.3 明确不做（Out of Scope）

- ❌ 任何数据库或向量库（D-2、D-3）。
- ❌ 硬核数值战斗引擎（HP 精确计算、伤害公式）；规则层只做"约束与提示"，叙事判定仍由 LLM 完成。
- ❌ 后台常驻的自动世界循环；世界只在作者触发快进时运转。
- ❌ 用户登录、多租户、云端部署、在线模板市场。

---

## 4. 总体架构与服务职责

| 层 | 新增 / 改造组件 | 职责 |
| :--- | :--- | :--- |
| 存储 | `StateManager`（扩展） | 新增实体目录的原子读写、引用完整性校验、事件分块写入 |
| 仓储 | `WorldRepository`（新增） | 启动时加载全部实体并建立索引；提供按 ID / 地点 / 势力 / 持有者 / 标签的查询；随 `commit()` 增量刷新 |
| 认知 | `KnowledgeService`（新增） | 事实账本、相识关系、按观察者计算可见性、观察者安检禁词集合 |
| 记忆 | `MemoryService`（新增） | 事件写入、记忆指针、四路召回、分层摘要 |
| 规则 | `RulesService`（新增） | 境界比较、`state_diff` 校验、掷骰 |
| 模拟 | `WorldSimService`（替代 `DailyService` 的主体） | 分级快进、议程推进、势力意志、冲突检测、提案生成 |
| 叙事 | `NarrativeService`（新增） | 卷 / 弧线 / 约定 / 伏笔 |
| 上下文 | `ContextBuilder`（改造） | "先召回再装配"、按 token 预算分配；保留全部隔离断言 |
| 舞台 | `StageService` / `SettleService`（改造） | 只依赖仓储 / 认知 / 记忆服务，不再全量读盘 |

---

## 5. 数据布局与版本迁移

### 5.1 运行时目录（在 V1.6 基础上增量扩展）

```text
backend/data/
├── manifest.json                 # schema_version = "1.7.0"（V2.0 为 "2.0.0"）
├── world.json                    # 世界宪法（meta / world_rules / clock / 公告板）
├── power_system.json             # [M17] 境界体系
├── locations/loc_*.json          # [M17] 地点实体
├── factions/fac_*.json           # [M17] 势力实体
├── items/item_*.json             # [M17] 关键物品实体
├── characters/char_*.json        # [M17 扩展] 角色（分级、实体引用、面具、记忆指针）
├── facts/fact_*.json             # [M18] 事实账本，一条事实一个文件
├── events/                       # [M19] 全局事件库
│   └── chunk_000001.json         # 每块最多 200 条，写满后新开一块；只有最新一块可写
├── summaries/sum_*.json          # [M19] 分层摘要节点（场景 / 弧线 / 卷 / 角色阶段）
├── scenes/scene_*.json           # 场景（M22 起可以有多个 ACTIVE / SUSPENDED）
├── narrative/                    # [M23]
│   ├── volumes.json              # 卷与弧线
│   ├── commitments/cmt_*.json    # 世界级约定 / 倒计时
│   └── threads/thr_*.json        # 伏笔
├── proposals/                    # [M21] 待审批提案队列（死亡 / 易主 / 破境 / 势力变动 / 公开化）
│   └── prop_*.json
├── timeline.json / lorebook.json / scene_presets.json / chapters/ / assets/   # 沿用 V1.6
├── .cache/                       # [M17] 可删除的派生索引缓存（不进故事 Git，不进模板）
└── prompts/ templates/ exports/ backups/ snapshots/ usage.json .transactions/ .git/   # 沿用
```

- **ID 规范**（`schemas/common.py` 中统一定义正则）：`loc_`、`fac_`、`item_`、`fact_`、`evt_`、`sum_`、`psn_`、`arc_`、`vol_`、`cmt_`、`thr_`、`prop_` 前缀 + 小写字母 / 数字 / 下划线；境界 ID 采用 `realm_` 前缀，定义在 `power_system.json` 内部。
- **故事 Git 与模板包**：上述所有实体目录都纳入故事 Git 与模板导出；`.cache/` 和 `proposals/` 中已处理（resolved）的提案不进入模板包。`TemplateService` 的允许路径、`StateManager._story_file_paths()` 需要同步扩展。

### 5.2 版本迁移（`1.6.0 → 1.7.0`）

迁移在 `StateManager.ensure_manifest()` 中一次性执行，先完整备份到 `backups/migrate_1.6.0_to_1.7.0/`，然后在**单个事务**中完成：

1. **境界**：收集全部角色 `progression.tier` 的去重值，生成一份 `power_system.json` 草案（按出现顺序暂定 `order`），并在 `manifest.migration_notes` 中标记"需要作者确认境界顺序"；前端首次打开时弹出确认。
2. **地点**：把全部角色的 `location` 和场景的 `location` 去重，生成 `loc_*` 实体（`parent_id = None`），角色 / 场景写入 `location_id`，原字符串保留为 `display_location`。
3. **势力**：把 `world.macro_state.factions` 的每个键值对转换为 `fac_*` 实体（名称 + 描述），`macro_state.factions` 字段改为由仓储派生的只读视图，不再存储。
4. **物品**：`inventory` 保持原样，作为"未实体化的随身杂物"（ADR-V17-02）；不自动生成 `Item`。
5. **身份**：每个角色生成一个默认 `Persona`（真名）；对每段已有 `relationships`，在观察者一侧写入 `acquaintances[target] = 默认面具 + knows_true_identity=true`。
6. **秘密**：每个场景的 `hidden_truth` / `secret_keywords` / `hidden_opportunities` 生成作用域为该场景的 `Fact`（`secrecy=secret`，`known_by=[]`）；已有的 `revealed_phrases` 转换为相应 `Fact.known_by`。场景上的原字段保留，作为作者编辑入口（ADR-V17-04）。
7. **记忆**：每条 `private_memory` 转换为一条 `WorldEvent(kind="legacy_memory", visibility=[该角色])` 加一个记忆指针；`private_memory` 字段清空并在 V2.0 删除。
8. 更新 `manifest.json` 为 `1.7.0`。高于当前版本的存档 / 模板一律拒绝。

迁移必须有专门的测试：用 V1.6 的 3 套内置模板跑迁移，校验结果的 Schema、引用完整性，以及迁移前后所有隔离负向测试仍然通过。

---

## 6. Milestone 17：世界底座实体化

### 6.1 实体 Schema（`backend/app/schemas/entities.py`）

```python
class RealmStage(StrictModel):
    name: NonEmptyStr                       # "三星"

class Realm(StrictModel):
    id: RealmId
    name: NonEmptyStr                       # "斗师"
    order: int = Field(ge=0)                # 越大越强，严格递增
    stages: list[RealmStage] = Field(default_factory=list)   # 可为空：没有星级的体系
    breakthrough_rule: TrimmedStr | None = None              # 破境条件说明（供裁判 / 审批参考）

class PowerSystem(StrictModel):
    name: NonEmptyStr                       # "斗气"
    realms: list[Realm] = Field(min_length=1)
    cross_realm_rule: NonEmptyStr           # 越阶规则说明，例如"通常差一阶即难以匹敌，异火 / 秘法可越阶，代价高"
    # 校验：realm.id 唯一，order 严格递增

class Location(StrictModel):
    id: LocationId
    name: NonEmptyStr
    kind: Literal["continent", "region", "nation", "city", "site", "building", "realm_space"]
    parent_id: LocationId | None = None     # 形成树；校验无环
    description: NonEmptyStr
    controlled_by: FactionId | None = None
    adjacent: dict[LocationId, int] = Field(default_factory=dict)   # 相邻地点 → 路程天数
    danger_level: int = Field(default=0, ge=0, le=5)
    tags: list[NonEmptyStr] = Field(default_factory=list)

class FactionMember(StrictModel):
    character_id: CharacterId
    rank: NonEmptyStr                       # "宗主" / "长老" / "外门弟子"
    public: bool = True                     # False：暗中成员（例如卧底），按 Fact 处理可见性

class Faction(StrictModel):
    id: FactionId
    name: NonEmptyStr
    description: NonEmptyStr
    hq_location_id: LocationId | None = None
    members: list[FactionMember] = Field(default_factory=list)
    strength: FactionStrength               # top_realm_id + size_level(1~5) + 简述
    relations: dict[FactionId, Literal["allied", "friendly", "neutral", "rival", "hostile", "vassal", "suzerain"]] = Field(default_factory=dict)
    agenda: TrimmedStr | None = None        # M21 使用
    tags: list[NonEmptyStr] = Field(default_factory=list)

class Item(StrictModel):
    id: ItemId
    name: NonEmptyStr
    kind: Literal["flame", "technique", "skill", "pill", "artifact", "material", "treasure", "other"]
    grade: TrimmedStr | None = None         # "异火榜第十九" / "地阶低级"
    unique: bool = False                    # True：全世界只有一件，同一时刻只能有一个持有者
    holder_character_id: CharacterId | None = None
    location_id: LocationId | None = None   # 无人持有时所在的地点；二者至多一个非空
    public_description: NonEmptyStr         # 角色可以知道的公开描述
    effects: list[NonEmptyStr] = Field(default_factory=list)
    provenance_event_ids: list[EventId] = Field(default_factory=list)   # M19 起填写
```

### 6.2 角色扩展（`schemas/character.py`，全部为向后兼容的新增字段）

```python
CharacterTier = Literal["protagonist", "major", "minor", "extra"]

class Progression(StrictModel):
    tier: NonEmptyStr                       # 保留：展示名，由 realm 自动同步
    realm_id: RealmId | None = None         # [M17] 引用境界
    stage_index: int | None = None          # [M17] 星级下标
    exp_progress: int = Field(ge=0, le=100)
    bottleneck: Bottleneck

class Character(StrictModel):
    # ... V1.6 既有字段 ...
    tier_level: CharacterTier = "major"     # [M17] 模拟与召回的分级依据
    location_id: LocationId | None = None   # [M17]；`location` 保留为展示名
    faction_ids: list[FactionId] = Field(default_factory=list)   # 派生字段，以 Faction.members 为准，仅用于缓存显示
    item_ids: list[ItemId] = Field(default_factory=list)         # 派生字段，以 Item.holder 为准
```

- **单一事实来源**：成员关系以 `Faction.members` 为准，持有关系以 `Item.holder_character_id` 为准；`Character.faction_ids` / `item_ids` 只是仓储写入时自动同步的缓存，任何服务不得直接修改它们。
- **extra 级角色**可以只有最小字段集（姓名、地点、一句话描述），通过 `MinimalCharacterDraft` 创建，其余字段使用默认值。

### 6.3 `WorldRepository`（`backend/app/core/world_repository.py`）

- 应用启动时由 `StateManager` 加载全部实体，建立以下索引：
  `characters_by_location`、`characters_by_faction`、`characters_by_tier`、`items_by_holder`、`items_by_location`、`location_children`、`location_ancestors`、`faction_by_member`、`entities_by_tag`、`name_to_entity_ids`（用于设定导入去重与关键词召回）。
- `StateManager.commit()` 成功之后，由事务结果驱动 `WorldRepository.apply(writes)` 增量更新；事务回滚时不触碰仓储。
- 读接口全部返回不可变的深拷贝或 frozen 视图，避免服务层就地修改。
- `.cache/index.json` 可以缓存派生索引以加速启动，以 `manifest.revision` 作为失效判断；缓存损坏或缺失时直接重建，不报错。
- **性能预算**（以 M17 压测数据为基准：300 角色 / 60 地点 / 20 势力 / 200 物品 / 1000 场景）：冷启动加载 ≤ 3 秒；单次 `next_turn` 中非 LLM 的开销 ≤ 200ms；单个角色的上下文装配 ≤ 50ms。

### 6.4 API

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| GET / PUT | `/api/power_system` | 读取 / 整体替换境界体系（替换时校验所有角色的 `realm_id` 仍然有效） |
| GET / POST | `/api/locations` | 列表（支持 `parent_id` / `q` 过滤）/ 新建 |
| GET / PATCH / DELETE | `/api/locations/{id}` | 删除前必须指定子地点、角色、物品的迁移目标 |
| GET / POST / GET / PATCH / DELETE | `/api/factions`、`/api/factions/{id}` | 势力 CRUD，成员增删通过 PATCH |
| GET / POST / GET / PATCH / DELETE | `/api/items`、`/api/items/{id}` | 物品 CRUD；手动易主需要二次确认并写入时光机 |
| GET | `/api/characters?tier=&location_id=&faction_id=&q=&cursor=` | **分页**角色列表（取代一次性返回全量） |

所有写接口都必须经过秘密安检（实体的公开描述字段不得包含 secret Fact 的关键词），并提交时光机。

### 6.5 前端（M17 只做基础能力，完整工作台在 M24）

- 左侧角色池改为**分组 + 虚拟滚动 + 搜索**（按分级 / 势力 / 地点分组）。
- 新增"世界设定"抽屉中的四个 Tab：境界体系、地点树、势力、物品，均为基础表单 CRUD。
- X 光抽屉中，角色的境界、地点、势力、物品改为下拉引用实体。

### 6.6 压测数据生成脚本

`backend/scripts/gen_stress_world.py`：确定性（固定随机种子）生成符合 Schema 的大规模合成存档，只供压测和性能回归使用，**不调用 LLM，不进入内置模板**。M17 的验收以这份数据为基准测量 §6.3 的性能预算。

---

## 7. Milestone 18：事实账本与身份面具

### 7.1 `Fact`（`schemas/knowledge.py`）

```python
Secrecy = Literal["secret", "restricted", "public"]

class Fact(StrictModel):
    id: FactId
    content: NonEmptyStr                    # "药老的灵魂寄居在萧炎的戒指中"
    subject_ids: list[EntityId] = Field(min_length=1)   # 涉及的角色 / 物品 / 势力 / 地点，用于作用域与召回
    secrecy: Secrecy
    known_by: list[CharacterId] = Field(default_factory=list)
    known_by_factions: list[FactionId] = Field(default_factory=list)   # 势力内部常识
    scope_scene_id: SceneId | None = None   # 由场景 hidden_truth 迁移而来时填写
    keywords: list[NonEmptyStr] = Field(default_factory=list)   # 仅用于输出安检，绝不注入角色 Prompt
    critical: bool = False                  # True：无论作用域如何，始终作为全局禁词（ADR-V17-03）
    origin_event_ids: list[EventId] = Field(default_factory=list)
    revealed_event_ids: list[EventId] = Field(default_factory=list)
```

**可见性规则**（`KnowledgeService.knows(observer, fact)`）：
`secrecy == "public"`，或 `observer ∈ known_by`，或 `observer` 是 `known_by_factions` 中任一势力的成员（暗中成员同样算），满足任一条件即可见。

### 7.2 秘密生命周期

```mermaid
stateDiagram-v2
  [*] --> secret: 建场 / 作者创建 / 模拟产出
  secret --> restricted: 天道揭示 / 结算复盘 / 角色告知（追加 known_by）
  restricted --> restricted: 更多人知晓
  restricted --> public: 公开化提案经作者审批
  secret --> public: 公开化提案经作者审批
```

- **知晓扩散**（向 `known_by` 加人）：天道 `inject` 时显式勾选，或者结算复盘时由裁判提出"谁在本场得知了哪条事实"，作者在结算弹窗中审批。
- **公开化**（改为 `public`）：只能通过提案审批；公开化之后，该事实不再作为任何人的禁词，旧场景中的相关描述可以自然出现在日常和成文中。
- V1.6 的 `revealed_phrases` 机制改为由 `Fact.known_by` 推导，API 保持兼容。

### 7.3 `Persona` 与相识关系

```python
class Persona(StrictModel):
    id: PersonaId
    display_name: NonEmptyStr               # "岩枭"
    appearance: TrimmedStr | None = None    # 黑袍、斗篷等外观识别特征
    cover_story: TrimmedStr | None = None   # 对外的身份说法
    is_true_identity: bool = False          # 每个角色恰好一个 True

class Acquaintance(StrictModel):
    persona_id: PersonaId                   # 观察者"以为"对方是谁
    knows_true_identity: bool               # 是否知道对方的真实身份

class Character(StrictModel):
    # ...
    personas: list[Persona] = Field(min_length=1)
    acquaintances: dict[CharacterId, Acquaintance] = Field(default_factory=dict)
```

- **场景参与方式**：`Scene.participant_options: dict[CharacterId, ParticipantOption]`，其中 `ParticipantOption = {persona_id, hidden_presence: bool, aware_character_ids: list[CharacterId]}`。
  - `persona_id`：本场以哪个面具出现；同场的其他角色会自动"认识"这个面具（如果此前不认识）。
  - `hidden_presence = True`（例如藏在戒指里的灵魂）：除 `aware_character_ids` 之外，其他角色看不到此人存在；该角色的行动事件默认 `visible_to = aware_character_ids + [自己]`。选角模型同样只能看到他对 aware 角色的存在。
- **姓名解析**：`ContextBuilder._resolve_names()` 改为 `KnowledgeService.names_for(observer)`，只返回观察者认识的人及其以为的名字；**彻底删除"全体真名表"的注入**。
- **身份识破**：属于一条 Fact（"岩枭就是萧炎"），走 §7.2 的知晓扩散流程，确认后同步更新 `acquaintances[...].knows_true_identity`。

### 7.4 观察者安检（取代全局黑名单）

为角色 A 生成或校验任何文本时，禁词集合 = 以下各项的并集：

1. 本场景作用域的 secret Fact 中，A 不知道的那些的 `keywords` + `content` 子句；
2. `subject_ids` 与"本场相关实体"（在场角色、所在地点及其祖先、在场角色持有的物品、所属势力）有交集，且 A 不知道的 Fact 的 `keywords`；
3. 全部 `critical = True` 且 A 不知道的 Fact 的 `keywords`；
4. A 不认识或不知道真实身份的角色的真名（防止化名穿帮）；
5. 本场以及 A 参与过的场景中，他人的 `private_thought`（沿用现有规则）。

跨场景路径（日常、模拟写回、成文）使用同样的计算方式，"本场相关实体"替换为"该次生成涉及的实体"。复杂度只和相关实体有关，与历史总量无关。

### 7.5 API

- `GET/POST /api/facts`、`GET/PATCH/DELETE /api/facts/{id}`（作者视角，可以看到全部内容）。
- `POST /api/facts/{id}/reveal`：`{character_ids, faction_ids, event_id?}` 追加知晓人。
- `POST /api/facts/{id}/publicize`：生成公开化提案（M21 之前直接二次确认后执行）。
- `GET /api/characters/{id}/knowledge`：该角色视角的已知事实与相识列表（用于 X 光抽屉"他知道什么"面板）。

---

## 8. Milestone 19：全局事件库与记忆召回

### 8.1 `WorldEvent`（`schemas/events.py`）

```python
class WorldEvent(StrictModel):
    id: EventId
    day: int = Field(ge=1)
    kind: Literal["scene_summary", "scene_beat", "daily", "sim_step", "divine", "breakthrough", "death", "item_transfer", "faction_change", "legacy_memory", "commitment"]
    summary: NonEmptyStr                    # 客观描述（天道视角）
    location_id: LocationId | None = None
    participant_ids: list[CharacterId] = Field(default_factory=list)
    entity_tags: list[EntityId] = Field(default_factory=list)   # 涉及的物品 / 势力 / 地点 / 事实
    importance: int = Field(ge=1, le=5)
    visible_to: list[CharacterId] | None = None   # None = 公开；[] = 无人可见；子集 = 仅这些人可见
    fact_ids: list[FactId] = Field(default_factory=list)
    source_scene_id: SceneId | None = None
    arc_id: ArcId | None = None             # M23 起填写
```

- **存储**：`events/chunk_NNNNNN.json`，每块最多 200 条；新事件写入最新一块（整块原子覆盖），写满后新开一块。旧块只读，因此 git diff 仍然很小。
- **写入时机**：场景结算时，由结算服务把本场浓缩为 1 条 `scene_summary` + 至多 5 条 `scene_beat`；破境、死亡、易主、势力变动、日常、模拟步骤都各自写入对应 kind 的事件。
- **事件索引**由 `WorldRepository` 在内存中维护：`events_by_participant`、`events_by_entity`、`events_by_location`、`events_by_day`。

### 8.2 角色记忆 = 指针 + 主观解读

```python
class MemoryRef(StrictModel):
    event_id: EventId
    note: NonEmptyStr                       # 角色视角的主观记忆（同一事件，萧炎与对手的记忆截然不同）
    importance: int = Field(ge=1, le=5)     # 主观重要度，可以与事件客观重要度不同
    pinned: bool = False                    # 钉住：永远进入上下文

class Character(StrictModel):
    # ...
    memories: list[MemoryRef] = Field(default_factory=list)
    core_commitments: list[NonEmptyStr] = Field(default_factory=list, max_length=5)  # "三年之后上云岚宗"等，永远进入上下文
```

- 结算复盘（`reflect`）的输出从 `memory_summary` 改为 `memory_note + importance`，由服务端生成对应的 `MemoryRef`；importance 为 5 的自动钉住，作者可以在 X 光抽屉中手动钉住或取消。
- 写入角色记忆的 `note` 必须通过该角色的观察者安检（§7.4）。

### 8.3 四路召回（`MemoryService.recall(character, scene_context, budget)`）

| 来源 | 规则 | 默认额度 |
| :--- | :--- | :--- |
| ① 钉住记忆 + 核心承诺 | `pinned = True` 与 `core_commitments` | 全量（钉住记忆最多 12 条，超过时作者需要取消一部分） |
| ② 实体触发召回 | 本场相关实体（同 §7.4）→ 倒排索引 → 角色可见的事件 → 有 `MemoryRef` 的优先，按 `importance × 时间衰减` 排序 | top 10 |
| ③ 近期记忆 | 按时间倒序的最近记忆 | 最近 6 条 |
| ④ 分层摘要 | 该角色的阶段摘要 → 所在弧线摘要 → 卷摘要（只取角色视角的版本） | 每层最新 1~2 条 |

- 四路结果去重后，按"①→④→②→③"的顺序装配。
- **分层摘要**：每当某角色未被摘要覆盖的记忆超过 30 条，由快模型把最旧的 20 条压缩为一条角色视角的阶段摘要（`summaries/sum_*.json`，`scope = character`）；每条弧线 / 每一卷结束时生成天道视角摘要和各主要角色的视角摘要。摘要节点本身也作为事件写入，可以被召回。被摘要覆盖的 `MemoryRef` 不删除，只是不再参与近期召回。

### 8.4 上下文预算器与缓存顺序

- 配置项 `CHARACTER_CONTEXT_BUDGET`（默认 12000 token，中文按约 1 字 ≈ 1 token 估算，不引入分词依赖），按比例分配：系统设定 15% / 记忆召回 30% / 本场历史 40% / 动态状态 15%；某一部分没用完的额度会依次让给本场历史和召回。
- **本场历史过长时**：早期轮次由快模型折叠为"本场前情"（场景内摘要），只保留最近 N 轮原文；折叠结果按观察者分别生成，或只基于公开事件生成。
- **缓存顺序**：System（角色内核 + 世界常识摘要）→ User[0]（召回记忆 + 场景介绍，场景开始时算定，场内不变；只在 M13 改局 / 进退场时重算）→ User[1]（本场历史，逐轮追加）→ User[2]（动态状态）。
- **世界常识注入角色**：`world_rules` 的"角色可知摘要版本"（作者在世界设定中维护，或者由快模型生成后经作者确认）进入角色 System，修复 V1.6 角色不知道世界常识的问题。

---

## 9. Milestone 20：规则护栏与裁判增强

### 9.1 确定性境界比较提示

`RulesService.power_brief(scene)` 为在场角色两两（最多取影响最大的 6 对）生成提示，作为裁判 Prompt 的动态部分注入：

```text
【战力参考（由规则计算，非剧情事实）】
- 萧炎（斗师·三星）对 某长老（大斗师·一星）：低 1 阶；萧炎持有「青莲地心火」（异火），按越阶规则可以一搏，但代价高。
```

规则来源为 `PowerSystem.cross_realm_rule`、`Item.kind / grade / effects`；这段提示只提供给裁判和天道，不进入角色上下文（角色只知道自己能感知到的对方的大致境界，可以作为后续的可见性规则扩展）。

### 9.2 `state_diff` 硬校验（纯代码）

裁判输出的 `RefereeStateDiff` 扩展了实体级字段（`item_transfers`、`location_moves`、`realm_changes`、`deaths`），提交前由 `RulesService.validate(diff, scene)` 校验：

| 规则 | 示例 |
| :--- | :--- |
| 只能使用、转移持有中的物品 | 不能用别人戒指里的丹药 |
| `unique` 物品同一时刻只能有一个持有者 | 青莲地心火不能同时在两人身上 |
| 已死亡的角色不能行动或被选为行动者 | — |
| 单场境界变化最多 `MAX_STAGE_GAIN_PER_SCENE`（默认 1 星），跨阶突破必须生成破境提案 | 不能一场战斗从斗者升到斗王 |
| 地点移动只能去存在的地点 | — |
| 死亡与易主一律生成提案，作者审批后才落盘 | — |

校验不通过时，把错误信息附在请求中让裁判重试（复用现有的最多 2 次重试）；仍然失败则丢弃非法部分，保留叙事结果，并在前端标记"规则冲突已拦截"。

### 9.3 可选掷骰

天道在注入或单轮推演时可以开启"命运骰"：由代码掷出 `大成功 / 成功 / 勉强 / 失败 / 大失败`，结合境界差距调整概率，结果作为硬约束交给裁判描写。掷骰结果和随机种子都写入事件，保证撤回和重骰行为可预期。

---

## 10. Milestone 21：分级世界模拟

### 10.1 LOD 分级

| 层级 | 对象 | 快进时的推演方式 |
| :--- | :--- | :--- |
| L0 | 舞台上的角色 | 不参与快进（快进要求没有进行中的场景，见 §11） |
| L1 | `protagonist` / `major` | 推进议程：每次调用批量处理至多 `SIM_BATCH_SIZE = 6` 人 |
| L2 | 势力 | 势力意志：每次调用批量处理至多 `SIM_FACTION_BATCH_SIZE = 4` 个势力，推进势力议程 |
| L3 | `minor`（及预算降级的 L1） | 不单独调用；由所属势力或同地点 L1 的模拟结果附带描述，无则生成确定性生活描述 |
| L4 | `extra` / 路人 | 不预先存在；开场时按地点和势力模板按需生成，多次出场后可以晋升为 `minor` / `major` |

### 10.2 议程

```python
class AgendaStep(StrictModel):
    description: NonEmptyStr
    status: Literal["pending", "in_progress", "done", "failed", "abandoned"] = "pending"

class Agenda(StrictModel):
    long_term_goal: NonEmptyStr             # 来自 core_obsession 与当前目标
    current_plan: list[AgendaStep] = Field(default_factory=list, max_length=5)
    location_intent_id: LocationId | None = None   # 打算前往的地点
    travel_days_progress: int = Field(default=0, ge=0)
```

`Character.agenda`（L1）和 `Faction.agenda`（L2）都使用这个结构（兼容读取 V1.7 遗留字符串形式）。议程本身属于“天道视角”数据，不直接注入其他角色。

### 10.3 快进流水线（`WorldSimService.timeskip(days)`）

1. **确定性阶段（零 LLM）**：推进时钟；传闻过期清理；轻伤（轻伤/微伤/擦伤/疲惫，`days >= 3`）恢复为健康（绝不复活死者、不自动治愈重伤/濒死）；经验累加与瓶颈锁定；约定倒计时检查（M23）；按 `Location.adjacent` 最短路程天数推进 `location_intent_id` 的移动并写 `sim_step` 事件。
2. **势力意志（L2）**：按实力规模排序批量调用 `sim_faction_batch.j2`（`FAST_MODEL`），产出势力议程更新、`minor` 附带简述、`sim_step` 事件与高影响提案（`faction_relation`、`faction_membership`）；传闻必须经公开传闻安检，不通过则丢弃。
3. **角色议程（L1）**：按显式纳入 > `protagonist` > `major` > 近期活跃度排序批量调用 `sim_character_batch.j2`（`FAST_MODEL`），产出日常简报、议程推进、`sim_step` / `daily` 事件、主观记忆与高影响提案（`death`、`item_transfer`、`breakthrough`、`publicize_fact`、`evolution`）。
4. **冲突检测（零 LLM）**：同一 `location_id` 的多位 L1 相交（`co_location`）；争夺同一 `unique` 物品（`unique_item_contest`）；敌对势力成员同地相遇或进入敌对控制区（`hostile_factions`）；约定到期（`commitment_due`）→ 生成**冲突钩子**（`ConflictHook`，预填参与者、地点、初始冲突、建议的隐藏真相）。
5. **写回**：低影响的结果（日常、位置变化、议程推进）直接落盘；高影响的结果全部进入 `proposals/`；写入任何角色的记忆、认知或对其可见的事件之前，按目标角色做**观察者二次安检**（ADR-V17-05）：未通过的条目一律丢弃，在 `filtered_warnings` 脱敏提示，若定位到未公开 `Fact` 则生成 `publicize_fact` 提案。

### 10.4 预算与降级

- 冲突检测为纯确定性（0 次 LLM），预估 LLM 调用数 = `ceil(L2 数 / SIM_FACTION_BATCH_SIZE) + ceil(L1 数 / SIM_BATCH_SIZE)`；超出 `TIMESKIP_MAX_CALLS`（默认 24）时，按优先级裁剪：先把排名靠后的 L1 角色降为 L3 处理，若仍超预算再将 L2 势力合并为不超过预算的批次。
- 若配置 `TIMESKIP_MAX_COST_USD` 且执行期间达到成本上限，跳过剩余非必需批次并记录降级。
- 前端快进弹窗在执行前通过 `POST /api/world/sim/preview` 展示预估调用数和降级名单，作者可以手动调整本次参与模拟的角色。
- 全部调用都记入 usage 账本，`operation = "timeskip_sim"`。

### 10.5 提案队列与 API 契约

- `Proposal`（存盘于 `proposals/prop_*.json`）：`{id, kind, title, summary, reason, payload, source, source_event_id, source_scene_id, status: pending/accepted/rejected, created_day, resolved_day, resolution_note}`；`kind` 包括 `death`、`item_transfer`、`breakthrough`、`faction_relation`、`faction_membership`、`publicize_fact`、`evolution`。
- `SettleService` 生成的蜕变/破境/公开化建议同步写入 `proposals/`，旧 `SettlePayload` 字段与旧接口保留向后兼容。
- 模板导出仅在 `include_history=true` 时包含 `pending` 提案，**已处理（`accepted`/`rejected`）提案不进入模板包**。
- **M21 REST API**：
  - `POST /api/world/sim/preview`：零 LLM 预估 LOD 分级、批次、降级名单与可用预算；
  - `POST /api/world/sim/timeskip`：执行 5 阶段分级世界模拟（存在 `ACTIVE` 场景时返回 409）；`POST /api/world/timeskip` 保留 `mode="legacy" | "sim"` 兼容；
  - `GET /api/proposals`、`GET /api/proposals/{id}`、`POST /api/proposals/{id}/resolve`、`DELETE /api/proposals/{id}`：统一提案队列查询、采纳/驳回与清理；
  - `POST /api/characters/extras/spawn`、`POST /api/characters/{id}/promote`：L4 群演按需生成与晋升。

---

## 11. Milestone 22：多舞台并行

### 11.1 场景状态机与时钟对齐

- `Scene.status` 扩展为 `Literal["ACTIVE", "SUSPENDED", "SETTLED"]`；新增可选字段 `start_day: int | None`（开台时写入 `world.clock.current_day`）与 `end_day: int | None`（结算时写入 `max(world.clock.current_day, start_day or 1)`）。
- 校验规则：只有 `SETTLED` 场景可以携带 `end_day`，且 `end_day >= start_day`；状态迁移仅允许 `ACTIVE ↔ SUSPENDED` 与 `(ACTIVE | SUSPENDED) → SETTLED`。
- **角色占用约束**：同一角色同一时刻最多出现在一个 `ACTIVE | SUSPENDED` 场景的 `participants` 中；`create_scene`、`patch_scene`（拉入新角色）与 `StateManager.commit()` 共同守卫，冲突返回 `409 Conflict`。
- **挂起冻结与快进前置**：
  - 世界模拟快进（`WorldSimService`）要求无 `ACTIVE` 场景（允许存在 `SUSPENDED` 场景，否则返回 `409`）；`TimeskipPreviewResponse` 附带 `suspended_scene_ids`。
  - `SUSPENDED` 场景的参与者归入 `l0_character_ids`，在快进期间完全冻结（跳过确定性经验增长、轻伤恢复、位移、L1/L3 模拟与冲突检测），场景自身的 `ticking_clocks` 保持挂起前状态冻结（包括旧版 `DailyService`）。
  - 模板激活（`TemplateService.activate`）与重置世界（`POST /api/world/reset`）同样拒绝存在 `ACTIVE | SUSPENDED` 场景；删除角色禁止删除仍在 `ACTIVE | SUSPENDED` 场景中的角色。

### 11.2 按场景加锁与固定锁顺序

- 全局写锁拆分为按场景细粒度锁与世界级锁（`SceneLocks`）：
  - **Level 1**：`scene_lock(scene_id)`（同时涉及多场景时必须通过 `scene_locks(scene_ids)` 按 `scene_id` 升序加锁）。
  - **Level 2**：`world_lock()`（`write_lock()` 保留为 `world_lock()` 别名）。
- 运行时按协程任务（`asyncio.current_task()`）追踪持锁栈：若持有 `world_lock` 时请求 `scene_lock`，或逆序/重复请求 `scene_lock` / `world_lock`，立即抛出 `RuntimeError` 防死锁。
- `next_turn` / `regenerate_turn` / `settle` 在 LLM 调用期间**仅持有本场景的 `scene_lock(scene_id)`**，不同场景可真正并行推演；仅在落盘提交阶段短暂获取 `world_lock()`。
- `UsageTracker` 通过 `contextvars` + `scene_id` 精确隔离并发舞台的遥测归属，避免双舞台并行记账串台。

### 11.3 跨场景即时生效与提交期重校验

- **即时生效**：A 场景提交后的角色、物品、传闻与事件块立即增量刷新 `WorldRepository`，B 场景下一轮或后续审批立即可读最新状态。
- **提交期重校验**：在途 `next_turn` / `regenerate_turn` 进入 `world_lock()` 提交阶段时，基于最新 `WorldRepository` 与最新世界/角色状态（对于 `next_turn` 重读参与者；对于 `regenerate_turn` 保留轮前快照并同步外部 `item_ids / faction_ids / alive` 变更）对原始 `raw_diff` 重跑 `RulesService.validate_state_diff()`；若发现跨场景并发冲突（如 `unique` 物品已被他场移走），自动剥离非法部分、合并写入 `rule_warnings`（`"规则冲突已拦截：..."`）并继续安全提交，绝不破坏世界一致性。
- `world` 合并策略：在 `world_lock()` 内读取最新 `world` 后仅合并本轮新产生的 `public_rumors`（或重骰移除的 `added_rumor_ids`），避免覆盖并发场景写入的传闻。

### 11.4 M22 REST API

- `POST /api/scenes/{scene_id}/suspend`：将 `ACTIVE` 场景挂起为 `SUSPENDED`（非 `ACTIVE` 返回 409）。
- `POST /api/scenes/{scene_id}/resume`：将 `SUSPENDED` 场景恢复为 `ACTIVE`（非 `SUSPENDED` 返回 409）。
- `POST /api/scenes/{scene_id}/settle`：支持直接结算 `ACTIVE` 或 `SUSPENDED` 场景。

### 11.5 前端多舞台工作台

- 微观舞台顶部升级为**多场景 Tab 栏**，展示全部 `ACTIVE` / `SUSPENDED` 场景及当前查看的 `SETTLED` 场景，支持一键新开舞台与 Tab 间无损切换。
- 前端运行时状态按 `scene_id` 隔离（`sceneStates: Record<string, SceneRuntimeState>`），每个 Tab 拥有独立的 `isGenerating`、`isAutoPlaying`、流式草稿、排队天道事件、`forcedNextActorId`、`useFateDice` 与错误态；切换 Tab 不中断其他 Tab 的自动播放或流式推演。
- 「安全暂停」「天道注入」「指定发言」「撤回/重骰」「挂起/恢复」仅作用于当前选中 Tab，并严格遵守等待本场 `turn_done` 落盘后再执行排队注入的规则。
- 开台弹窗与改局弹窗标注已被其他 `ACTIVE | SUSPENDED` 场景占用的角色并禁止重选。

---

## 12. Milestone 23：叙事层

### 12.1 数据布局与 Schema 契约

- 存储路径（纳入 `StateManager` 事务、故事 Git 与模板包）：
  - `narrative/volumes.json`：`VolumeLibrary`（包含全部 `Volume` 及嵌套 `Arc`）；
  - `narrative/commitments/cmt_*.json`：世界级约定 / 倒计时（每条独立文件，原子写删）；
  - `narrative/threads/thr_*.json`：伏笔追踪（每条独立文件，原子写删）。
- `backend/app/schemas/narrative.py` 核心模型：

```python
ArcStatus = Literal["planned", "active", "closed"]
CommitmentStatus = Literal["pending", "fulfilled", "broken", "expired"]
ThreadStatus = Literal["planted", "hinted", "paid_off", "dropped"]

class Arc(StrictModel):
    id: ArcId
    title: NonEmptyStr
    status: ArcStatus = "planned"
    synopsis: TrimmedStr | None = None
    scene_ids: list[SceneId] = Field(default_factory=list)
    summary_id: SummaryId | None = None

class Volume(StrictModel):
    id: VolumeId
    title: NonEmptyStr
    synopsis: TrimmedStr | None = None
    arcs: list[Arc] = Field(default_factory=list)
    summary_id: SummaryId | None = None

class VolumeLibrary(StrictModel):
    volumes: list[Volume] = Field(default_factory=list)

class Commitment(StrictModel):              # 世界级约定 / 倒计时
    id: CommitmentId
    title: NonEmptyStr
    party_ids: list[CharacterId | FactionId] = Field(min_length=1)
    deadline_day: int = Field(ge=1)
    warn_days_before: int = Field(default=7, ge=0, le=365)
    stakes: NonEmptyStr
    location_id: LocationId | None = None
    secrecy_fact_id: FactId | None = None   # 约定本身若是秘密，可见性按 Fact 处理
    status: CommitmentStatus = "pending"
    warned_pre_due: bool = False
    created_day: int = Field(default=1, ge=1)

class Thread(StrictModel):                  # 伏笔
    id: ThreadId
    title: NonEmptyStr
    description: TrimmedStr | None = None
    planted_event_id: EventId
    hint_event_ids: list[EventId] = Field(default_factory=list)
    payoff_event_id: EventId | None = None
    arc_id: ArcId | None = None
    secrecy_fact_id: FactId | None = None
    status: ThreadStatus = "planted"
```

- 关联 Schema 增量扩展（均带向后兼容默认值）：
  - `Scene.arc_id: ArcId | None = None`（开台时绑定，支持 `CreateSceneRequest` 与 `ScenePatch` 调整）；
  - `ChapterMeta.arc_id: ArcId | None = None`（作家室按弧线成书或所选场景均属同一弧线时自动记录）；
  - `SummaryNode` 新增 `arc_id: ArcId | None = None`、`volume_id: VolumeId | None = None`；
  - `ConflictHook` 新增 `related_commitment_id: CommitmentId | None = None`、`arc_id: ArcId | None = None`；
  - `AftermathSummaryOutput` 与 `SettlePayload` 新增 `thread_suggestions: list[ThreadSuggestion]`（`action = plant | hint | payoff`）。

### 12.2 业务流与隔离规则

- **开台与结算弧线联动**：开台传入 `arc_id` 时，在同一事务将 `scene_id` 写入 `arc.scene_ids`（`planned` 自动推进为 `active`）。结算时若 `scene.arc_id` 非空，本场 `scene_summary` / `scene_beat` 事件自动携带 `arc_id`，并自动更新或生成该弧线的 `SummaryNode(scope="arc", arc_id=scene.arc_id)` 与对应 `summary` 事件、回写 `arc.summary_id`。
- **世界级约定触发**：快进确定性阶段扫描全部 `pending` 约定：
  - `end_day >= deadline_day`：生成 `priority=5` 的 `ConflictHook(kind="commitment_due", related_commitment_id=...)`；若 `end_day > deadline_day` 自动标为 `expired`，若 `end_day == deadline_day` 保持 `pending` 供开台履约。
  - `deadline_day - warn_days_before <= end_day < deadline_day` 且 `not warned_pre_due`：生成 `priority=4` 的提前预警钩子并置 `warned_pre_due = True`。
  - 绑定了 `secrecy_fact_id` 且非 `public` 的约定，细节仅写入 `suggested_hidden_truth`，不得写入公开 `initial_conflict`；无 `secrecy_fact_id` 的约定在写入时通过秘密安检。
- **伏笔追踪与结算审批**：结算复盘（`aftermath_summary`）提示未完结伏笔并产出 `thread_suggestions`，经前端审批后调用接口落盘（`planted → hinted → paid_off / dropped`）。
- **记忆召回补全**：`MemoryService.recall()` 第 ④ 路按 `scene.arc_id` 与所属卷补充 `arc` / `volume` 摘要，且必须通过观察者安检。
- **按弧线成书与限知 POV 安检**：`WriterRenderRequest` 支持 `arc_id`（可省略 `scene_ids` 自动汇总该弧线全部已结算场景）、`payoff_thread_ids`（提示适合在本章回收的伏笔）与 `use_arc_summary`（引入弧线摘要衔接上下文）。当 POV 为具体角色时，系统对弧线摘要、跨章前文与每个选中回收的伏笔（含其 `secrecy_fact_id` 与标题/描述）执行观察者安检，未授权秘密一律 422 拦截。

### 12.3 M23 REST API

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| GET | `/api/narrative` | 获取全部卷/弧线、世界级约定与伏笔概览 |
| POST / PATCH / DELETE | `/api/narrative/volumes`、`/volumes/{id}` | 卷 CRUD |
| POST / PATCH / DELETE | `/api/narrative/volumes/{id}/arcs`、`/arcs/{arc_id}` | 弧线 CRUD 与场景绑定 |
| POST | `/api/narrative/arcs/{arc_id}/summarize`、`/volumes/{id}/summarize` | 生成或刷新弧线 / 卷摘要 |
| POST / PATCH / DELETE | `/api/narrative/commitments`、`/commitments/{id}` | 世界级约定 CRUD 与状态流转 |
| POST / PATCH / DELETE | `/api/narrative/threads`、`/threads/{id}` | 伏笔 CRUD 与状态流转 |
| POST | `/api/narrative/threads/apply-suggestion` | 采纳结算伏笔建议（埋设/推进/回收） |

---

## 13. Milestone 24：大世界工作台与设定导入

### 13.1 工作台聚合查询与图谱契约

- **实体浏览器与全局检索**（`GET /api/workbench/search?q=&kinds=&limit=` + `GET /api/workbench/references/{kind}/{entity_id}`）：
  - 基于 `WorldRepository` 内存检索角色 / 地点 / 势力 / 物品 / 事实 / 事件，返回匹配列表、摘要与引用关系；
  - 双向引用计算涵盖：所在地点、持有物品、所属势力与职位、知晓/涉及事实、参与场景与关联事件、所在卷/弧线。
- **三类可视化视图契约**（零重型前端图谱依赖，后端直接返回轻量结构化节点与边）：
  - **地点树 / 舆图**（`GET /api/workbench/locations/map`）：地点树父子关系、控制势力、危险度、相邻路程天数、各节点驻留角色与无主物品分布。
  - **势力格局图**（`GET /api/workbench/factions/graph`）：势力节点（规模 `size_level`、成员数、最高境界、总部地点）与外交关系边（`allied / friendly / neutral / rival / hostile / vassal / suzerain`）。
  - **人物关系图谱**（由 V1.6 M16 移入，`GET /api/workbench/relations/graph?faction_id=&location_id=&arc_id=&tier=&q=&limit=80`）：支持按势力 / 弧线 / 地点 / 分级 / 关键词筛选子图，避免 300 节点全量铺满；节点返回色标/印章/头像/境界/所在地点，边返回信任度/印象/是否识破真身。
- **钩子与提案收件箱**（`GET /api/workbench/inbox` + `POST /api/proposals/batch-resolve`）：
  - 收件箱聚合全部 `pending` 提案与时间轴冲突钩子（按优先级与天数排序）；
  - 提案支持逐条与批量审批（`batch-resolve` 返回 `resolved / failed` 明细）。

### 13.2 AI 设定批量导入契约（`ImportService`）

- **配置预算**：`IMPORT_MAX_CALLS`（默认 12）、`IMPORT_CHUNK_CHARS`（默认 4000）。
- **分块抽取（只读无副作用）**（`POST /api/workbench/import/extract`）：
  1. 按自然段/句边界将长文本切分为每块 ≤ `chunk_size` 字符的文本块，支持传入 `start_chunk_index`、`max_calls` 与已有 `existing_draft` 实现**中断与续跑**；记账 `operation="import_extract"`。
  2. 每块调用 `assist_import.j2`（`FAST_MODEL`）抽取地点、势力、物品、角色、秘密事实草稿。
  3. **去重合并**：基于 `WorldRepository.name_to_entity_ids` 归一化匹配既有实体（标记 `action="reuse_existing"` 并映射为现有实体 ID，绝不重复创建）；跨分块同名新实体合并描述、标签、能力、效果与成员，生成统一临时/稳定 `id`。
  4. **引用解析**：把名称引用（如 `"云岚宗"`、角色名、地点名、境界名）自动解析为对应既有或草稿 ID（`parent_id`、`controlled_by`、`hq_location_id`、`members`、`relations`、`holder_character_id`、`location_id`、`realm_id`、`relationships`、`subject_ids`、`known_by`），未匹配名称写入 `warnings`。
  5. **秘密路由**：所有抽取出的秘密设定统一落为 `secrecy="secret"` 的 `Fact` 草稿，`known_by` 默认为空或按文本明确知晓人匹配，提交前由作者审阅。
- **单事务落盘**（`POST /api/workbench/import/commit`）：
  - 接收作者勾选与修改后的草稿清单，过滤未勾选项与缺失引用的关系；
  - 对全部公开字段执行秘密安检（含本次新导入的 secret Facts 关键词与分句）；
  - 通过单次 `StateManager.commit()` 原子写入全部新增实体，并立即 `HistoryService.commit("bulk_import", ...)`，确保可在时光机**一键整体撤销**。

---

## 14. Milestone 25：量级验收

1. **原创大世界内置剧本**（D-4）：`backend/scripts/build_grand_martial_fixture.py` 生成《焚天炎域录》（`backend/fixtures/grand_martial` 与 `backend/fixtures/grand_martial_template.json`）：
   - 10 阶境界（淬体境 → 炎帝境，每境 9 阶，共 90 小阶）；
   - 42 个层级化地域（1 大陆 + 4 大域 + 7 城池 + 30 据点/遗址，含控制势力与相邻路程天数）；
   - 12 个宗门/势力（含驻地、成员职位、外交网络与势力议程）；
   - 60 名角色（2 名 `protagonist`、12 名 `major`、30 名 `minor`、16 名 `extra`，含 2 组非公开化名面具与 `acquaintances`）；
   - 30 件关键物品（含多枚 `unique=true` 异火与宗门信物）；
   - 22 条严格隔离的初始秘密/受限 Fact（含 6 条 `critical` 事实）；
   - 1 卷 3 弧线开局（`narrative/volumes.json`）、3 项世界级约定（含三年演武之约）、3 条初期伏笔与 3 条初始事件；
   - 由 `TemplateService` 自动发现并设为只读内置模板，激活后可直接通过 `audit_consistency.py`（0 硬错误）。
2. **规模压测与热点优化**（`backend/scripts/gen_stress_world.py --events 20000 --benchmark`）：
   - 测试规模：300 角色 / 60 地点 / 20 势力 / 200 物品 / 1000 场景 / 20,000 事件（100 块 × 200 条）。
   - 优化过程：初测发现全冷/未命中缓存的四路召回在 ② 步对全部 3,136 条相关事件重复调用 `assert_observer_text_safe`（及 `security_spec_for`）导致 `context_build_ms=3539.44ms`；重构为 `ObserverSecuritySpec` 预计算、惰性回退兼容分支、排序后再对 Top-K 做安检截断，以及内部只读 `WorldRepository.events_for_entities(..., copy=False)`，召回与拼装耗时降至 **11.3ms**（提速约 313 倍）。
   - **最终实测指标**（均满足 §6.3 预算）：
     - `WorldRepository` 冷启动：`0.4904s`（预算 `<= 3.0s`）
     - 单角色记忆召回 + 上下文拼装：`11.30ms`（预算 `<= 50.0ms`）
     - 单轮 `StageService.next_turn` 非 LLM 开销：`108.34ms`（预算 `<= 200.0ms`）
3. **一致性审计脚本** `backend/scripts/audit_consistency.py`：
   - 离线全盘审计 6 类硬约束：引用完整性、`unique` 物品唯一持有与命名冲突、死者后续行动（`ACTIVE` 参与者 / 死后轮次 / 死后世界事件）、单场境界跳变超限、化名真名泄露至未识破者、秘密/受限 Fact 泄露至公开面或未授权角色。
   - 注入 6 类故障均可 100% 检出；内置剧本与长线试玩归档均通过审计（`hard_errors=0`）。
4. **长线试玩**（`backend/scripts/playtest_volume.py`）：
   - 从 `grand_martial` 复制至临时沙盒执行一整卷推演（零真实 LLM 调用，`backend/data/` 零改动）：
   - 实测结果：`scenes_settled=50`（跨卷 3 条弧线 18+17+15 场）、`timeskips=21`（`final_day=106`，触发 `commitment_hooks_fired=6`）、`max_concurrent_active_scenes=3`（3 路并行舞台同时推演与结算）、`scene1_recalled_at_scene50=true`（第 50 场仍可准确召回第 1 场核心记忆）、限知 POV 按弧线成书通过安全校验（`chapter_word_count=50`）、`events_total=1415`、`audit_ok=true`、`audit_hard_errors=0`。

---

## 15. 架构决策记录（ADR-V17 / V20）

### ADR-V17-01：纯 JSON + 启动时内存索引，而不是数据库
目标量级下，全部实体加事件约几十 MB，启动全量加载 + 内存索引的性能足够，并且保留了"文件即存档、git 可 diff、模板可打包"的优势。代价是启动时间随规模增长，用 `.cache/` 派生索引缓解。超过上万实体时再重新评估（D-2）。

### ADR-V17-02：保留 `inventory` 字符串作为"未实体化杂物"
并非所有物品都值得实体化（干粮、银两、普通兵器）。只有需要追踪归属、唯一性、来历的关键物品才建 `Item` 实体。裁判可以提议把杂物"升格"为实体（走提案）。

### ADR-V17-03：观察者安检按"相关实体"划定作用域，并保留 `critical` 全局禁词
全局黑名单在长线中会无限增长，误伤越来越多；而角色上下文中从未注入的秘密，只有在模型凭空幻觉时才会出现，概率极低。因此禁词按相关实体划定作用域，同时保留作者可以显式标记的 `critical` 全局禁词作为兜底，覆盖"一旦泄露就毁掉整条主线"的秘密。

### ADR-V17-04：场景上的 `hidden_truth` 等字段保留为作者编辑入口，由服务端同步为 Fact
作者在开台时写"隐藏真相"的交互已经很顺手，不应该被迫改成手动创建 Fact。场景字段保存时自动同步为作用域为该场景的 Fact；Fact 是唯一的隔离判定依据。

### ADR-V17-05：天道视角的批量输出写回角色前必须做观察者二次安检
世界模拟、批量摘要为了节省成本，会在一次调用中同时看到多个角色的私密信息。这些环节被定义为"天道视角"（等同于裁判），可以看到全部信息；但其输出一旦写入某个角色的记忆或认知，就必须按该角色的知识范围重新安检，不通过的条目丢弃，并在提案中提示作者。

### ADR-V17-06：事件库分块整体原子覆盖，而不是 JSONL 追加
追加写违反原子落盘红线，且无法纳入事务 journal。按 200 条分块，只有最新块可写，每次写入整块原子覆盖，写放大有上限，旧块不变，git diff 很小。

### ADR-V20-01：快进时要求没有进行中的场景
允许"一边演戏一边快进"会使场内的时间和世界时钟不一致，同一个角色可能同时被舞台和模拟修改。因此快进前所有场景必须为结算或挂起状态，挂起场景的倒计时冻结。

### ADR-V20-02：高影响结果一律走提案
死亡、易主、破境、势力关系、秘密公开化，一旦出错代价极高且难以察觉。模拟和裁判只提议，作者确认；低影响结果直接落盘，保证快进的流畅度。

---

## 16. 风险与缓解

| 风险 | 影响 | 缓解 |
| :--- | :--- | :--- |
| 1.6 → 1.7 迁移失败或损坏存档 | 用户数据丢失 | 完整备份 + 单事务迁移 + 3 套内置模板迁移测试 + 失败自动回滚 |
| 观察者安检的作用域划得过窄，导致漏检 | 信息泄露 | 新旧两套安检在 M18 中并行运行一个里程碑周期（新机制必须拦截旧机制拦截的全部样例），`critical` 兜底，审计脚本抽检 |
| 批量模拟时模型把甲的信息写进乙的输出 | 信息泄露 | ADR-V17-05 二次安检；批量输出按角色分字段的结构化 Schema |
| 召回质量不足，角色"想不起"关键往事 | 叙事断裂 | 钉住 + 核心承诺兜底；X 光抽屉提供"本场召回预览"，作者可以手动钉住 |
| 多舞台并发写入冲突 | 状态错乱 | 固定加锁顺序 + 提交时实体级校验 + 冲突时拒绝后提交的一方并提示重试 |
| 设定导入产生大量重复或错误实体 | 世界混乱 | 名称索引去重 + 人工审阅表格 + 单事务落盘，可通过时光机整体撤销 |
| 快进成本失控 | 费用超支 | 硬预算 + 执行前预估 + 降级名单 + usage 记账 |

---

## 17. 测试基线与验收矩阵

全局门禁沿用 `docs/06` §11：`pytest -v`、`ruff check app tests scripts`、`mypy app`、`npm run build` 全部通过，离线脚本通过，测试只使用 `tmp_path`。

| 里程碑 | 专项测试与验收点 | 前置 |
| :--- | :--- | :--- |
| **M17** | 实体 Schema 校验（境界 order 严格递增、地点树无环、物品持有者与地点互斥）；引用完整性（删除实体时引用未清理则拒绝提交）；仓储增量更新与回滚一致；1.6 → 1.7 迁移测试（3 套模板）；压测数据下冷启动 ≤ 3s、单轮非 LLM 开销 ≤ 200ms；角色分页 API | V1.6 M13、M14 |
| **M18** | 化名不泄露真名；`hidden_presence` 角色对非 aware 角色不可见（包括选角模型）；restricted Fact 不进入非知情者上下文；公开化之后不再拦截；`critical` 全局生效；V1.6 全部隔离负向测试通过；新旧安检对照测试 | M17 |
| **M19** | 事件分块原子写入与满块切换；记忆迁移正确；第 300 场时钉住记忆和实体召回仍能召回第 1 场的核心事件；上下文预算不超限；场内前缀不变（缓存）；摘要输出经过观察者安检 | M18 |
| **M20** | 非法 diff（使用未持有物品、unique 重复持有、死者行动、越级突破）100% 被拦截；重试与降级路径；掷骰结果可复现（撤回 / 重骰） | M17（可与 M19 并行） |
| **M21** | 快进调用数 ≤ 预算；降级名单正确；冲突检测确定性测试；高影响结果只生成提案；批量输出二次安检负向测试；L4 群演按需生成与晋升 | M19、M20 |
| **M22** | 同一角色不能同时在两个场景；快进前置条件；锁顺序与并发测试；跨场景状态即时生效；前端多 Tab 独立播放 | M21 |
| **M23** | 约定到期钩子；弧线归档与摘要；伏笔状态流转；作家室按弧线成书且通过限知 POV 安检 | M19、M21 |
| **M24** | 设定导入的去重、引用解析、单事务落盘与时光机撤销；导入秘密落为 secret Fact；大图谱筛选子图；收件箱批量审批；`npm run build` 零报错 | M17–M23 |
| **M25** | 内置大世界 Schema + 隔离安检；压测性能记录；一致性审计零硬错误；一卷长线试玩记录 | M17–M24 |

---

## 18. 推进顺序与交接纪律

1. 先完成 V1.6 的 M13 → M14 → M16（调整后的范围），V1.6 收口。
2. V1.7：M17 → M18 → M19，M20 可以在 M18 完成后与 M19 并行；四个里程碑全部通过后 V1.7 收口。
3. V2.0：M21 → M22 → M23 → M24 → M25。
4. 每个里程碑开工前，先把本文件对应章节细化到可实施的契约粒度（API 请求 / 响应、Prompt 模板变量、迁移步骤），如有偏差先更新本文件和 ADR，再写代码；完成后更新 `ROADMAP.md` 复选框和完成记录。
