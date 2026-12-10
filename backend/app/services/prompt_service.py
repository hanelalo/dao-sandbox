"""Prompt 热更新：覆盖层校验、历史、样张渲染与恢复默认。"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from jinja2 import (
    ChainableUndefined,
    Environment,
    StrictUndefined,
    TemplateSyntaxError,
    meta,
)

from app.config import get_settings
from app.core.context_builder import ContextBuilder
from app.core.state_manager import StateManager
from app.schemas.common import PROMPT_NAME_RE
from app.schemas.lore import LoreEntry
from app.schemas.prompt import (
    PromptDetail,
    PromptInfo,
    PromptPreviewResult,
)
from app.services.errors import InvalidOperationError, ResourceNotFoundError


class PromptService:
    def __init__(
        self,
        *,
        state: StateManager,
        context: ContextBuilder,
    ) -> None:
        self._state = state
        self._context = context
        self._lock = threading.RLock()
        self._metadata_path = context.prompts_dir / "prompts.json"
        self._metadata = self._load_metadata()
        # 确保覆盖层被 ContextBuilder 使用。
        if context.override_dir != state.prompts_dir.resolve():
            context.override_dir = state.prompts_dir.resolve()
            context.reload_prompts()

    # ------------------------------------------------------------------ 查询
    def list_prompts(self) -> list[PromptInfo]:
        overrides = self._state.list_prompt_overrides()
        result: list[PromptInfo] = []
        for name, meta_info in self._metadata.items():
            override = overrides.get(name)
            result.append(
                PromptInfo(
                    name=name,
                    label=str(meta_info.get("label", name)),
                    description=str(meta_info.get("description", "")),
                    is_override=override is not None,
                    updated_at=self._mtime(name) if override is not None else None,
                )
            )
        return result

    def detail(self, name: str) -> PromptDetail:
        meta_info = self._require_metadata(name)
        default_text = self._read_default(name)
        override_text = self._state.read_prompt_override(name)
        effective = override_text if override_text is not None else default_text
        warnings = self._effective_warnings(name, effective)
        return PromptDetail(
            name=name,
            label=str(meta_info.get("label", name)),
            description=str(meta_info.get("description", "")),
            default_text=default_text,
            override_text=override_text,
            effective_text=effective,
            variables=list(meta_info.get("variables", [])),
            forbidden_variables=list(meta_info.get("forbidden_variables", [])),
            required_tokens=list(meta_info.get("required_tokens", [])),
            is_override=override_text is not None,
            updated_at=(
                self._mtime(name) if override_text is not None else None
            ),
            warnings=warnings,
        )

    # ------------------------------------------------------------------ 校验
    def validate(self, name: str, content: str) -> dict[str, list[str]]:
        """返回 `{variables, warnings}`；非法时抛 InvalidOperationError。"""
        if not PROMPT_NAME_RE.fullmatch(name):
            raise InvalidOperationError(f"非法 Prompt 名称：{name}")
        meta_info = self._require_metadata(name)
        settings = get_settings()
        if len(content.encode("utf-8")) > settings.prompt_override_max_bytes:
            raise InvalidOperationError(
                f"Prompt 超过 {settings.prompt_override_max_bytes} 字节上限"
            )
        env = _meta_environment()
        try:
            ast = env.parse(content)
        except TemplateSyntaxError as exc:
            raise InvalidOperationError(
                f"Jinja2 语法错误（第 {exc.lineno} 行）：{exc.message}"
            ) from exc

        variables = sorted(meta.find_undeclared_variables(ast))
        allowed = set(str(item) for item in meta_info.get("variables", []))
        forbidden = set(
            str(item) for item in meta_info.get("forbidden_variables", [])
        )
        leaked = [variable for variable in variables if variable in forbidden]
        if leaked:
            raise InvalidOperationError(
                "角色可见模板不得引用隐藏变量："
                + "、".join(leaked)
            )
        unknown = [variable for variable in variables if variable not in allowed]
        if unknown:
            raise InvalidOperationError(
                "模板引用了未在白名单中的变量："
                + "、".join(unknown)
                + "；服务层不会传入这些变量"
            )
        for token in meta_info.get("required_tokens", []):
            if str(token) not in content:
                raise InvalidOperationError(
                    f"模板缺少结构化输出必需字段：{token}"
                )

        warnings: list[str] = []
        sample = self._sample_context(name)
        render_env = Environment(autoescape=False, undefined=StrictUndefined)
        render_env.filters["json_pretty"] = _json_pretty
        try:
            render_env.from_string(content).render(**sample)
        except Exception as exc:
            raise InvalidOperationError(
                f"样张渲染失败：{type(exc).__name__}: {exc}"
            ) from exc
        return {"variables": variables, "warnings": warnings}

    def preview(self, name: str, content: str | None = None) -> PromptPreviewResult:
        self._require_metadata(name)
        text = (
            content
            if content is not None
            else self._state.read_prompt_override(name)
            or self._read_default(name)
        )
        env = _meta_environment()
        warnings: list[str] = []
        variables: list[str] = []
        try:
            ast = env.parse(text)
            variables = sorted(meta.find_undeclared_variables(ast))
        except TemplateSyntaxError as exc:
            warnings.append(
                f"Jinja2 语法错误（第 {exc.lineno} 行）：{exc.message}"
            )
        render_env = Environment(autoescape=False, undefined=ChainableUndefined)
        render_env.filters["json_pretty"] = _json_pretty
        sample = self._sample_context(name)
        for variable in variables:
            if variable not in sample:
                warnings.append(f"样张缺少变量 `{variable}`，已用空值渲染")
        try:
            rendered = render_env.from_string(text).render(**sample).strip()
        except Exception as exc:
            warnings.append(
                f"渲染失败：{type(exc).__name__}: {exc}"
            )
            rendered = ""
        return PromptPreviewResult(
            rendered=rendered,
            warnings=warnings,
            variables=variables,
        )

    # ------------------------------------------------------------------ 写入
    def save_override(self, name: str, content: str) -> PromptDetail:
        with self._lock:
            self.validate(name, content)
            existing = self._state.read_prompt_override(name)
            if existing is not None:
                self._state.archive_prompt_override(name, existing)
            self._state.write_prompt_override(name, content)
            self._state.prune_prompt_history(
                name,
                get_settings().prompt_history_max_count,
            )
            self._context.reload_prompts()
            return self.detail(name)

    def restore_default(self, name: str) -> PromptDetail:
        with self._lock:
            self._require_metadata(name)
            existing = self._state.read_prompt_override(name)
            if existing is not None:
                self._state.archive_prompt_override(name, existing)
                self._state.delete_prompt_override(name)
            self._context.reload_prompts()
            return self.detail(name)

    # ------------------------------------------------------------------ 内部
    def _load_metadata(self) -> dict[str, dict[str, Any]]:
        try:
            payload = json.loads(
                self._metadata_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                f"Prompt 元数据缺失或损坏：{self._metadata_path}"
            ) from exc
        if not isinstance(payload, dict):
            raise RuntimeError("prompts.json 顶层必须是对象")
        result: dict[str, dict[str, Any]] = {}
        for name, value in payload.items():
            if not isinstance(name, str) or not isinstance(value, dict):
                continue
            result[name] = value
        return result

    def _require_metadata(self, name: str) -> dict[str, Any]:
        meta_info = self._metadata.get(name)
        if meta_info is None:
            raise ResourceNotFoundError(f"未知 Prompt 模板：{name}")
        return meta_info

    def _read_default(self, name: str) -> str:
        path = self._context.prompts_dir / name
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ResourceNotFoundError(f"默认模板不存在：{name}") from exc

    def _mtime(self, name: str) -> datetime | None:
        path = self._state.prompt_override_path(name)
        try:
            return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        except OSError:
            return None

    def _effective_warnings(self, name: str, text: str) -> list[str]:
        env = _meta_environment()
        try:
            ast = env.parse(text)
        except TemplateSyntaxError as exc:
            return [f"当前生效模板语法错误（第 {exc.lineno} 行）：{exc.message}"]
        variables = sorted(meta.find_undeclared_variables(ast))
        allowed = set(
            str(item) for item in self._metadata[name].get("variables", [])
        )
        warnings = [
            f"变量 `{variable}` 不在白名单中"
            for variable in variables
            if variable not in allowed
        ]
        return warnings

    def _sample_context(self, name: str) -> dict[str, Any]:
        """只读样张：不读取真实用户存档，避免面板触发隔离风险。"""
        lore_entries = [
            LoreEntry(
                id="lore_sample",
                title="示样词条",
                keywords=["示样"],
                content="这是一条只用于渲染校验的世界观词条。",
            )
        ]
        rumor_objects = [
            SimpleNamespace(id="rumor_sample", content="城中流传的示样传闻。")
        ]
        progression = SimpleNamespace(
            tier="炼气后期",
            exp_progress=40,
            bottleneck=SimpleNamespace(
                locked=False,
                requirement="在生死边缘悟剑。",
            ),
        )
        context: dict[str, Any] = {
            "tone": "冷峻写实",
            "world_rules_summary": "炼气至金丹共分九层，高阶压制低阶。",
            "theme": "资源稀缺下的信任崩塌",
            "core": SimpleNamespace(
                name="示样角色",
                origin="没落宗门",
                core_obsession="活下去并夺回师门",
            ),
            "profile": SimpleNamespace(
                identity="散修",
                temperament="谨慎多疑",
                abilities=["御剑"],
                traits=["旧伤"],
            ),
            "cognitive": SimpleNamespace(
                subjective_worldview="人心不可信。",
                current_goal="寻找出口。",
            ),
            "progression": progression,
            "prog": progression,
            "status": SimpleNamespace(
                hp="轻伤",
                debuffs=["灵力紊乱"],
            ),
            "inventory": ["止血散"],
            "rels": {
                "char_other": SimpleNamespace(trust=-20, impression="危险"),
            },
            "known_names": {"char_other": "示样他人"},
            "present_others": [{"id": "char_other", "name": "示样他人"}],
            "scene_mode": "DUNGEON",
            "other_participants": ["示样他人"],
            "local_state_text": "- 环境：石室渗入毒瘴",
            "local_state": {"环境": "石室渗入毒瘴"},
            "ticking_clocks": [
                SimpleNamespace(
                    id="clk_sample",
                    name="秘境崩塌",
                    remaining_hours=72,
                )
            ],
            "lore_entries": lore_entries,
            "director_note": None,
            "visible_history": "【示样角色】后退半步。（裁判：局势僵持。）",
            "visible_log": "【示样角色】后退半步。（裁判：局势僵持。）",
            "public_history": "【示样角色】后退半步。",
            "world_rules": "灵力有限，伤势不会自动痊愈。",
            "override_rules": "本场传音符失效。",
            "hidden_truth": "示样隐藏真相。",
            "hidden_opportunities": [
                {
                    "id": "opp_sample",
                    "name": "示样机缘",
                    "trigger_condition": "观察角落石碑",
                    "reward": "领悟剑意",
                }
            ],
            "triggered_opportunity_ids": [],
            "character_states": {
                "char_other": {"status": {"hp": "健康"}, "inventory": []}
            },
            "power_brief": "",
            "actor_name": "示样角色",
            "actor_id": "char_sample",
            "actor_disguise_note": None,
            "fate_dice_constraint": None,
            "action_intent": "后退半步",
            "participants": [
                SimpleNamespace(id="char_sample", name="示样角色")
            ],
            "forced_actor_id": None,
            "days": 7,
            "start_day": 1,
            "end_day": 8,
            "end_time_desc": "第8天 清晨",
            "recent_memory": ["示样记忆。"],
            "location": "秘境石室",
            "public_rumors": ["市井传闻示例。"],
            "time_desc": "第1天 戌时",
            "day": 1,
            "initial_conflict": "三人同时抵达石室。",
            "scenes_text": "### 场景 scene_sample\n【示样角色】后退半步。",
            "pov_label": "上帝视角（全知）",
            "word_count": 1200,
            "style_instruction": "冷峻克制，注重动作与环境留白。",
            "previous_excerpt": "",
            "arc_summary": "初入苍溟，暗流渐起。",
            "payoff_threads": [
                {
                    "id": "thr_sample",
                    "title": "残剑缺口之谜",
                    "description": "剑身缺口似乎对应上古剑碑。",
                    "status": "planted",
                }
            ],
            "active_threads": [
                {
                    "id": "thr_sample",
                    "title": "残剑缺口之谜",
                    "description": "剑身缺口似乎对应上古剑碑。",
                    "status": "planted",
                }
            ],
            "premise": "一座被大雾封锁的百年港口孤岛。",
            "genre": "古典悬疑",
            "tone_hint": "阴郁写实、心理博弈",
            "faction_count": 3,
            "world_title": "示样世界",
            "factions": {"甲派": "把持码头航运", "乙派": "暗中调查旧案"},
            "existing_characters": [
                SimpleNamespace(
                    id="char_other",
                    name="示样他人",
                    identity="散修",
                    tier="炼气后期",
                    location="秘境石室",
                )
            ],
            "concept": "背负灭门旧债的冷面刺客。",
            "role_hint": "搅局者",
            "include_relationships": True,
            "selected_characters": [
                SimpleNamespace(
                    id="char_sample",
                    name="示样角色",
                    identity="散修",
                    tier="炼气后期",
                    goal="寻找出口",
                    obsession="活下去",
                ),
                SimpleNamespace(
                    id="char_other",
                    name="示样他人",
                    identity="宗门精英",
                    tier="炼气圆满",
                    goal="独占丹药",
                    obsession="绝不败于底层",
                ),
            ],
            "participant_ids": ["char_sample", "char_other"],
            "mode": "DUNGEON",
            "known_locations": [
                SimpleNamespace(
                    id="loc_sample",
                    name="云岚山门",
                    kind="site",
                    danger_level=2,
                )
            ],
            "known_factions": [
                SimpleNamespace(id="fac_sample", name="云岚宗")
            ],
            "factions_batch": [
                SimpleNamespace(
                    id="fac_sample",
                    name="云岚宗",
                    description="帝国名门大宗",
                    hq_location_id="loc_sample",
                    hq_location_name="云岚山门",
                    size_level=4,
                    top_realm_name="斗王",
                    relations={},
                    agenda=None,
                    major_members=[],
                    minor_members=[],
                )
            ],
            "faction_summaries": [
                SimpleNamespace(
                    faction_id="fac_sample",
                    faction_name="云岚宗",
                    summary="宗门戒备森严，加紧搜寻异宝下落。",
                )
            ],
            "known_items": [
                SimpleNamespace(
                    id="item_sample",
                    name="青莲地心火",
                    kind="flame",
                    unique=True,
                    holder_character_id=None,
                    location_id="loc_sample",
                )
            ],
            "characters_batch": [
                SimpleNamespace(
                    id="char_sample",
                    name="示样角色",
                    tier_level="protagonist",
                    location_id="loc_sample",
                    location_name="云岚山门",
                    hp="健康",
                    debuffs=[],
                    tier_label="斗师·三星",
                    exp_progress=60,
                    bottleneck_locked=False,
                    bottleneck_requirement="感悟",
                    core_obsession="洗刷耻辱",
                    identity="黑岩城散修",
                    temperament="隐忍果决",
                    current_goal="暗中打探消息",
                    faction_names=[],
                    held_items=[],
                    agenda=None,
                    recent_memories=["曾与强者交手"],
                    known_facts=[],
                    nearby_minors=[],
                )
            ],
            "chunk_index": 0,
            "total_chunks": 2,
            "realm_names": ["斗者", "斗师", "大斗师"],
            "existing_names": ["云岚宗", "黑岩城"],
            "chunk_text": "云岚宗坐落于加玛帝国云岚山，现任宗主云韵为斗皇强者。",
        }
        if name == "aftermath_rumors.j2":
            context["public_rumors"] = rumor_objects
        return context


def _meta_environment() -> Environment:
    env = Environment(autoescape=False)
    env.filters["json_pretty"] = _json_pretty
    return env


def _json_pretty(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)
