"""V2.0 M24 大世界工作台与 AI 设定批量导入路由。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import ServicesDep
from app.schemas.character import CharacterTier
from app.schemas.lore_import import (
    ImportCommitRequest,
    ImportCommitResponse,
    ImportExtractRequest,
    ImportExtractResponse,
)
from app.schemas.workbench import (
    EntityReferencesResponse,
    FactionGraphResponse,
    InboxResponse,
    LocationMapResponse,
    RelationGraphResponse,
    SearchEntityKind,
    WorkbenchSearchResponse,
)

router = APIRouter(prefix="/api/workbench", tags=["workbench"])


@router.get("/search", response_model=WorkbenchSearchResponse)
def search_entities(
    services: ServicesDep,
    q: str = "",
    kinds: Annotated[list[SearchEntityKind] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> WorkbenchSearchResponse:
    return services.workbench.search(q=q, kinds=kinds, limit=limit)


@router.get(
    "/references/{kind}/{entity_id}",
    response_model=EntityReferencesResponse,
)
def get_entity_references(
    kind: SearchEntityKind,
    entity_id: str,
    services: ServicesDep,
) -> EntityReferencesResponse:
    return services.workbench.entity_references(kind, entity_id)


@router.get("/relations/graph", response_model=RelationGraphResponse)
def get_relation_graph(
    services: ServicesDep,
    faction_id: str | None = None,
    location_id: str | None = None,
    arc_id: str | None = None,
    tier: Annotated[CharacterTier | None, Query()] = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=300)] = 80,
) -> RelationGraphResponse:
    return services.workbench.relation_graph(
        faction_id=faction_id,
        location_id=location_id,
        arc_id=arc_id,
        tier=tier,
        q=q,
        limit=limit,
    )


@router.get("/factions/graph", response_model=FactionGraphResponse)
def get_faction_graph(services: ServicesDep) -> FactionGraphResponse:
    return services.workbench.faction_graph()


@router.get("/locations/map", response_model=LocationMapResponse)
def get_location_map(services: ServicesDep) -> LocationMapResponse:
    return services.workbench.location_map()


@router.get("/inbox", response_model=InboxResponse)
def get_inbox(services: ServicesDep) -> InboxResponse:
    return services.workbench.inbox()


@router.post("/import/extract", response_model=ImportExtractResponse)
async def extract_lore_import(
    request: ImportExtractRequest,
    services: ServicesDep,
) -> ImportExtractResponse:
    return await services.importer.extract(request)


@router.post("/import/commit", response_model=ImportCommitResponse)
async def commit_lore_import(
    request: ImportCommitRequest,
    services: ServicesDep,
) -> ImportCommitResponse:
    return await services.importer.commit(request)
