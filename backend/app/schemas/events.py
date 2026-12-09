"""V1.7 M19 全局事件库、主观记忆指针与分层摘要 Schema。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.schemas.common import (
    ArcId,
    CharacterId,
    EntityId,
    EventId,
    FactId,
    LocationId,
    NonEmptyStr,
    SceneId,
    StrictModel,
    SummaryId,
    VolumeId,
)
from app.schemas.usage import UsageSummary

MAX_EVENTS_PER_CHUNK = 200
MAX_PINNED_MEMORIES = 12
MAX_CORE_COMMITMENTS = 5

WorldEventKind = Literal[
    "scene_summary",
    "scene_beat",
    "daily",
    "sim_step",
    "divine",
    "breakthrough",
    "death",
    "item_transfer",
    "faction_change",
    "legacy_memory",
    "commitment",
    "summary",
]

SummaryScope = Literal["character", "arc", "volume"]


def _dedupe_list(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


class WorldEvent(StrictModel):
    """全局事件库单条客观事件（按 200 条分块存储于 events/chunk_NNNNNN.json）。"""

    id: EventId
    day: int = Field(ge=1)
    kind: WorldEventKind
    summary: NonEmptyStr
    location_id: LocationId | None = None
    participant_ids: list[CharacterId] = Field(default_factory=list)
    entity_tags: list[EntityId] = Field(default_factory=list)
    importance: int = Field(default=3, ge=1, le=5)
    visible_to: list[CharacterId] | None = None
    fact_ids: list[FactId] = Field(default_factory=list)
    source_scene_id: SceneId | None = None
    arc_id: ArcId | None = None

    @model_validator(mode="after")
    def _normalize_lists(self) -> WorldEvent:
        object.__setattr__(
            self, "participant_ids", _dedupe_list(self.participant_ids)
        )
        object.__setattr__(self, "entity_tags", _dedupe_list(self.entity_tags))
        object.__setattr__(self, "fact_ids", _dedupe_list(self.fact_ids))
        if self.visible_to is not None:
            object.__setattr__(self, "visible_to", _dedupe_list(self.visible_to))
        return self


class EventChunk(StrictModel):
    """events/chunk_NNNNNN.json：单块最多 200 条事件，整块原子覆盖。"""

    chunk_index: int = Field(ge=1)
    events: list[WorldEvent] = Field(
        default_factory=list,
        max_length=MAX_EVENTS_PER_CHUNK,
    )

    @model_validator(mode="after")
    def _unique_event_ids(self) -> EventChunk:
        ids = [event.id for event in self.events]
        if len(ids) != len(set(ids)):
            raise ValueError(f"chunk_{self.chunk_index:06d} 中存在重复事件 ID")
        return self


class MemoryRef(StrictModel):
    """角色记忆指针：事件 ID + 角色主观解读 + 主观重要度 + 钉住标记。"""

    event_id: EventId
    note: NonEmptyStr
    importance: int = Field(default=3, ge=1, le=5)
    pinned: bool = False


class SummaryNode(StrictModel):
    """分层记忆摘要节点（summaries/sum_*.json）。"""

    id: SummaryId
    scope: SummaryScope = "character"
    owner_character_id: CharacterId | None = None
    arc_id: ArcId | None = None
    volume_id: VolumeId | None = None
    day_start: int = Field(ge=1)
    day_end: int = Field(ge=1)
    covered_event_ids: list[EventId] = Field(default_factory=list)
    content: NonEmptyStr
    event_id: EventId | None = None

    @model_validator(mode="after")
    def _validate_summary(self) -> SummaryNode:
        if self.day_end < self.day_start:
            raise ValueError("day_end 不能早于 day_start")
        if self.scope == "character" and self.owner_character_id is None:
            raise ValueError("character 作用域摘要必须指定 owner_character_id")
        object.__setattr__(
            self, "covered_event_ids", _dedupe_list(self.covered_event_ids)
        )
        return self


class CharacterMemoryView(StrictModel):
    """前端 X 光记忆面板展示用单条记忆视图。"""

    event_id: EventId
    note: NonEmptyStr
    importance: int = Field(ge=1, le=5)
    pinned: bool
    day: int | None = None
    kind: WorldEventKind | None = None
    summary: str | None = None
    covered_by_summary_id: SummaryId | None = None


class CharacterMemoriesResponse(StrictModel):
    character_id: CharacterId
    core_commitments: list[str] = Field(default_factory=list)
    memories: list[CharacterMemoryView] = Field(default_factory=list)
    summaries: list[SummaryNode] = Field(default_factory=list)
    pinned_count: int = 0
    max_pinned: int = MAX_PINNED_MEMORIES


class MemoryRefPatch(StrictModel):
    note: NonEmptyStr | None = None
    importance: int | None = Field(default=None, ge=1, le=5)
    pinned: bool | None = None


class CommitmentsPutRequest(StrictModel):
    core_commitments: list[NonEmptyStr] = Field(
        default_factory=list,
        max_length=MAX_CORE_COMMITMENTS,
    )


class EventListResponse(StrictModel):
    events: list[WorldEvent] = Field(default_factory=list)
    total: int = 0


class WorldRulesSummaryDraftResponse(StrictModel):
    character_rules_summary: NonEmptyStr
    usage: UsageSummary | None = None
