"""V1.7 世界底座实体 Schema：境界体系、地点树、势力、关键物品与分页模型。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.agenda import Agenda, coerce_agenda
from app.schemas.character import Character, CharacterTier
from app.schemas.common import (
    CharacterId,
    FactionId,
    ItemId,
    LocationId,
    NonEmptyStr,
    RealmId,
    StrictModel,
    TrimmedStr,
)

LocationKind = Literal[
    "continent",
    "region",
    "nation",
    "city",
    "site",
    "building",
    "realm_space",
]

FactionRelation = Literal[
    "allied",
    "friendly",
    "neutral",
    "rival",
    "hostile",
    "vassal",
    "suzerain",
]

ItemKind = Literal[
    "flame",
    "technique",
    "skill",
    "pill",
    "artifact",
    "material",
    "treasure",
    "other",
]


class RealmStage(StrictModel):
    """境界内的细分子阶 / 星级（如“一星” ~ “九星”）。"""

    name: NonEmptyStr


class Realm(StrictModel):
    """力量体系中的单个大境界。"""

    id: RealmId
    name: NonEmptyStr
    order: int = Field(ge=0)
    stages: list[RealmStage] = Field(default_factory=list)
    breakthrough_rule: TrimmedStr | None = None


class PowerSystem(StrictModel):
    """全书有序境界阶梯与越阶规则。"""

    name: NonEmptyStr
    realms: list[Realm] = Field(min_length=1)
    cross_realm_rule: NonEmptyStr

    @model_validator(mode="after")
    def _validate_realms_order(self) -> PowerSystem:
        seen_ids: set[str] = set()
        prev_order: int | None = None
        for realm in self.realms:
            if realm.id in seen_ids:
                raise ValueError(f"PowerSystem 存在重复的境界 ID：{realm.id}")
            seen_ids.add(realm.id)
            if prev_order is not None and realm.order <= prev_order:
                raise ValueError(
                    "PowerSystem.realms 的 order 必须严格递增："
                    f"{prev_order} -> {realm.order}"
                )
            prev_order = realm.order
        return self

    def realm_by_id(self, realm_id: str) -> Realm | None:
        for realm in self.realms:
            if realm.id == realm_id:
                return realm
        return None

    def format_realm_label(
        self,
        realm_id: str,
        stage_index: int | None = None,
    ) -> str:
        realm = self.realm_by_id(realm_id)
        if realm is None:
            return realm_id
        if stage_index is not None and 0 <= stage_index < len(realm.stages):
            return f"{realm.name}·{realm.stages[stage_index].name}"
        return realm.name


class Location(StrictModel):
    """地域节点：支持层级树、控制势力与相邻路程天数。"""

    id: LocationId
    name: NonEmptyStr
    kind: LocationKind = "site"
    parent_id: LocationId | None = None
    description: NonEmptyStr
    controlled_by: FactionId | None = None
    adjacent: dict[LocationId, int] = Field(default_factory=dict)
    danger_level: int = Field(default=0, ge=0, le=5)
    tags: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_location(self) -> Location:
        if self.parent_id == self.id:
            raise ValueError(f"Location {self.id} 的 parent_id 不能指向自身")
        if self.id in self.adjacent:
            raise ValueError(f"Location {self.id} 的 adjacent 不能包含自身")
        for target_id, days in self.adjacent.items():
            if days < 1:
                raise ValueError(
                    f"Location {self.id} 到 {target_id} 的路程天数必须 >= 1"
                )
        return self


class FactionMember(StrictModel):
    """势力成员条目；成员关系以 Faction.members 为唯一事实来源。"""

    character_id: CharacterId
    rank: NonEmptyStr
    public: bool = True


class FactionStrength(StrictModel):
    """势力实力评估。"""

    top_realm_id: RealmId | None = None
    size_level: int = Field(default=1, ge=1, le=5)
    summary: TrimmedStr = ""


class Faction(StrictModel):
    """势力实体：组织、成员、敌友关系与议程。"""

    id: FactionId
    name: NonEmptyStr
    description: NonEmptyStr
    hq_location_id: LocationId | None = None
    members: list[FactionMember] = Field(default_factory=list)
    strength: FactionStrength = Field(default_factory=FactionStrength)
    relations: dict[FactionId, FactionRelation] = Field(default_factory=dict)
    agenda: Agenda | None = None
    tags: list[NonEmptyStr] = Field(default_factory=list)

    @field_validator("agenda", mode="before")
    @classmethod
    def _coerce_faction_agenda(cls, value: Any) -> Any:
        return coerce_agenda(value)

    @model_validator(mode="after")
    def _validate_faction(self) -> Faction:
        member_ids = [member.character_id for member in self.members]
        if len(member_ids) != len(set(member_ids)):
            raise ValueError(f"Faction {self.id} 成员列表存在重复角色")
        if self.id in self.relations:
            raise ValueError(f"Faction {self.id} 的 relations 不能包含自身")
        return self


class Item(StrictModel):
    """关键物品实体；持有关系以 Item.holder_character_id 为唯一事实来源。"""

    id: ItemId
    name: NonEmptyStr
    kind: ItemKind = "other"
    grade: TrimmedStr | None = None
    unique: bool = False
    holder_character_id: CharacterId | None = None
    location_id: LocationId | None = None
    public_description: NonEmptyStr
    effects: list[NonEmptyStr] = Field(default_factory=list)
    provenance_event_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_item_placement(self) -> Item:
        if (
            self.holder_character_id is not None
            and self.location_id is not None
        ):
            raise ValueError(
                f"Item {self.id} 不能同时设置 holder_character_id 与 location_id"
            )
        return self


# ---------------------------------------------------------------------------
# 请求 / 补丁 / 分页响应模型
# ---------------------------------------------------------------------------


class CreateLocationRequest(StrictModel):
    id: LocationId | None = None
    name: NonEmptyStr
    kind: LocationKind = "site"
    parent_id: LocationId | None = None
    description: NonEmptyStr
    controlled_by: FactionId | None = None
    adjacent: dict[LocationId, int] = Field(default_factory=dict)
    danger_level: int = Field(default=0, ge=0, le=5)
    tags: list[NonEmptyStr] = Field(default_factory=list)


class LocationPatch(StrictModel):
    name: NonEmptyStr | None = None
    kind: LocationKind | None = None
    parent_id: LocationId | None = None
    description: NonEmptyStr | None = None
    controlled_by: FactionId | None = None
    adjacent: dict[LocationId, int] | None = None
    danger_level: int | None = Field(default=None, ge=0, le=5)
    tags: list[NonEmptyStr] | None = None


class DeleteLocationResponse(StrictModel):
    deleted: bool = True
    location_id: LocationId
    migrated_to: LocationId | None = None


class CreateFactionRequest(StrictModel):
    id: FactionId | None = None
    name: NonEmptyStr
    description: NonEmptyStr
    hq_location_id: LocationId | None = None
    members: list[FactionMember] = Field(default_factory=list)
    strength: FactionStrength = Field(default_factory=FactionStrength)
    relations: dict[FactionId, FactionRelation] = Field(default_factory=dict)
    agenda: Agenda | None = None
    tags: list[NonEmptyStr] = Field(default_factory=list)

    @field_validator("agenda", mode="before")
    @classmethod
    def _coerce_create_agenda(cls, value: Any) -> Any:
        return coerce_agenda(value)


class FactionPatch(StrictModel):
    name: NonEmptyStr | None = None
    description: NonEmptyStr | None = None
    hq_location_id: LocationId | None = None
    members: list[FactionMember] | None = None
    strength: FactionStrength | None = None
    relations: dict[FactionId, FactionRelation] | None = None
    agenda: Agenda | None = None
    clear_agenda: bool = False
    tags: list[NonEmptyStr] | None = None

    @field_validator("agenda", mode="before")
    @classmethod
    def _coerce_patch_agenda(cls, value: Any) -> Any:
        return coerce_agenda(value)


class DeleteFactionResponse(StrictModel):
    deleted: bool = True
    faction_id: FactionId


class CreateItemRequest(StrictModel):
    id: ItemId | None = None
    name: NonEmptyStr
    kind: ItemKind = "other"
    grade: TrimmedStr | None = None
    unique: bool = False
    holder_character_id: CharacterId | None = None
    location_id: LocationId | None = None
    public_description: NonEmptyStr
    effects: list[NonEmptyStr] = Field(default_factory=list)
    provenance_event_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_placement(self) -> CreateItemRequest:
        if (
            self.holder_character_id is not None
            and self.location_id is not None
        ):
            raise ValueError("不能同时设置 holder_character_id 与 location_id")
        return self


class ItemPatch(StrictModel):
    name: NonEmptyStr | None = None
    kind: ItemKind | None = None
    grade: TrimmedStr | None = None
    unique: bool | None = None
    holder_character_id: CharacterId | None = None
    location_id: LocationId | None = None
    public_description: NonEmptyStr | None = None
    effects: list[NonEmptyStr] | None = None
    provenance_event_ids: list[str] | None = None
    confirm_transfer: bool = False


class DeleteItemResponse(StrictModel):
    deleted: bool = True
    item_id: ItemId


class CharacterPageResponse(StrictModel):
    items: list[Character]
    total: int = Field(ge=0)
    next_cursor: str | None = None


class MinimalCharacterDraft(StrictModel):
    """extra 级路人 / 群演的最小创建草稿。"""

    id: CharacterId | None = None
    name: NonEmptyStr
    location: NonEmptyStr
    location_id: LocationId | None = None
    description: NonEmptyStr
    tier_level: CharacterTier = "extra"
