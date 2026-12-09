"""V1.7 M18 事实账本（Fact）与身份面具（Persona / Acquaintance）Schema。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.schemas.common import (
    CharacterId,
    EntityId,
    EventId,
    FactId,
    FactionId,
    NonEmptyStr,
    PersonaId,
    SceneId,
    StrictModel,
    TrimmedStr,
)

Secrecy = Literal["secret", "restricted", "public"]


def _dedupe_strs(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


class Persona(StrictModel):
    """角色在世界中的一种身份表象；每个角色恰好有一个 is_true_identity=True。"""

    id: PersonaId
    display_name: NonEmptyStr
    appearance: TrimmedStr | None = None
    cover_story: TrimmedStr | None = None
    is_true_identity: bool = False


class Acquaintance(StrictModel):
    """某角色视角下对另一角色的相识记录。"""

    persona_id: PersonaId
    knows_true_identity: bool = False


class ParticipantOption(StrictModel):
    """单场戏中某位参与者的出场面具与隐匿配置。"""

    persona_id: PersonaId | None = None
    hidden_presence: bool = False
    aware_character_ids: list[CharacterId] = Field(default_factory=list)

    @model_validator(mode="after")
    def _dedupe_aware(self) -> ParticipantOption:
        if self.aware_character_ids:
            object.__setattr__(
                self,
                "aware_character_ids",
                _dedupe_strs(self.aware_character_ids),
            )
        return self


class Fact(StrictModel):
    """带可见范围与传播历史的客观事实条目（唯一秘密账本）。"""

    id: FactId
    content: NonEmptyStr
    subject_ids: list[EntityId] = Field(min_length=1)
    secrecy: Secrecy = "secret"
    known_by: list[CharacterId] = Field(default_factory=list)
    known_by_factions: list[FactionId] = Field(default_factory=list)
    scope_scene_id: SceneId | None = None
    keywords: list[NonEmptyStr] = Field(default_factory=list)
    critical: bool = False
    origin_event_ids: list[EventId] = Field(default_factory=list)
    revealed_event_ids: list[EventId] = Field(default_factory=list)
    # 若该事实属于“某角色伪装/化名的真实身份”（如“岩枭就是萧炎”），记录对应角色 ID，
    # 便于揭示或公开化时自动同步 acquaintances[target].knows_true_identity。
    identity_target_character_id: CharacterId | None = None

    @model_validator(mode="after")
    def _normalize_lists(self) -> Fact:
        subjects = _dedupe_strs(self.subject_ids)
        if not subjects:
            raise ValueError("subject_ids 至少需要包含一个有效实体 ID")
        object.__setattr__(self, "subject_ids", subjects)
        object.__setattr__(self, "known_by", _dedupe_strs(self.known_by))
        object.__setattr__(
            self,
            "known_by_factions",
            _dedupe_strs(self.known_by_factions),
        )
        object.__setattr__(self, "keywords", _dedupe_strs(self.keywords))
        object.__setattr__(
            self,
            "origin_event_ids",
            _dedupe_strs(self.origin_event_ids),
        )
        object.__setattr__(
            self,
            "revealed_event_ids",
            _dedupe_strs(self.revealed_event_ids),
        )
        return self


class FactRevealProposal(StrictModel):
    """结算时裁判/复盘建议的知晓扩散单：提示作者哪位角色得知了某条事实。"""

    fact_id: FactId
    fact_content: NonEmptyStr
    character_ids: list[CharacterId] = Field(default_factory=list)
    reason: NonEmptyStr


class CreateFactRequest(StrictModel):
    id: FactId | None = None
    content: NonEmptyStr
    subject_ids: list[EntityId] = Field(min_length=1)
    secrecy: Secrecy = "secret"
    known_by: list[CharacterId] = Field(default_factory=list)
    known_by_factions: list[FactionId] = Field(default_factory=list)
    scope_scene_id: SceneId | None = None
    keywords: list[NonEmptyStr] = Field(default_factory=list)
    critical: bool = False
    origin_event_ids: list[EventId] = Field(default_factory=list)
    revealed_event_ids: list[EventId] = Field(default_factory=list)
    identity_target_character_id: CharacterId | None = None


class FactPatch(StrictModel):
    content: NonEmptyStr | None = None
    subject_ids: list[EntityId] | None = None
    secrecy: Secrecy | None = None
    known_by: list[CharacterId] | None = None
    known_by_factions: list[FactionId] | None = None
    scope_scene_id: SceneId | None = None
    clear_scope_scene_id: bool = False
    keywords: list[NonEmptyStr] | None = None
    critical: bool | None = None
    identity_target_character_id: CharacterId | None = None
    clear_identity_target: bool = False


class RevealFactRequest(StrictModel):
    character_ids: list[CharacterId] = Field(default_factory=list)
    faction_ids: list[FactionId] = Field(default_factory=list)
    event_id: EventId | None = None
    sync_identity_acquaintance: bool = True


class PublicizeFactRequest(StrictModel):
    confirm: bool = False


class PublicizeFactResponse(StrictModel):
    fact: Fact
    requires_confirmation: bool = False
    summary: NonEmptyStr
    updated_characters: list[CharacterId] = Field(default_factory=list)


class DeleteFactResponse(StrictModel):
    deleted: bool = True
    fact_id: FactId


class KnownFactView(StrictModel):
    fact: Fact
    source: Literal["public", "direct", "faction"]


class AcquaintanceView(StrictModel):
    character_id: CharacterId
    perceived_name: NonEmptyStr
    persona_id: PersonaId
    appearance: TrimmedStr | None = None
    cover_story: TrimmedStr | None = None
    knows_true_identity: bool
    true_name: NonEmptyStr | None = None


class CharacterKnowledgeResponse(StrictModel):
    character_id: CharacterId
    character_name: NonEmptyStr
    known_facts: list[KnownFactView] = Field(default_factory=list)
    acquaintances: list[AcquaintanceView] = Field(default_factory=list)
