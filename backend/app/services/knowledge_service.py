"""V1.7 M18 知识与认知边界服务：Fact 可见性、身份面具与按观察者安检。"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.secret_text import contains_secret, normalize_secret_text
from app.core.state_manager import StateManager
from app.schemas.character import Character
from app.schemas.knowledge import (
    Acquaintance,
    AcquaintanceView,
    CharacterKnowledgeResponse,
    Fact,
    KnownFactView,
    Persona,
)
from app.schemas.scene import Scene

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository

_CLAUSE_SEPARATORS = re.compile(r"[。；;：:\n，,、]+")
_CLAUSE_PREFIX = re.compile(r"^\s*\d+[.、]\s*")


def _dedupe(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in items:
        cleaned = raw.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def split_fact_clauses(text: str | None) -> list[str]:
    """把一条事实正文拆成整段与长度 >= 6 的子句，供输出侧隔离安检使用。"""
    if not text:
        return []
    body = text.strip()
    if not body:
        return []
    phrases = [body]
    for raw_clause in _CLAUSE_SEPARATORS.split(body):
        cleaned = _CLAUSE_PREFIX.sub("", raw_clause).strip()
        if len(cleaned) >= 6:
            phrases.append(cleaned)
    return _dedupe(phrases)


@dataclass(frozen=True)
class ObserverSecuritySpec:
    """按观察者计算出的作用域安检规范（复杂度仅与相关实体有关）。"""

    allowed_phrases: tuple[str, ...]
    forbidden_phrases: tuple[str, ...]
    forbidden_true_names: tuple[str, ...]
    forbidden_private_thoughts: tuple[str, ...]


class KnowledgeService:
    """统一封装 Fact 账本可见性、Persona 面具姓名解析与观察者安检。"""

    def __init__(
        self,
        *,
        state: StateManager,
        repo: WorldRepository | None = None,
        context: ContextBuilder | None = None,
    ) -> None:
        self._state = state
        self._repo = repo
        self._context = context or ContextBuilder()

    # -------------------------------------------------------------- Fact 可见性
    def factions_of_character_ids(self, character_id: str) -> set[str]:
        if self._repo is not None:
            return set(self._repo.faction_by_member.get(character_id, ()))
        return {
            fac.id
            for fac in self._state.list_factions()
            if any(member.character_id == character_id for member in fac.members)
        }

    def know_source(
        self,
        observer_id: str | None,
        fact: Fact,
        *,
        observer_factions: set[str] | None = None,
    ) -> Literal["public", "direct", "faction"] | None:
        if fact.secrecy == "public":
            return "public"
        if observer_id is None:
            return None
        if observer_id in fact.known_by:
            return "direct"
        factions = (
            observer_factions
            if observer_factions is not None
            else self.factions_of_character_ids(observer_id)
        )
        if factions and set(fact.known_by_factions) & factions:
            return "faction"
        return None

    def knows(
        self,
        observer_id: str | None,
        fact: Fact,
        *,
        observer_factions: set[str] | None = None,
    ) -> bool:
        return (
            self.know_source(
                observer_id,
                fact,
                observer_factions=observer_factions,
            )
            is not None
        )

    def public_facts(self) -> list[Fact]:
        if self._repo is not None:
            return self._repo.public_facts()
        return [
            fact for fact in self._state.list_facts() if fact.secrecy == "public"
        ]

    def public_fact_phrases(self) -> list[str]:
        phrases: list[str] = []
        for fact in self.public_facts():
            phrases.extend(split_fact_clauses(fact.content))
            phrases.extend(fact.keywords)
        return _dedupe(phrases)

    # ---------------------------------------------------------- Persona & 姓名解析
    @staticmethod
    def active_persona(character: Character, scene: Scene | None = None) -> Persona:
        if scene is not None:
            option = scene.participant_options.get(character.id)
            if option is not None and option.persona_id is not None:
                chosen = character.persona_by_id(option.persona_id)
                if chosen is not None:
                    return chosen
        return character.true_persona()

    def names_for(
        self,
        observer: Character,
        scene: Scene | None = None,
    ) -> dict[str, str]:
        """只返回观察者认识的人及当前场景可见参与者，绝不注入全体真名表。"""
        names: dict[str, str] = {}
        names[observer.id] = self.active_persona(observer, scene).display_name

        # 1. 历史相识记录：按观察者“是否知道真身”返回真名或面具名
        for other_id, acq in observer.acquaintances.items():
            other = self._get_character_safe(other_id)
            if other is None:
                continue
            if acq.knows_true_identity:
                names[other_id] = other.true_persona().display_name
            else:
                persona = other.persona_by_id(acq.persona_id)
                names[other_id] = (
                    persona.display_name
                    if persona is not None
                    else other.true_persona().display_name
                )

        # 2. 兼容 V1.0-V1.6 仅带 relationships 且未跑过迁徙的单面具角色
        for other_id in observer.relationships:
            if other_id in names:
                continue
            other = self._get_character_safe(other_id)
            if other is None:
                continue
            if len(other.personas) == 1:
                names[other_id] = other.true_persona().display_name

        # 3. 本场可见在场者：用其本场出场面具覆盖未知者的称呼；隐匿者仅对知情者可见
        if scene is not None:
            for cid in scene.visible_active_participants_for(observer.id):
                if cid == observer.id:
                    continue
                other = self._get_character_safe(cid)
                if other is None:
                    continue
                persona = self.active_persona(other, scene)
                existing_acq = observer.acquaintances.get(cid)
                if existing_acq is not None and existing_acq.knows_true_identity:
                    names[cid] = other.true_persona().display_name
                else:
                    names[cid] = persona.display_name
        return names

    def pick_actor_participants(
        self,
        scene: Scene,
        characters: Mapping[str, Character],
    ) -> list[Character]:
        """构造供选角模型使用的可见参与者（排除 hidden_presence）。"""
        visible_chars: list[Character] = []
        for cid in scene.public_active_participants():
            char = characters.get(cid)
            if char is None or not char.status.alive:
                continue
            visible_chars.append(char)
        return visible_chars

    def sync_scene_acquaintances(
        self,
        scene: Scene,
        characters: Mapping[str, Character],
    ) -> list[Character]:
        """建场或改局时，自动为同场互相可见的角色记录相识面具（不降级已知真身）。"""
        updated_map = {
            cid: char.model_copy(deep=True) for cid, char in characters.items()
        }
        changed_ids: set[str] = set()
        for observer_id in scene.active_participants():
            observer = updated_map.get(observer_id)
            if observer is None:
                continue
            for target_id in scene.visible_active_participants_for(observer_id):
                if target_id == observer_id:
                    continue
                target = updated_map.get(target_id)
                if target is None:
                    continue
                persona = self.active_persona(target, scene)
                current = observer.acquaintances.get(target_id)
                if current is None:
                    observer.acquaintances[target_id] = Acquaintance(
                        persona_id=persona.id,
                        knows_true_identity=persona.is_true_identity,
                    )
                    changed_ids.add(observer_id)
                elif not current.knows_true_identity:
                    if persona.is_true_identity:
                        observer.acquaintances[target_id] = Acquaintance(
                            persona_id=persona.id,
                            knows_true_identity=True,
                        )
                        changed_ids.add(observer_id)
                    elif current.persona_id != persona.id:
                        observer.acquaintances[target_id] = Acquaintance(
                            persona_id=persona.id,
                            knows_true_identity=False,
                        )
                        changed_ids.add(observer_id)
        return [updated_map[cid] for cid in sorted(changed_ids)]

    def sync_scene_truth_fact(
        self,
        scene: Scene,
    ) -> tuple[Fact | None, list[str]]:
        """将场景的 hidden_truth / secret_keywords 同步为场景作用域 Fact。"""
        fact_id = f"fact_{scene.scene_id}_truth"
        existing = self._get_fact_safe(fact_id)
        truth_text = (scene.hidden_truth or "").strip()
        if not truth_text and not scene.secret_keywords:
            if existing is not None:
                return None, [fact_id]
            return None, []

        subject_ids: list[str] = []
        if scene.location_id is not None:
            subject_ids.append(scene.location_id)
        for pid in scene.participants:
            if pid not in subject_ids:
                subject_ids.append(pid)
        if not subject_ids:
            subject_ids.append(scene.scene_id)

        content = truth_text or "、".join(scene.secret_keywords)
        fact = Fact(
            id=fact_id,
            content=content,
            subject_ids=subject_ids,
            secrecy=existing.secrecy if existing is not None else "secret",
            known_by=list(existing.known_by) if existing is not None else [],
            known_by_factions=(
                list(existing.known_by_factions) if existing is not None else []
            ),
            scope_scene_id=scene.scene_id,
            keywords=list(scene.secret_keywords),
            critical=existing.critical if existing is not None else False,
            origin_event_ids=(
                list(existing.origin_event_ids) if existing is not None else []
            ),
            revealed_event_ids=(
                list(existing.revealed_event_ids)
                if existing is not None
                else []
            ),
            identity_target_character_id=(
                existing.identity_target_character_id
                if existing is not None
                else None
            ),
        )
        return fact, []

    # -------------------------------------------------------------- 观察者与安检
    def relevant_entity_ids(
        self,
        observer: Character | None,
        *,
        scene: Scene | None = None,
        extra_entity_ids: Iterable[str] = (),
    ) -> set[str]:
        entities: set[str] = {
            eid.strip() for eid in extra_entity_ids if eid and eid.strip()
        }
        if scene is not None:
            entities.add(scene.scene_id)
            if scene.location_id is not None:
                entities.add(scene.location_id)
                for ancestor_id in self._ancestor_location_ids(scene.location_id):
                    entities.add(ancestor_id)
            for pid in scene.participants:
                entities.add(pid)
                for fid in self.factions_of_character_ids(pid):
                    entities.add(fid)
                for iid in self._held_item_ids(pid):
                    entities.add(iid)
                participant = self._get_character_safe(pid)
                if (
                    participant is not None
                    and participant.location_id is not None
                ):
                    entities.add(participant.location_id)

        if observer is not None:
            entities.add(observer.id)
            if observer.location_id is not None:
                entities.add(observer.location_id)
                for ancestor_id in self._ancestor_location_ids(
                    observer.location_id
                ):
                    entities.add(ancestor_id)
            for fid in self.factions_of_character_ids(observer.id):
                entities.add(fid)
            for iid in self._held_item_ids(observer.id):
                entities.add(iid)
            entities.update(observer.relationships.keys())
            entities.update(observer.acquaintances.keys())
        return entities

    def security_spec_for(
        self,
        observer: Character | None,
        *,
        scene: Scene | None = None,
        extra_entity_ids: Iterable[str] = (),
        active_audience_only: bool = False,
        include_all_non_public: bool = False,
    ) -> ObserverSecuritySpec:
        """计算观察者 A 的五项作用域隔离规约，复杂度仅与相关实体成正比。"""
        observer_id = observer.id if observer is not None else None
        observer_factions = (
            self.factions_of_character_ids(observer_id)
            if observer_id is not None
            else set()
        )
        audience_chars: list[Character] = []
        if active_audience_only and scene is not None:
            for cid in scene.active_participants():
                char = self._get_character_safe(cid)
                if char is not None:
                    audience_chars.append(char)

        relevant = self.relevant_entity_ids(
            observer,
            scene=scene,
            extra_entity_ids=extra_entity_ids,
        )

        # 汇总候选 Fact（当前场景 + 相关实体 + critical + 已公开 Fact）
        candidate_facts: dict[str, Fact] = {}
        if scene is not None:
            for fact in self._facts_for_scene(scene.scene_id):
                candidate_facts[fact.id] = fact
        for fact in self._facts_for_subjects(relevant):
            candidate_facts[fact.id] = fact
        for fact in self._critical_facts():
            candidate_facts[fact.id] = fact
        if include_all_non_public and observer is None:
            for fact in self._facts_list():
                if fact.secrecy != "public":
                    candidate_facts[fact.id] = fact
        for fact in self.public_facts():
            candidate_facts[fact.id] = fact

        allowed: list[str] = []
        forbidden: list[str] = []

        # 对于全场广播通道（如裁判广播结果），当且仅当全员都知晓该 Fact 时允许出现
        def audience_knows(fact: Fact) -> bool:
            if fact.secrecy == "public":
                return True
            if active_audience_only and audience_chars:
                return all(
                    self.knows(member.id, fact) for member in audience_chars
                )
            return self.knows(
                observer_id,
                fact,
                observer_factions=observer_factions,
            )

        for fact in candidate_facts.values():
            clauses = split_fact_clauses(fact.content)
            all_terms = [*clauses, *fact.keywords]
            if audience_knows(fact):
                allowed.extend(all_terms)
            else:
                if (
                    scene is not None
                    and fact.scope_scene_id == scene.scene_id
                ) or fact.critical:
                    forbidden.extend(all_terms)
                else:
                    # 关联实体但非本场/非 critical 的事实：阻断关键词与完整正文，
                    # 避免短句误伤正常日常描写
                    forbidden.append(fact.content)
                    forbidden.extend(fact.keywords)

        # 4. 未识破真名（及对未察觉者隐匿角色的化名/真名）
        forbidden_true_names = self._compute_forbidden_true_names(
            observer=observer,
            scene=scene,
            relevant_entities=relevant,
            active_audience_only=active_audience_only,
            audience_chars=audience_chars,
        )

        # 5. 本场及 A 参与过场景中的他人 private_thought（无需扫全盘所有场景）
        forbidden_thoughts: list[str] = []
        if observer is not None:
            if scene is not None:
                forbidden_thoughts.extend(
                    self._context.other_private_thoughts(
                        scene, exclude_character_id=observer.id
                    )
                )
            for participated in self._scenes_of_participant(observer.id):
                if scene is not None and participated.scene_id == scene.scene_id:
                    continue
                forbidden_thoughts.extend(
                    self._context.other_private_thoughts(
                        participated, exclude_character_id=observer.id
                    )
                )

        return ObserverSecuritySpec(
            allowed_phrases=tuple(_dedupe(allowed)),
            forbidden_phrases=tuple(_dedupe(forbidden)),
            forbidden_true_names=tuple(_dedupe(forbidden_true_names)),
            forbidden_private_thoughts=tuple(_dedupe(forbidden_thoughts)),
        )

    def _compute_forbidden_true_names(
        self,
        *,
        observer: Character | None,
        scene: Scene | None,
        relevant_entities: set[str],
        active_audience_only: bool,
        audience_chars: list[Character],
    ) -> list[str]:
        observer_id = observer.id if observer is not None else None
        candidate_char_ids: set[str] = set()
        if scene is not None:
            candidate_char_ids.update(scene.participants)
        if observer is not None:
            candidate_char_ids.update(observer.acquaintances.keys())
        for eid in relevant_entities:
            if eid.startswith("char_"):
                candidate_char_ids.add(eid)
        if self._repo is not None:
            candidate_char_ids.update(self._repo.disguised_character_ids)
        else:
            for char in self._state.list_characters():
                if len(char.personas) > 1:
                    candidate_char_ids.add(char.id)

        forbidden_names: list[str] = []
        for cid in sorted(candidate_char_ids):
            if observer_id is not None and cid == observer_id:
                continue
            target = self._get_character_safe(cid)
            if target is None:
                continue
            true_name = target.true_persona().display_name
            active_persona = self.active_persona(target, scene)

            if observer is None:
                if active_audience_only and audience_chars:
                    # 若当前在场观众中仍有非知情者，不得暴露真名或隐匿存在
                    in_scene_hidden = bool(
                        scene is not None and scene.is_hidden_presence(cid)
                    )
                    aware_ids = (
                        scene.hidden_aware_ids(cid)
                        if scene is not None
                        else set()
                    )
                    for member in audience_chars:
                        if member.id == cid:
                            continue
                        if in_scene_hidden and member.id not in aware_ids:
                            forbidden_names.append(true_name)
                            forbidden_names.append(active_persona.display_name)
                            break
                        if not self._observer_knows_true_name(
                            member, target, scene
                        ):
                            forbidden_names.append(true_name)
                            break
                else:
                    # 公开文本（世界/公告/选角）：隐匿与化名角色真名均保护
                    if scene is not None and scene.is_hidden_presence(cid):
                        forbidden_names.append(true_name)
                        forbidden_names.append(active_persona.display_name)
                    elif len(target.personas) > 1 or (
                        scene is not None and not active_persona.is_true_identity
                    ):
                        # 无公开身份事实时保护真实身份不外泄
                        identity_facts = [
                            fact
                            for fact in self._facts_for_subjects([cid])
                            if fact.identity_target_character_id == cid
                            and fact.secrecy == "public"
                        ]
                        if not identity_facts and (
                            scene is not None
                            and not active_persona.is_true_identity
                        ):
                            forbidden_names.append(true_name)
                continue

            # 具名观察者视角
            if scene is not None and scene.is_hidden_presence(cid):
                aware_ids = scene.hidden_aware_ids(cid)
                if observer.id not in aware_ids:
                    forbidden_names.append(true_name)
                    forbidden_names.append(active_persona.display_name)
                    continue

            if not self._observer_knows_true_name(observer, target, scene):
                forbidden_names.append(true_name)

        return forbidden_names

    def _observer_knows_true_name(
        self,
        observer: Character,
        target: Character,
        scene: Scene | None,
    ) -> bool:
        acq = observer.acquaintances.get(target.id)
        if acq is not None:
            return acq.knows_true_identity
        # 若同场以真身出现且非隐匿，可视为知晓真名（向后兼容未落盘同步的单测场景）
        if scene is not None and target.id in scene.visible_active_participants_for(
            observer.id
        ):
            return self.active_persona(target, scene).is_true_identity
        if target.id in observer.relationships and len(target.personas) == 1:
            return True
        # 只有单个真身、从未隐藏过身份的普通角色不作为伪装真名禁词
        return len(target.personas) == 1

    def assert_observer_text_safe(
        self,
        text: str,
        observer: Character | None,
        *,
        scene: Scene | None = None,
        extra_entity_ids: Iterable[str] = (),
        allowed_phrases: Iterable[str] = (),
        forbidden_private_thoughts: Iterable[str] = (),
        active_audience_only: bool = False,
        include_all_non_public: bool = False,
        precomputed_spec: ObserverSecuritySpec | None = None,
        location: str = "文本",
    ) -> ObserverSecuritySpec:
        spec = (
            precomputed_spec
            if precomputed_spec is not None
            else self.security_spec_for(
                observer,
                scene=scene,
                extra_entity_ids=extra_entity_ids,
                active_audience_only=active_audience_only,
                include_all_non_public=include_all_non_public,
            )
        )
        merged_allowed = _dedupe([*allowed_phrases, *spec.allowed_phrases])
        self._assert_phrases_not_leaked(
            text,
            spec.forbidden_phrases,
            merged_allowed,
            location=location,
        )
        self._assert_true_names_not_leaked(
            text,
            spec.forbidden_true_names,
            merged_allowed,
            location=location,
        )
        all_thoughts = _dedupe(
            [*spec.forbidden_private_thoughts, *forbidden_private_thoughts]
        )
        for thought in all_thoughts:
            if contains_secret(text, thought):
                raise ContextIsolationError(
                    f"{location}即将泄露他人的 private_thought"
                )
        return spec

    @staticmethod
    def _assert_phrases_not_leaked(
        text: str,
        forbidden_phrases: Iterable[str],
        allowed_phrases: Iterable[str],
        *,
        location: str,
    ) -> None:
        normalized_text = normalize_secret_text(text)
        normalized_allowed = {
            norm
            for norm in (normalize_secret_text(item) for item in allowed_phrases)
            if norm
        }
        for phrase in forbidden_phrases:
            needle = normalize_secret_text(phrase)
            if not needle or needle in normalized_allowed:
                continue
            if needle not in normalized_text:
                continue
            if any(
                needle in item and item in normalized_text
                for item in normalized_allowed
            ):
                continue
            raise ContextIsolationError(
                f"{location}即将泄露未授权的秘密事实：{phrase[:16]}…"
            )

    @staticmethod
    def _assert_true_names_not_leaked(
        text: str,
        forbidden_true_names: Iterable[str],
        allowed_phrases: Iterable[str],
        *,
        location: str,
    ) -> None:
        normalized_text = normalize_secret_text(text)
        normalized_allowed = {
            norm
            for norm in (normalize_secret_text(item) for item in allowed_phrases)
            if norm
        }
        for name in forbidden_true_names:
            needle = normalize_secret_text(name)
            if not needle or needle in normalized_allowed:
                continue
            if needle in normalized_text:
                raise ContextIsolationError(
                    f"{location}即将泄露未识破角色的真实身份或隐匿存在：{name}"
                )

    # -------------------------------------------------------------- 角色视角投影
    def build_character_knowledge(
        self,
        character_id: str,
    ) -> CharacterKnowledgeResponse:
        character = self._get_character_safe(character_id)
        if character is None:
            raise FileNotFoundError(f"角色不存在：{character_id}")
        factions = self.factions_of_character_ids(character.id)
        known_facts: list[KnownFactView] = []
        for fact in self._facts_list():
            source = self.know_source(
                character.id,
                fact,
                observer_factions=factions,
            )
            if source is not None:
                known_facts.append(KnownFactView(fact=fact, source=source))

        acquaintances: list[AcquaintanceView] = []
        for target_id, acq in sorted(character.acquaintances.items()):
            target = self._get_character_safe(target_id)
            if target is None:
                continue
            persona = target.persona_by_id(acq.persona_id) or target.true_persona()
            true_persona = target.true_persona()
            perceived_name = (
                true_persona.display_name
                if acq.knows_true_identity
                else persona.display_name
            )
            acquaintances.append(
                AcquaintanceView(
                    character_id=target_id,
                    perceived_name=perceived_name,
                    persona_id=persona.id,
                    appearance=persona.appearance,
                    cover_story=persona.cover_story,
                    knows_true_identity=acq.knows_true_identity,
                    true_name=(
                        true_persona.display_name
                        if acq.knows_true_identity
                        else None
                    ),
                )
            )

        return CharacterKnowledgeResponse(
            character_id=character.id,
            character_name=character.immutable_core.name,
            known_facts=known_facts,
            acquaintances=acquaintances,
        )

    # ------------------------------------------------------------------ 内部读取包装
    def _facts_list(self) -> list[Fact]:
        if self._repo is not None:
            return self._repo.list_facts()
        return self._state.list_facts()

    def _facts_for_scene(self, scene_id: str) -> list[Fact]:
        if self._repo is not None:
            return self._repo.facts_for_scene(scene_id)
        return [
            fact
            for fact in self._state.list_facts()
            if fact.scope_scene_id == scene_id
        ]

    def _facts_for_subjects(self, subject_ids: Iterable[str]) -> list[Fact]:
        targets = set(subject_ids)
        if not targets:
            return []
        if self._repo is not None:
            return self._repo.facts_for_subjects(targets)
        return [
            fact
            for fact in self._state.list_facts()
            if set(fact.subject_ids) & targets
        ]

    def _critical_facts(self) -> list[Fact]:
        if self._repo is not None:
            return self._repo.critical_facts()
        return [fact for fact in self._state.list_facts() if fact.critical]

    def _get_character_safe(self, character_id: str) -> Character | None:
        if self._repo is not None:
            try:
                return self._repo.get_character(character_id)
            except FileNotFoundError:
                return None
        try:
            return self._state.load_character(character_id)
        except FileNotFoundError:
            return None

    def _get_fact_safe(self, fact_id: str) -> Fact | None:
        if self._repo is not None:
            try:
                return self._repo.get_fact(fact_id)
            except FileNotFoundError:
                return None
        try:
            return self._state.load_fact(fact_id)
        except FileNotFoundError:
            return None

    def _ancestor_location_ids(self, location_id: str) -> tuple[str, ...]:
        if self._repo is not None:
            return tuple(
                loc.id for loc in self._repo.ancestor_locations(location_id)
            )
        locations = {loc.id: loc for loc in self._state.list_locations()}
        ancestors: list[str] = []
        seen = {location_id}
        cursor = locations.get(location_id)
        while cursor is not None and cursor.parent_id is not None:
            pid = cursor.parent_id
            if pid in seen:
                break
            seen.add(pid)
            ancestors.append(pid)
            cursor = locations.get(pid)
        return tuple(ancestors)

    def _held_item_ids(self, character_id: str) -> tuple[str, ...]:
        if self._repo is not None:
            return tuple(self._repo.items_by_holder.get(character_id, ()))
        return tuple(
            item.id
            for item in self._state.list_items()
            if item.holder_character_id == character_id
        )

    def _scenes_of_participant(self, character_id: str) -> list[Scene]:
        if self._repo is not None:
            return self._repo.scenes_of_participant(character_id)
        return [
            sc
            for sc in self._state.list_scenes()
            if character_id in sc.participants
        ]
