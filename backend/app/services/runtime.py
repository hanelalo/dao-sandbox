"""服务容器：集中构建与注入各业务服务。"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings, get_settings
from app.core.context_builder import ContextBuilder
from app.core.llm_gateway import LLMGateway
from app.core.state_manager import StateManager
from app.services.daily_service import DailyService
from app.services.scene_locks import SceneLocks
from app.services.settle_service import SettleService
from app.services.stage_service import StageService
from app.services.writer_service import WriterService


@dataclass(frozen=True)
class Services:
    state: StateManager
    context: ContextBuilder
    gateway: LLMGateway
    locks: SceneLocks
    stage: StageService
    settle: SettleService
    daily: DailyService
    writer: WriterService


def build_services(
    *,
    settings: Settings | None = None,
    state: StateManager | None = None,
    context: ContextBuilder | None = None,
    gateway: LLMGateway | None = None,
) -> Services:
    resolved_state = state
    if resolved_state is None:
        resolved_settings = settings or get_settings()
        resolved_state = StateManager(resolved_settings.data_dir)

    resolved_context = context or ContextBuilder()
    resolved_gateway = gateway
    if resolved_gateway is None:
        resolved_gateway = LLMGateway(settings=settings or get_settings())

    locks = SceneLocks()
    return Services(
        state=resolved_state,
        context=resolved_context,
        gateway=resolved_gateway,
        locks=locks,
        stage=StageService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
        ),
        settle=SettleService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
        ),
        daily=DailyService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
        ),
        writer=WriterService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
        ),
    )
