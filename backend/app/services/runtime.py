"""服务容器：集中构建与注入各业务服务。"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings, get_settings
from app.core.context_builder import ContextBuilder
from app.core.llm_gateway import LLMGateway
from app.core.pricing_table import PricingTable
from app.core.state_manager import StateManager
from app.core.usage_tracker import UsageTracker
from app.core.world_repository import WorldRepository
from app.services.assist_service import AssistService
from app.services.daily_service import DailyService
from app.services.history_service import HistoryService
from app.services.import_service import ImportService
from app.services.knowledge_service import KnowledgeService
from app.services.lore_service import LoreService
from app.services.memory_service import MemoryService
from app.services.narrative_service import NarrativeService
from app.services.prompt_service import PromptService
from app.services.proposal_service import ProposalService
from app.services.rules_service import RulesService
from app.services.scene_locks import SceneLocks
from app.services.settle_service import SettleService
from app.services.stage_service import StageService
from app.services.template_service import TemplateService
from app.services.workbench_service import WorkbenchService
from app.services.world_sim_service import WorldSimService
from app.services.writer_service import WriterService


@dataclass(frozen=True)
class Services:
    state: StateManager
    repo: WorldRepository
    context: ContextBuilder
    gateway: LLMGateway
    locks: SceneLocks
    usage: UsageTracker
    history: HistoryService
    knowledge: KnowledgeService
    lore: LoreService
    memory: MemoryService
    narrative: NarrativeService
    proposals: ProposalService
    rules: RulesService
    templates: TemplateService
    prompts: PromptService
    assist: AssistService
    stage: StageService
    settle: SettleService
    daily: DailyService
    world_sim: WorldSimService
    workbench: WorkbenchService
    importer: ImportService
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
    repo = WorldRepository(resolved_state)
    resolved_state.attach_repository(repo)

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
    knowledge = KnowledgeService(
        state=resolved_state,
        repo=repo,
        context=resolved_context,
    )
    lore = LoreService(
        state=resolved_state,
        context=resolved_context,
        repo=repo,
        knowledge=knowledge,
    )
    memory = MemoryService(
        state=resolved_state,
        repo=repo,
        knowledge=knowledge,
        context=resolved_context,
        gateway=resolved_gateway,
        settings=resolved_settings,
    )
    rules = RulesService(
        state=resolved_state,
        repo=repo,
        settings=resolved_settings,
    )
    templates = TemplateService(
        state=resolved_state,
        history=history,
        settings=resolved_settings,
        context=resolved_context,
    )
    prompts = PromptService(state=resolved_state, context=resolved_context)
    narrative = NarrativeService(
        state=resolved_state,
        locks=locks,
        context=resolved_context,
        repo=repo,
        knowledge=knowledge,
        memory=memory,
        gateway=resolved_gateway,
        usage=usage,
        history=history,
    )
    proposals = ProposalService(
        state=resolved_state,
        locks=locks,
        context=resolved_context,
        repo=repo,
        knowledge=knowledge,
        memory=memory,
        history=history,
    )
    world_sim = WorldSimService(
        state=resolved_state,
        context=resolved_context,
        gateway=resolved_gateway,
        locks=locks,
        usage=usage,
        history=history,
        lore=lore,
        repo=repo,
        knowledge=knowledge,
        memory=memory,
        proposals=proposals,
        settings=resolved_settings,
    )

    return Services(
        state=resolved_state,
        repo=repo,
        context=resolved_context,
        gateway=resolved_gateway,
        locks=locks,
        usage=usage,
        history=history,
        knowledge=knowledge,
        lore=lore,
        memory=memory,
        narrative=narrative,
        proposals=proposals,
        rules=rules,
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
            repo=repo,
            knowledge=knowledge,
            memory=memory,
            rules=rules,
        ),
        settle=SettleService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
            usage=usage,
            history=history,
            lore=lore,
            repo=repo,
            knowledge=knowledge,
            memory=memory,
        ),
        daily=DailyService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
            usage=usage,
            history=history,
            lore=lore,
            repo=repo,
            knowledge=knowledge,
            memory=memory,
        ),
        world_sim=world_sim,
        workbench=WorkbenchService(state=resolved_state, repo=repo),
        importer=ImportService(
            state=resolved_state,
            locks=locks,
            context=resolved_context,
            gateway=resolved_gateway,
            repo=repo,
            knowledge=knowledge,
            usage=usage,
            history=history,
            settings=resolved_settings,
        ),
        writer=WriterService(
            state=resolved_state,
            context=resolved_context,
            gateway=resolved_gateway,
            locks=locks,
            usage=usage,
            history=history,
            lore=lore,
            repo=repo,
            knowledge=knowledge,
        ),
    )
