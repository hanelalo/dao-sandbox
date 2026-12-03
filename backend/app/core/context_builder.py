"""上下文装配器：角色可见信息的物理隔离与 Prompt Caching 友好排序。"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.schemas.agent_io import PickActorParticipant
from app.schemas.character import Character
from app.schemas.common import ChatMessage
from app.schemas.scene import Scene, SceneEvent
from app.schemas.world import World

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
MEMORY_WINDOW = 15

_SECRET_CLAUSE_SEPARATORS = re.compile(r"[。；;：:\n，,、]+")
_SECRET_CLAUSE_PREFIX = re.compile(r"^\s*\d+[.、]\s*")


class ContextIsolationError(RuntimeError):
    """上下文即将泄露 hidden_truth、隐藏机缘或他人内心时中止请求。"""


class ContextBuilder:
    """把世界/角色/场景装配为角色 Agent 的 Messages。

    Agent 过滤契约：
    - 角色演戏 / 复盘 / 蜕变：`format_visible_history(character, scene)`
      （包含自己的内心，不含他人内心）。
    - 物理裁判：`format_referee_history(scene)`（裁判全知，含所有客观事件，
      绝不含任何 private_thought）。
    - 自动选角：`format_pick_history(scene)`（只含对全场广播的客观事件，
      排除无人可见与仅部分角色可见的事件）。
    """

    def __init__(self, prompts_dir: Path | None = None) -> None:
        self.prompts_dir = (prompts_dir or PROMPTS_DIR).resolve()
        self._env = Environment(
            loader=FileSystemLoader(str(self.prompts_dir)),
            autoescape=False,
            undefined=StrictUndefined,
        )
        self._env.filters["json_pretty"] = self._json_pretty

    def render(self, template_name: str, **context: Any) -> str:
        return self._env.get_template(template_name).render(**context).strip()

    def build_character_messages(
        self,
        world: World,
        character: Character,
        scene: Scene,
        *,
        known_names: Mapping[str, str] | None = None,
    ) -> list[ChatMessage]:
        """按“静态 → 场景级 → 逐轮递增 → 每轮动态”的顺序拼装。

        隔离规则：
        1. 绝不注入 `world.objective_world.hidden_truth`；
        2. 绝不注入他人 `private_thought`；
        3. `visible_to=None` 为全场广播，`[]` 为无人可见，
           `[char_id, ...]` 为显式子集。
        """
        if character.id not in scene.participants:
            raise ValueError(
                f"角色 {character.id} 不在场景 {scene.scene_id} 的参与者中"
            )

        names = self._resolve_names(character, scene, known_names)
        recent_memory = character.private_memory[-MEMORY_WINDOW:]
        memory_block = "\n".join(recent_memory) if recent_memory else "（暂无）"
        scene_intro = self._format_scene_intro(world, scene, names)
        history_text = self.format_visible_history(character, scene)

        system_prompt = self.render(
            "character_system.j2",
            tone=world.meta.tone,
            core=character.immutable_core,
            profile=character.evolving_profile,
        )
        dynamic_tail = self.render(
            "character_tail.j2",
            cognitive=character.cognitive_card,
            rels=character.relationships,
            prog=character.progression,
            status=character.status,
            known_names=names,
        )

        messages: list[ChatMessage] = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"过往记忆：\n{memory_block}\n\n{scene_intro}",
            },
            {"role": "user", "content": f"本场已发生：\n{history_text}"},
            {"role": "user", "content": dynamic_tail},
        ]
        self._assert_static_no_leak(world, scene, system_prompt, scene_intro)
        self._assert_no_leak(world, character, scene, messages)
        return messages

    def format_visible_history(self, character: Character, scene: Scene) -> str:
        """角色视角历史：只输出其有权知道的事件，他人内心一律剔除。"""
        if character.id not in scene.participants:
            raise ValueError(
                f"角色 {character.id} 不在场景 {scene.scene_id} 的参与者中"
            )

        lines: list[str] = []
        for event in scene.events:
            if event.visible_to is not None and character.id not in event.visible_to:
                continue

            if event.type == "DIVINE_INJECT":
                lines.append(f"【天道事件】{event.referee_result}")
            elif event.actor_id == character.id:
                lines.append(
                    f"【你的内心】{event.private_thought}\n"
                    f"【你的言行】{event.speech}（{event.referee_result}）"
                )
            else:
                actor_name = event.actor_name or event.actor_id or "未知角色"
                lines.append(f"【{actor_name}】{event.speech}（{event.referee_result}）")

        return "\n".join(lines) if lines else "本场尚无公开事件。"

    def format_referee_history(self, scene: Scene) -> str:
        """裁判视角：所有客观事件（含无人可见/私密子集），绝不含任何内心。"""
        return self._format_objective_history(scene, broadcast_only=False)

    def format_pick_history(self, scene: Scene) -> str:
        """选角视角：只含对全场广播的客观事件，避免把秘密事件发给快模型。"""
        return self._format_objective_history(scene, broadcast_only=True)

    @staticmethod
    def pick_actor_participants(
        characters: Iterable[Character],
    ) -> list[PickActorParticipant]:
        """构造选角最小投影，防止完整角色档案进入 FAST_MODEL。"""
        return [
            PickActorParticipant(
                id=character.id,
                name=character.immutable_core.name,
            )
            for character in characters
        ]

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _resolve_names(
        character: Character,
        scene: Scene,
        known_names: Mapping[str, str] | None,
    ) -> dict[str, str]:
        names: dict[str, str] = {}
        for event in scene.events:
            # 只用当前角色可见事件里的称呼，防止私有事件中的化名泄漏。
            if event.visible_to is not None and character.id not in event.visible_to:
                continue
            if event.actor_id and event.actor_name:
                names[event.actor_id] = event.actor_name.strip()
        if known_names:
            for character_id, name in known_names.items():
                cleaned = name.strip()
                if cleaned:
                    names[character_id] = cleaned
        names.setdefault(character.id, character.immutable_core.name)
        return names

    @staticmethod
    def _format_objective_history(
        scene: Scene,
        *,
        broadcast_only: bool,
    ) -> str:
        lines: list[str] = []
        participant_set = set(scene.participants)
        for event in scene.events:
            if broadcast_only and not ContextBuilder._is_broadcast(
                event, participant_set
            ):
                continue
            if event.type == "DIVINE_INJECT":
                lines.append(f"【天道事件】{event.referee_result}")
            else:
                actor_name = event.actor_name or event.actor_id or "未知角色"
                lines.append(f"【{actor_name}】{event.speech}（{event.referee_result}）")
        return "\n".join(lines) if lines else "本场尚无公开事件。"

    @staticmethod
    def _is_broadcast(event: SceneEvent, participants: set[str]) -> bool:
        if event.visible_to is None:
            return True
        return set(event.visible_to) == participants

    @staticmethod
    def _format_scene_intro(
        world: World,
        scene: Scene,
        names: Mapping[str, str],
    ) -> str:
        ticking = (
            "、".join(
                f"{clock.name}（剩余 {clock.remaining_hours} 小时）"
                for clock in world.clock.ticking_clocks
            )
            or "无"
        )
        rumors = (
            "\n".join(f"- {rumor}" for rumor in world.dynamic_state.public_rumors)
            or "- 暂无"
        )
        participants = "、".join(
            f"{names[character_id]}（{character_id}）"
            if character_id in names
            else character_id
            for character_id in scene.participants
        )
        return (
            f"当前地点：{scene.location}\n"
            f"初始局势：{scene.initial_conflict}\n"
            f"特殊规则：{scene.override_rules or '无'}\n"
            f"当前时间：{world.clock.time_desc}\n"
            f"倒计时：{ticking}\n"
            f"在场角色：{participants}\n"
            f"公开传闻：\n{rumors}"
        )

    @classmethod
    def _assert_static_no_leak(
        cls,
        world: World,
        scene: Scene,
        system_prompt: str,
        scene_intro: str,
    ) -> None:
        """系统人设与场景设定是角色可见的静态层，不应含任何秘密。

        隐藏机缘的名称/触发条件/奖励按“仅裁判可见”处理，因此 scene_intro
        与 System 一样使用完整 hard secret 集合；作者应使用可见的物象描述，
        而不是直接写出隐藏机缘名。
        """
        hard_secrets = cls._hard_secret_phrases(world, scene)
        cls._raise_if_contains(system_prompt, hard_secrets, "系统人设")
        cls._raise_if_contains(scene_intro, hard_secrets, "场景设定")

    @classmethod
    def _assert_no_leak(
        cls,
        world: World,
        character: Character,
        scene: Scene,
        messages: list[ChatMessage],
    ) -> None:
        """兜底安检：隐藏真相（含子句）与他人内心绝不进入模型。"""
        joined = "\n".join(message["content"] for message in messages)

        cls._raise_if_contains(
            joined,
            cls._hidden_truth_phrases(world),
            "角色上下文（hidden_truth）",
        )

        for event in scene.events:
            thought = (event.private_thought or "").strip()
            if event.actor_id != character.id and thought and thought in joined:
                raise ContextIsolationError(
                    f"角色上下文即将泄露 {event.actor_id} 的 private_thought"
                )
        # 注意：该 guard 是兜底而非知识管理。若 M2 让角色合法获知某段隐藏
        # 真相，应通过独立 allowlist 放行，而不是放宽这里的子串检查。

    @classmethod
    def _hidden_truth_phrases(cls, world: World) -> list[str]:
        hidden_truth = world.objective_world.hidden_truth.strip()
        phrases = [hidden_truth]
        for clause in _SECRET_CLAUSE_SEPARATORS.split(hidden_truth):
            cleaned = _SECRET_CLAUSE_PREFIX.sub("", clause).strip()
            if len(cleaned) >= 6:
                phrases.append(cleaned)
        return cls._dedupe(phrases)

    @classmethod
    def _hard_secret_phrases(cls, world: World, scene: Scene) -> list[str]:
        """hidden truth + 隐藏机缘；只用于静态系统层兜底。

        `dynamic_state.key_items` 不作为禁止词：物品名可能合法出现在角色
        能力中（例如苏晚的“袖中蚀骨粉”）。关键物品靠“ContextBuilder 从不
        注入 dynamic_state”这一结构性约束隔离，并由反向测试守护。
        """
        phrases = cls._hidden_truth_phrases(world)
        for opportunity in scene.hidden_opportunities:
            for value in (
                opportunity.name,
                opportunity.trigger_condition,
                opportunity.reward,
            ):
                cleaned = value.strip()
                if len(cleaned) >= 3:
                    phrases.append(cleaned)
        return cls._dedupe(phrases)

    @staticmethod
    def _dedupe(phrases: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for phrase in phrases:
            cleaned = phrase.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)
        return result

    @staticmethod
    def _raise_if_contains(
        text: str,
        phrases: list[str],
        location: str,
    ) -> None:
        for phrase in phrases:
            if phrase in text:
                raise ContextIsolationError(
                    f"{location}即将泄露秘密片段：{phrase[:16]}…"
                )

    @staticmethod
    def _json_pretty(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
