"""V1.7 M18 事实账本（Fact）CRUD、知晓扩散与公开化确认路由。"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from fastapi import APIRouter, status

from app.api.deps import ServicesDep
from app.core.state_manager import StateError, StateWrites
from app.schemas.character import Character
from app.schemas.common import FACT_ID_RE
from app.schemas.knowledge import (
    Acquaintance,
    CreateFactRequest,
    DeleteFactResponse,
    Fact,
    FactPatch,
    PublicizeFactRequest,
    PublicizeFactResponse,
    RevealFactRequest,
    Secrecy,
)
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
    ResourceNotFoundError,
)
from app.services.runtime import Services

router = APIRouter(prefix="/api/facts", tags=["facts"])


def _require_valid_fact_id(fact_id: str) -> None:
    if not FACT_ID_RE.fullmatch(fact_id):
        raise InvalidOperationError(f"非法事实 ID：{fact_id}")


def _generate_fact_id(existing_ids: set[str]) -> str:
    for _ in range(32):
        candidate = f"fact_{uuid.uuid4().hex[:8]}"
        if candidate not in existing_ids:
            return candidate
    raise RuntimeError("无法生成唯一 Fact ID")


def _load_fact_or_404(services: Services, fact_id: str) -> Fact:
    _require_valid_fact_id(fact_id)
    try:
        return services.repo.get_fact(fact_id)
    except FileNotFoundError as exc:
        raise ResourceNotFoundError(f"事实不存在：{fact_id}") from exc


def _sync_identity_knowers(
    services: Services,
    fact: Fact,
    *,
    extra_character_ids: Sequence[str] = (),
    extra_faction_ids: Sequence[str] = (),
) -> list[Character]:
    target_id = fact.identity_target_character_id
    if target_id is None:
        return []
    try:
        target = services.repo.get_character(target_id)
    except FileNotFoundError:
        return []

    knower_ids: set[str] = set(fact.known_by) | set(extra_character_ids)
    for fac_id in set(fact.known_by_factions) | set(extra_faction_ids):
        try:
            fac = services.repo.get_faction(fac_id)
        except FileNotFoundError:
            continue
        knower_ids.update(member.character_id for member in fac.members)

    true_psn = target.true_persona()
    updated_chars: list[Character] = []
    for cid in sorted(knower_ids):
        if cid == target_id:
            continue
        try:
            char = services.repo.get_character(cid)
        except FileNotFoundError:
            continue
        cur = char.acquaintances.get(target_id)
        if cur is not None and cur.knows_true_identity:
            continue
        next_acqs = dict(char.acquaintances)
        next_acqs[target_id] = Acquaintance(
            persona_id=cur.persona_id if cur is not None else true_psn.id,
            knows_true_identity=True,
        )
        updated_chars.append(
            char.model_copy(update={"acquaintances": next_acqs})
        )
    return updated_chars


@router.get("", response_model=list[Fact])
async def list_facts(
    services: ServicesDep,
    secrecy: Secrecy | None = None,
    subject_id: str | None = None,
    scene_id: str | None = None,
    critical: bool | None = None,
) -> list[Fact]:
    if subject_id is not None:
        facts = services.repo.facts_for_subjects([subject_id])
    elif scene_id is not None:
        facts = services.repo.facts_for_scene(scene_id)
    else:
        facts = services.repo.list_facts()

    result: list[Fact] = []
    for fact in facts:
        if secrecy is not None and fact.secrecy != secrecy:
            continue
        if scene_id is not None and fact.scope_scene_id != scene_id:
            continue
        if critical is not None and fact.critical != critical:
            continue
        result.append(fact)
    return result


@router.post("", response_model=Fact, status_code=status.HTTP_201_CREATED)
async def create_fact(
    request: CreateFactRequest,
    services: ServicesDep,
) -> Fact:
    async with services.locks.write_lock():
        existing_ids = {item.id for item in services.repo.list_facts()}
        if request.id is not None:
            if request.id in existing_ids:
                raise OperationConflictError(f"事实 ID 已存在：{request.id}")
            fact_id = request.id
        else:
            fact_id = _generate_fact_id(existing_ids)

        fact = Fact(
            id=fact_id,
            content=request.content,
            subject_ids=list(request.subject_ids),
            secrecy=request.secrecy,
            known_by=list(request.known_by),
            known_by_factions=list(request.known_by_factions),
            scope_scene_id=request.scope_scene_id,
            keywords=list(request.keywords),
            critical=request.critical,
            origin_event_ids=list(request.origin_event_ids),
            revealed_event_ids=list(request.revealed_event_ids),
            identity_target_character_id=request.identity_target_character_id,
        )
        world = services.repo.get_world()
        services.history.ensure_repo()
        try:
            services.state.commit(StateWrites(facts=[fact]))
        except StateError as exc:
            raise InvalidOperationError(str(exc)) from exc
        services.history.commit(
            "create_fact",
            summary=fact.content[:40],
            day=world.clock.current_day,
        )
        return fact


@router.get("/{fact_id}", response_model=Fact)
async def get_fact(fact_id: str, services: ServicesDep) -> Fact:
    return _load_fact_or_404(services, fact_id)


@router.patch("/{fact_id}", response_model=Fact)
async def patch_fact(
    fact_id: str,
    patch: FactPatch,
    services: ServicesDep,
) -> Fact:
    async with services.locks.write_lock():
        current = _load_fact_or_404(services, fact_id)
        if (
            "secrecy" in patch.model_fields_set
            and patch.secrecy == "public"
            and current.secrecy != "public"
        ):
            raise InvalidOperationError(
                "将事实公开化必须通过 POST /api/facts/{id}/publicize 走审批确认流程，"
                "禁止直接 PATCH 为 public"
            )

        data = current.model_dump(mode="python")
        for field_name in patch.model_fields_set:
            if field_name in {"clear_scope_scene_id", "clear_identity_target"}:
                continue
            value = getattr(patch, field_name)
            if value is not None or field_name in {
                "scope_scene_id",
                "identity_target_character_id",
            }:
                data[field_name] = value
        if patch.clear_scope_scene_id:
            data["scope_scene_id"] = None
        if patch.clear_identity_target:
            data["identity_target_character_id"] = None

        updated = Fact.model_validate(data)
        world = services.repo.get_world()
        services.history.ensure_repo()
        try:
            services.state.commit(StateWrites(facts=[updated]))
        except StateError as exc:
            raise InvalidOperationError(str(exc)) from exc
        services.history.commit(
            "update_fact",
            summary=updated.content[:40],
            day=world.clock.current_day,
        )
        return updated


@router.delete("/{fact_id}", response_model=DeleteFactResponse)
async def delete_fact(
    fact_id: str,
    services: ServicesDep,
) -> DeleteFactResponse:
    async with services.locks.write_lock():
        target = _load_fact_or_404(services, fact_id)
        world = services.repo.get_world()
        services.history.ensure_repo()
        try:
            services.state.commit(StateWrites(delete_fact_ids=[fact_id]))
        except StateError as exc:
            raise InvalidOperationError(str(exc)) from exc
        services.history.commit(
            "delete_fact",
            summary=target.content[:40],
            day=world.clock.current_day,
        )
        return DeleteFactResponse(deleted=True, fact_id=fact_id)


@router.post("/{fact_id}/reveal", response_model=Fact)
async def reveal_fact(
    fact_id: str,
    request: RevealFactRequest,
    services: ServicesDep,
) -> Fact:
    """将事实向指定角色/势力扩散，secret 自动转为 restricted；可选同步识破真身。"""
    async with services.locks.write_lock():
        current = _load_fact_or_404(services, fact_id)
        known_by = list(current.known_by)
        for cid in request.character_ids:
            if cid not in known_by:
                known_by.append(cid)
        known_factions = list(current.known_by_factions)
        for fid in request.faction_ids:
            if fid not in known_factions:
                known_factions.append(fid)
        revealed_events = list(current.revealed_event_ids)
        if request.event_id is not None and request.event_id not in revealed_events:
            revealed_events.append(request.event_id)

        next_secrecy: Secrecy = current.secrecy
        if next_secrecy == "secret" and (known_by or known_factions):
            next_secrecy = "restricted"

        updated = Fact.model_validate(
            {
                **current.model_dump(mode="python"),
                "secrecy": next_secrecy,
                "known_by": known_by,
                "known_by_factions": known_factions,
                "revealed_event_ids": revealed_events,
            }
        )
        updated_chars = (
            _sync_identity_knowers(
                services,
                updated,
                extra_character_ids=list(request.character_ids),
                extra_faction_ids=list(request.faction_ids),
            )
            if request.sync_identity_acquaintance
            else []
        )

        world = services.repo.get_world()
        services.history.ensure_repo()
        try:
            services.state.commit(
                StateWrites(facts=[updated], characters=updated_chars)
            )
        except StateError as exc:
            raise InvalidOperationError(str(exc)) from exc
        services.history.commit(
            "reveal_fact",
            summary=updated.content[:40],
            day=world.clock.current_day,
        )
        return updated


@router.post("/{fact_id}/publicize", response_model=PublicizeFactResponse)
async def publicize_fact(
    fact_id: str,
    request: PublicizeFactRequest,
    services: ServicesDep,
) -> PublicizeFactResponse:
    """将事实公开化（confirm=false 返回确认预览，confirm=true 落盘生效）。"""
    async with services.locks.write_lock():
        current = _load_fact_or_404(services, fact_id)
        if not request.confirm:
            return PublicizeFactResponse(
                fact=current,
                requires_confirmation=True,
                summary=(
                    f"确认将事实「{current.content[:30]}」公开化？"
                    "公开后所有角色上下文、日常快进、传闻与成文将不再把它视为秘密。"
                ),
                updated_characters=[],
            )

        updated = current.model_copy(update={"secrecy": "public"})
        updated_chars: list[Character] = []
        if updated.identity_target_character_id is not None:
            target_id = updated.identity_target_character_id
            for char in services.repo.list_characters():
                if char.id == target_id:
                    continue
                cur = char.acquaintances.get(target_id)
                if cur is not None and not cur.knows_true_identity:
                    next_acqs = dict(char.acquaintances)
                    next_acqs[target_id] = Acquaintance(
                        persona_id=cur.persona_id,
                        knows_true_identity=True,
                    )
                    updated_chars.append(
                        char.model_copy(update={"acquaintances": next_acqs})
                    )

        world = services.repo.get_world()
        services.history.ensure_repo()
        try:
            services.state.commit(
                StateWrites(facts=[updated], characters=updated_chars)
            )
        except StateError as exc:
            raise InvalidOperationError(str(exc)) from exc
        services.history.commit(
            "publicize_fact",
            summary=updated.content[:40],
            day=world.clock.current_day,
        )
        return PublicizeFactResponse(
            fact=updated,
            requires_confirmation=False,
            summary="事实已公开化。",
            updated_characters=[char.id for char in updated_chars],
        )
