"""服务容器：集中构建与注入各业务服务。"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings, get_settings
from app.core.context_builder import ContextBuilder
from app.core.llm_gateway import LLMGateway
from app.core.pricing_table import PricingTable
from app.core.state_manager import StateManager
from app.core.usage_tracker import UsageTracker
from app.services.assist_service import AssistService
from app.services.daily_service import DailyService
from app.services.history_service import HistoryService
from app.services.lore_service import LoreService
from app.services.prompt_service import PromptService
from app.services.scene_locks import SceneLocks
from app.services.settle_service import SettleService
from app.services.stage_service import StageService
from app.services.template_service import TemplateService
from app.services.writer_service import WriterService


@dataclass(frozen=True)
class Services:
    state: StateManager
    context: ContextBuilder
    gateway: LLMGateway
    locks: SceneLocks
    usage: UsageTracker
    history: HistoryService
    lore: LoreService
    templates: TemplateService
    prompts: PromptService
    assist: AssistService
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
    resolved_settings = settings or get_settings()
    resolved_state = state
    if resolved_state is None:
        resolved_state = StateManager(resolved_settings.data_dir)

    resolved_context = context or ContextBuilder(
        override_dir=resolved_state.prompts_dir
    )
    if resolved_context.override_dir is None:
        resolved_context.override_dir = resolved_state.prompts_dir.resolve()
        resolved_context.reload_prompts()

    pricing = PricingTable(resolved_settings.pricing_file)
    usage = UsageTracker(state=resolved_state, pricing=pricing)

    resolved_gateway = gateway
    if resolved_gateway is None:
        resolved_gateway = LLMGateway(
            settings=resolved_settings,
            usage_tracker=usage,
        )
    else:
        # FakeGateway / 测试替身也可选择记录 usage。
        resolved_gateway.usage_tracker = usage

    locks = SceneLocks()
    history = HistoryService(
        state=resolved_state,
        settings=resolved_settings,
        context=resolved_context,
    )
    lore = LoreService(state=resolved_state, context=resolved_context)
    templates = TemplateService(
        state=resolved_state,
        history=history,
        settings=resolved_settings,
        context=resolved_context,
    )
    prompts = PromptService(state=resolved_state, context=resolved_context)

    return Services(
        state=resolved_state,
        context=resolved_context,
        gateway=resolved_gateway,
        locks=locks,
        usage=usage,
        history=history,
        lore=lore,
        templates=templates,
        prompts=prompts,
        assist=AssistService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            usage=usage,
        ),
        stage=StageService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
            usage=usage,
            history=history,
            lore=lore,
        ),
        settle=SettleService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
            usage=usage,
            history=history,
            lore=lore,
        ),
        daily=DailyService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
            usage=usage,
            history=history,
            lore=lore,
        ),
        writer=WriterService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
            usage=usage,
            history=history,
            lore=lore,
        ),
    )
