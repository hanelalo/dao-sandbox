"""所有 Schema 共用的基础类型与 ID 约束。"""

from __future__ import annotations

import re
from typing import Annotated, TypedDict

from pydantic import BaseModel, ConfigDict, StringConstraints

# 存档中的实体 ID 只允许 ASCII 字母、数字与下划线，天然阻断路径穿越。
CHARACTER_ID_RE = re.compile(r"^char_[A-Za-z0-9_]+$")
SCENE_ID_RE = re.compile(r"^scene_[A-Za-z0-9_]+$")
CLOCK_ID_RE = re.compile(r"^clk_[A-Za-z0-9_]+$")
OPPORTUNITY_ID_RE = re.compile(r"^opp_[A-Za-z0-9_]+$")
RUMOR_ID_RE = re.compile(r"^rumor_[A-Za-z0-9_]+$")
TIMELINE_ID_RE = re.compile(r"^timeline_[A-Za-z0-9_]+$")
CHAPTER_ID_RE = re.compile(r"^chapter_[A-Za-z0-9_]+$")
POV_ID_RE = re.compile(r"^(omniscient|char_[A-Za-z0-9_]+)$")
LORE_ID_RE = re.compile(r"^lore_[a-z0-9_]{1,64}$")
PRESET_ID_RE = re.compile(r"^preset_[A-Za-z0-9_]+$")
LOCATION_ID_RE = re.compile(r"^loc_[a-z0-9_]+$")
FACTION_ID_RE = re.compile(r"^fac_[a-z0-9_]+$")
ITEM_ID_RE = re.compile(r"^item_[a-z0-9_]+$")
REALM_ID_RE = re.compile(r"^realm_[a-z0-9_]+$")
FACT_ID_RE = re.compile(r"^fact_[A-Za-z0-9_]+$")
PERSONA_ID_RE = re.compile(r"^psn_[A-Za-z0-9_]+$")
EVENT_ID_RE = re.compile(r"^evt_[A-Za-z0-9_]+$")
SUMMARY_ID_RE = re.compile(r"^sum_[A-Za-z0-9_]+$")
ARC_ID_RE = re.compile(r"^arc_[A-Za-z0-9_]+$")
VOLUME_ID_RE = re.compile(r"^vol_[A-Za-z0-9_]+$")
COMMITMENT_ID_RE = re.compile(r"^cmt_[A-Za-z0-9_]+$")
THREAD_ID_RE = re.compile(r"^thr_[A-Za-z0-9_]+$")
PROPOSAL_ID_RE = re.compile(r"^prop_[A-Za-z0-9_]+$")
HOOK_ID_RE = re.compile(r"^hook_[A-Za-z0-9_]+$")
ENTITY_ID_RE = re.compile(
    r"^(char|loc|fac|item|fact|realm|scene)_[A-Za-z0-9_]+$"
)
TEMPLATE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
# 注意：Pydantic 使用 Rust regex，不支持 look-around；服务层额外拒绝 `..`。
BRANCH_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/-]{0,254}$")
PROMPT_NAME_RE = re.compile(r"^[a-z_]+\.j2$")
SCHEMA_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
TrimmedStr = Annotated[str, StringConstraints(strip_whitespace=True)]

CharacterId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=CHARACTER_ID_RE.pattern),
]
SceneId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=SCENE_ID_RE.pattern),
]
ClockId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=CLOCK_ID_RE.pattern),
]
OpportunityId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=OPPORTUNITY_ID_RE.pattern),
]
RumorId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=RUMOR_ID_RE.pattern),
]
TimelineId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=TIMELINE_ID_RE.pattern),
]
ChapterId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=CHAPTER_ID_RE.pattern),
]
PovId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=POV_ID_RE.pattern),
]
LoreId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=LORE_ID_RE.pattern),
]
PresetId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=PRESET_ID_RE.pattern),
]
LocationId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=LOCATION_ID_RE.pattern),
]
FactionId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=FACTION_ID_RE.pattern),
]
ItemId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=ITEM_ID_RE.pattern),
]
RealmId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=REALM_ID_RE.pattern),
]
FactId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=FACT_ID_RE.pattern),
]
PersonaId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=PERSONA_ID_RE.pattern),
]
EventId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=EVENT_ID_RE.pattern),
]
SummaryId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=SUMMARY_ID_RE.pattern),
]
ArcId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=ARC_ID_RE.pattern),
]
VolumeId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=VOLUME_ID_RE.pattern),
]
CommitmentId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=COMMITMENT_ID_RE.pattern),
]
ThreadId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=THREAD_ID_RE.pattern),
]
ProposalId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=PROPOSAL_ID_RE.pattern),
]
HookId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=HOOK_ID_RE.pattern),
]
EntityId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=ENTITY_ID_RE.pattern),
]
TemplateId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=TEMPLATE_ID_RE.pattern),
]
BranchName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=BRANCH_NAME_RE.pattern),
]


class StrictModel(BaseModel):
    """存档与 Agent I/O 的统一基类：拒绝未知字段，赋值时也重新校验。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class ChatMessage(TypedDict):
    role: str
    content: str
