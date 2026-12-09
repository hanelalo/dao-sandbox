"""V2.0 M24 AI 设定批量导入 Schema：分块抽取、去重合并、引用解析与单事务落盘。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.schemas.character import CharacterTier
from app.schemas.common import (
    CharacterId,
    FactionId,
    LocationId,
    NonEmptyStr,
    RealmId,
    StrictModel,
    TrimmedStr,
)
from app.schemas.entities import FactionRelation, ItemKind, LocationKind
from app.schemas.usage import UsageSummary

ImportAction = Literal["create", "reuse_existing"]


# ------------------------------------------------------------------ LLM 分块输出
class ExtractedLocationDraft(StrictModel):
    name: NonEmptyStr
    kind: LocationKind = "site"
    parent_name: TrimmedStr | None = None
    controlled_by_name: TrimmedStr | None = None
    adjacent_names: dict[str, int] = Field(default_factory=dict)
    danger_level: int = Field(default=1, ge=0, le=5)
    description: NonEmptyStr
    tags: list[NonEmptyStr] = Field(default_factory=list)


class ExtractedFactionMemberDraft(StrictModel):
    character_name: NonEmptyStr
    rank: NonEmptyStr = "成员"
    public: bool = True


class ExtractedFactionDraft(StrictModel):
    name: NonEmptyStr
    description: NonEmptyStr
    hq_location_name: TrimmedStr | None = None
    size_level: int = Field(default=3, ge=1, le=5)
    top_realm_name: TrimmedStr | None = None
    strength_summary: TrimmedStr = "综合实力稳健"
    members: list[ExtractedFactionMemberDraft] = Field(default_factory=list)
    relations: dict[str, FactionRelation] = Field(default_factory=dict)
    tags: list[NonEmptyStr] = Field(default_factory=list)


class ExtractedItemDraft(StrictModel):
    name: NonEmptyStr
    kind: ItemKind = "other"
    grade: TrimmedStr | None = None
    unique: bool = False
    holder_name: TrimmedStr | None = None
    location_name: TrimmedStr | None = None
    public_description: NonEmptyStr
    effects: list[NonEmptyStr] = Field(default_factory=list)


class ExtractedRelationshipDraft(StrictModel):
    target_name: NonEmptyStr
    trust: int = Field(default=0, ge=-100, le=100)
    impression: NonEmptyStr = "初识"


class ExtractedCharacterDraft(StrictModel):
    name: NonEmptyStr
    tier_level: CharacterTier = "major"
    location_name: TrimmedStr = "未知地域"
    origin: NonEmptyStr = "来历不详"
    core_obsession: NonEmptyStr = "追求大道"
    identity: NonEmptyStr = "江湖修士"
    temperament: NonEmptyStr = "沉稳克制"
    abilities: list[NonEmptyStr] = Field(default_factory=list)
    traits: list[NonEmptyStr] = Field(default_factory=list)
    realm_name: TrimmedStr | None = None
    stage_index: int | None = Field(default=None, ge=0)
    subjective_worldview: NonEmptyStr = "实力为尊，步步为营。"
    current_goal: NonEmptyStr = "稳固修为，打探局势。"
    relationships: list[ExtractedRelationshipDraft] = Field(default_factory=list)


class ExtractedSecretFactDraft(StrictModel):
    content: NonEmptyStr
    subject_names: list[NonEmptyStr] = Field(default_factory=list)
    known_by_names: list[NonEmptyStr] = Field(default_factory=list)
    keywords: list[NonEmptyStr] = Field(default_factory=list)
    critical: bool = False


class ImportChunkExtraction(StrictModel):
    """单块设定文本的结构化抽取输出（FAST_MODEL）。"""

    locations: list[ExtractedLocationDraft] = Field(default_factory=list)
    factions: list[ExtractedFactionDraft] = Field(default_factory=list)
    items: list[ExtractedItemDraft] = Field(default_factory=list)
    characters: list[ExtractedCharacterDraft] = Field(default_factory=list)
    secret_facts: list[ExtractedSecretFactDraft] = Field(default_factory=list)


# ------------------------------------------------------------------ 审阅 / 落盘草稿
class ImportLocationItem(StrictModel):
    draft_id: LocationId
    selected: bool = True
    action: ImportAction = "create"
    existing_id: LocationId | None = None
    name: NonEmptyStr
    kind: LocationKind = "site"
    parent_id: LocationId | None = None
    parent_name: TrimmedStr | None = None
    controlled_by: FactionId | None = None
    controlled_by_name: TrimmedStr | None = None
    adjacent: dict[LocationId, int] = Field(default_factory=dict)
    danger_level: int = Field(default=1, ge=0, le=5)
    description: NonEmptyStr
    tags: list[NonEmptyStr] = Field(default_factory=list)


class ImportFactionMemberItem(StrictModel):
    character_id: CharacterId | None = None
    character_name: NonEmptyStr
    rank: NonEmptyStr = "成员"
    public: bool = True


class ImportFactionItem(StrictModel):
    draft_id: FactionId
    selected: bool = True
    action: ImportAction = "create"
    existing_id: FactionId | None = None
    name: NonEmptyStr
    description: NonEmptyStr
    hq_location_id: LocationId | None = None
    hq_location_name: TrimmedStr | None = None
    size_level: int = Field(default=3, ge=1, le=5)
    top_realm_id: RealmId | None = None
    strength_summary: TrimmedStr = "综合实力稳健"
    members: list[ImportFactionMemberItem] = Field(default_factory=list)
    relations: dict[FactionId, FactionRelation] = Field(default_factory=dict)
    tags: list[NonEmptyStr] = Field(default_factory=list)


class ImportItemItem(StrictModel):
    draft_id: str
    selected: bool = True
    action: ImportAction = "create"
    existing_id: str | None = None
    name: NonEmptyStr
    kind: ItemKind = "other"
    grade: TrimmedStr | None = None
    unique: bool = False
    holder_character_id: CharacterId | None = None
    holder_name: TrimmedStr | None = None
    location_id: LocationId | None = None
    location_name: TrimmedStr | None = None
    public_description: NonEmptyStr
    effects: list[NonEmptyStr] = Field(default_factory=list)


class ImportCharacterRelItem(StrictModel):
    target_id: CharacterId | None = None
    target_name: NonEmptyStr
    trust: int = Field(default=0, ge=-100, le=100)
    impression: NonEmptyStr = "初识"


class ImportCharacterItem(StrictModel):
    draft_id: CharacterId
    selected: bool = True
    action: ImportAction = "create"
    existing_id: CharacterId | None = None
    name: NonEmptyStr
    tier_level: CharacterTier = "major"
    location_id: LocationId | None = None
    location_name: NonEmptyStr = "未知地域"
    origin: NonEmptyStr = "来历不详"
    core_obsession: NonEmptyStr = "追求大道"
    identity: NonEmptyStr = "江湖修士"
    temperament: NonEmptyStr = "沉稳克制"
    abilities: list[NonEmptyStr] = Field(default_factory=list)
    traits: list[NonEmptyStr] = Field(default_factory=list)
    realm_id: RealmId | None = None
    realm_name: TrimmedStr | None = None
    stage_index: int | None = Field(default=None, ge=0)
    subjective_worldview: NonEmptyStr = "实力为尊，步步为营。"
    current_goal: NonEmptyStr = "稳固修为，打探局势。"
    relationships: list[ImportCharacterRelItem] = Field(default_factory=list)


class ImportFactItem(StrictModel):
    draft_id: str
    selected: bool = True
    content: NonEmptyStr
    subject_ids: list[str] = Field(default_factory=list)
    subject_names: list[NonEmptyStr] = Field(default_factory=list)
    known_by: list[CharacterId] = Field(default_factory=list)
    known_by_names: list[NonEmptyStr] = Field(default_factory=list)
    keywords: list[NonEmptyStr] = Field(default_factory=list)
    critical: bool = False


class ImportDraft(StrictModel):
    locations: list[ImportLocationItem] = Field(default_factory=list)
    factions: list[ImportFactionItem] = Field(default_factory=list)
    items: list[ImportItemItem] = Field(default_factory=list)
    characters: list[ImportCharacterItem] = Field(default_factory=list)
    facts: list[ImportFactItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ImportExtractRequest(StrictModel):
    raw_text: NonEmptyStr
    chunk_size: int | None = Field(default=None, ge=500, le=12000)
    start_chunk_index: int = Field(default=0, ge=0)
    max_calls: int | None = Field(default=None, ge=1, le=100)
    existing_draft: ImportDraft | None = None


class ImportExtractResponse(StrictModel):
    draft: ImportDraft
    total_chunks: int
    processed_chunks: int
    next_chunk_index: int
    completed: bool
    calls_used: int
    budget_limit: int
    usage: UsageSummary | None = None


class ImportCommitRequest(StrictModel):
    draft: ImportDraft


class ImportCommitResponse(StrictModel):
    created_locations: int = 0
    created_factions: int = 0
    created_items: int = 0
    created_characters: int = 0
    created_facts: int = 0
    reused_count: int = 0
    commit_sha: str | None = None
