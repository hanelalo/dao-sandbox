"""V1.5 Lorebook：匹配、预算、写入安检、隔离与 API。"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.core.context_builder import ContextBuilder
from app.core.state_manager import StateManager
from app.main import create_app
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    DailyBriefOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
)
from app.schemas.api import CreateSceneRequest
from app.schemas.lore import Lorebook, LoreEntry
from app.schemas.scene import HiddenOpportunity, Scene
from app.schemas.world import World
from app.services.errors import InvalidOperationError, ResourceNotFoundError
from app.services.lore_service import LoreService
from app.services.runtime import build_services
from tests.fakes import FakeGateway


def _entry(
    entry_id: str,
    *,
    keywords: list[str],
    content: str,
    visibility: str = "public",
    priority: int = 0,
    enabled: bool = True,
) -> LoreEntry:
    return LoreEntry.model_validate(
        {
            "id": entry_id,
            "title": f"标题 {entry_id}",
            "keywords": keywords,
            "content": content,
            "visibility": visibility,
            "priority": priority,
            "enabled": enabled,
        }
    )


def test_matching_priority_budget_and_visibility() -> None:
    entries = [
        _entry("lore_low", keywords=["剑"], content="低优先", priority=1),
        _entry("lore_high", keywords=["剑"], content="高优先", priority=9),
        _entry(
            "lore_secret",
            keywords=["剑"],
            content="仅裁判",
            visibility="referee_only",
            priority=100,
        ),
        _entry(
            "lore_disabled",
            keywords=["剑"],
            content="禁用",
            enabled=False,
            priority=100,
        ),
    ]
    public = LoreService.select_entries(
        entries,
        "剑光闪过",
        allow_referee_only=False,
    )
    assert [entry.id for entry in public] == ["lore_high", "lore_low"]

    referee = LoreService.select_entries(
        entries,
        "剑光闪过",
        allow_referee_only=True,
    )
    assert [entry.id for entry in referee] == [
        "lore_secret",
        "lore_high",
        "lore_low",
    ]

    limited = LoreService.select_entries(
        entries,
        "剑光闪过",
        allow_referee_only=False,
        max_entries=1,
    )
    assert [entry.id for entry in limited] == ["lore_high"]


def test_first_match_is_kept_even_over_budget() -> None:
    entries = [
        _entry(
            "lore_long",
            keywords=["剑"],
            content="字" * 3000,
            priority=10,
        ),
        _entry("lore_short", keywords=["剑"], content="短", priority=1),
    ]
    selected = LoreService.select_entries(
        entries,
        "剑",
        allow_referee_only=False,
        max_chars=10,
    )
    # 第一条超预算也保留；后续条目因预算不足被裁剪。
    assert [entry.id for entry in selected] == ["lore_long"]


def test_public_entry_rejects_hidden_opportunity_trigger_and_reward(
    temp_state: StateManager,
    world: World,
    scene: Scene,
) -> None:
    """B1：公开词条不得复述隐藏机缘的触发条件或奖励。"""
    service = LoreService(state=temp_state, context=ContextBuilder())
    opportunity = scene.hidden_opportunities[0]
    assert opportunity.id == "opp_1"
    bad_texts = [
        opportunity.trigger_condition,
        opportunity.reward,
        "只需观察石台角落，即可领悟剑意，解锁筑基瓶颈。",
    ]
    for content in bad_texts:
        with pytest.raises(InvalidOperationError):
            service.validate_entries(
                world,
                [scene],
                [_entry("lore_opp_content", keywords=["石台"], content=content)],
            )

    # title / keyword 同样是泄露面。
    bad_title = LoreEntry.model_validate(
        {
            "id": "lore_opp_title",
            "title": opportunity.reward,
            "keywords": ["石台"],
            "content": "无害内容",
        }
    )
    with pytest.raises(InvalidOperationError):
        service.validate_entries(world, [scene], [bad_title])

    bad_keyword = LoreEntry.model_validate(
        {
            "id": "lore_opp_keyword",
            "title": "石台机关",
            "keywords": [opportunity.trigger_condition],
            "content": "无害内容",
        }
    )
    with pytest.raises(InvalidOperationError):
        service.validate_entries(world, [scene], [bad_keyword])


async def test_tainted_public_lore_is_filtered_from_character_context(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    """B1 纵深防御：绕过写入安检的脏词条不得进入角色动态尾部。"""
    temp_state.save_scene(scene)
    temp_state.save_lorebook(
        Lorebook(
            entries=[
                _entry(
                    "lore_tainted",
                    keywords=["石台"],
                    content="领悟剑意，解锁筑基瓶颈",
                )
            ]
        )
    )
    handlers = {
        CharacterActionOutput: CharacterActionOutput(
            thought="先观察石室。",
            action_intent="缓步走向石室角落",
            speech="这里不对劲。",
        ),
        RefereeOutput: RefereeOutput(
            referee_result="石室角落的焦黑石碑微微发热。",
            state_diff=RefereeStateDiff(),
        ),
    }
    gateway = FakeGateway(handlers)  # type: ignore[arg-type]
    services = build_services(state=temp_state, gateway=gateway)
    events = [
        event
        async for event in services.stage.next_turn(
            scene.scene_id,
            forced_actor_id="char_lin",
        )
    ]
    assert events[-1].name == "turn_done"

    char_calls = gateway.calls_for(CharacterActionOutput)
    assert char_calls
    joined = char_calls[0].joined
    assert "领悟剑意，解锁筑基瓶颈" not in joined
    assert "标题 lore_tainted" not in joined


def test_referee_only_rejects_private_thought_in_title_and_keywords(
    temp_state: StateManager,
    world: World,
    scene: Scene,
) -> None:
    """B3：裁判模板会渲染词条 title，必须同样拦截他人内心。"""
    service = LoreService(state=temp_state, context=ContextBuilder())
    thought = scene.events[1].private_thought
    assert thought
    bad_title = LoreEntry.model_validate(
        {
            "id": "lore_thought_title",
            "title": thought,
            "keywords": ["内心"],
            "content": "无害内容",
            "visibility": "referee_only",
        }
    )
    with pytest.raises(InvalidOperationError, match="title"):
        service.validate_entries(world, [scene], [bad_title])

    bad_keyword = LoreEntry.model_validate(
        {
            "id": "lore_thought_keyword",
            "title": "裁判备注",
            "keywords": [thought],
            "content": "无害内容",
            "visibility": "referee_only",
        }
    )
    with pytest.raises(InvalidOperationError, match="keyword"):
        service.validate_entries(world, [scene], [bad_keyword])

    # Unicode 格式字符（零宽空格）不得绕过他人内心检查。
    zero_width_thought = f"{thought[:1]}​{thought[1:]}"
    bad_title_zero_width = LoreEntry.model_validate(
        {
            "id": "lore_thought_title_zw",
            "title": zero_width_thought,
            "keywords": ["内心"],
            "content": "无害内容",
            "visibility": "referee_only",
        }
    )
    with pytest.raises(InvalidOperationError, match="title"):
        service.validate_entries(world, [scene], [bad_title_zero_width])


def test_create_scene_revalidates_existing_lorebook(
    temp_state: StateManager,
) -> None:
    """F1：新场景落地前必须用“现有场景 + 新场景”重跑词条安检。"""
    temp_state.save_lorebook(
        Lorebook(
            entries=[
                _entry(
                    "lore_existing",
                    keywords=["石台"],
                    content="观察石台角落即可获得剑意",
                )
            ]
        )
    )
    services = build_services(state=temp_state, gateway=FakeGateway({}))

    # 合法场景不触发冲突；随后喊卡，避免新场景被 ACTIVE 冲突拦截。
    valid_scene = services.stage.create_scene(
        CreateSceneRequest(
            scene_id="scene_ok",
            mode="DUNGEON",
            location="别处",
            participants=["char_lin", "char_zhao"],
            initial_conflict="与秘境毫无关系的冲突。",
        )
    )
    valid_scene.status = "SETTLED"
    temp_state.save_scene(valid_scene)

    # 新场景的机缘 trigger/reward 让已存词条变成泄露源 → 422 且不落盘。
    with pytest.raises(InvalidOperationError):
        services.stage.create_scene(
            CreateSceneRequest(
                scene_id="scene_bad",
                mode="DUNGEON",
                location="石台",
                participants=["char_lin", "char_zhao"],
                initial_conflict="三人围住石台。",
                hidden_opportunities=[
                    HiddenOpportunity(
                        id="opp_new",
                        name="石碑机缘",
                        trigger_condition="观察石台角落",
                        reward="获得剑意",
                    )
                ],
            )
        )
    assert not temp_state.scene_path("scene_bad").exists()


def _normalized_entry(**overrides: object) -> LoreEntry:
    payload: dict[str, object] = {
        "id": "lore_norm",
        "title": "石台机关",
        "keywords": ["石台"],
        "content": "无害内容",
    }
    payload.update(overrides)
    return LoreEntry.model_validate(payload)


def test_public_entry_rejects_normalized_secret_variants(
    temp_state: StateManager,
    world: World,
    scene: Scene,
) -> None:
    """F2：拆分字段、空白、中英文标点、大小写都不得绕过隔离。"""
    service = LoreService(state=temp_state, context=ContextBuilder())
    variants = [
        # trigger 拆到 keyword + content
        _normalized_entry(
            keywords=["放弃争夺丹药"],
            content="并观察角落焦黑石碑",
        ),
        # reward 拆到 title + keyword + content
        _normalized_entry(
            title="领悟剑意，",
            keywords=["解锁"],
            content="筑基瓶颈",
        ),
        # 插入空白
        _normalized_entry(content="领悟 剑 意， 解锁 筑基 瓶颈"),
        # ASCII 逗号替代中文逗号
        _normalized_entry(content="领悟剑意,解锁筑基瓶颈"),
        # Unicode 格式字符（零宽空格/软连字符/BOM/word joiner）
        _normalized_entry(content="领悟剑​意，解锁筑基瓶颈"),
        _normalized_entry(content="领悟剑­意，解锁筑基瓶颈"),
        _normalized_entry(content="领悟剑﻿意，解锁筑基瓶颈"),
        _normalized_entry(content="领悟剑⁠意，解锁筑基瓶颈"),
    ]
    for entry in variants:
        with pytest.raises(InvalidOperationError):
            service.validate_entries(world, [scene], [entry])

    english_scene = Scene(
        scene_id="scene_english",
        mode="NORMAL",
        location="Stone Hall",
        participants=["char_lin"],
        initial_conflict="A sealed hall.",
        hidden_opportunities=[
            HiddenOpportunity(
                id="opp_en",
                name="Secret Sigil",
                trigger_condition="Observe the Stone Corner",
                reward="Unlock Foundation Bottleneck",
            )
        ],
    )
    with pytest.raises(InvalidOperationError):
        service.validate_entries(
            world,
            [english_scene],
            [
                _normalized_entry(
                    id="lore_en",
                    title="Stone Hall",
                    keywords=["Stone Hall"],
                    content="unlock foundation bottleneck",
                )
            ],
        )

    # 合法公开词条不被归一化误杀。
    service.validate_entries(
        world,
        [scene],
        [
            _normalized_entry(
                id="lore_legal",
                keywords=["石室"],
                content="石室曾是剑修闭关的清修地。",
            )
        ],
    )


def test_runtime_filter_uses_all_scene_secrets(
    temp_state: StateManager,
    world: World,
) -> None:
    """F1：当前场景 A 无秘密，但场景 B 的 reward 出现在词条时也必须过滤。"""
    temp_state.save_scene(
        Scene(
            scene_id="scene_b",
            mode="NORMAL",
            location="别处",
            participants=["char_su"],
            initial_conflict="无关冲突。",
            hidden_opportunities=[
                HiddenOpportunity(
                    id="opp_cross",
                    name="跨场景机缘",
                    trigger_condition="触碰古镜",
                    reward="跨场景秘境奖励",
                )
            ],
        )
    )
    scene_a = Scene(
        scene_id="scene_a",
        mode="NORMAL",
        location="秘境石室",
        participants=["char_lin"],
        initial_conflict="石室中只有一盏灯。",
    )
    tainted = _entry(
        "lore_cross",
        keywords=["秘境石室"],
        content="跨场景秘境奖励",
    )
    messages = ContextBuilder().build_character_messages(
        world,
        temp_state.load_character("char_lin"),
        scene_a,
        lore_entries=[tainted],
        all_scenes=temp_state.list_scenes(),
    )
    joined = "\n".join(message["content"] for message in messages)
    assert "跨场景秘境奖励" not in joined


def test_character_facing_selects_filter_tainted_lore(
    temp_state: StateManager,
    world: World,
    scene: Scene,
) -> None:
    """F3：reflection / daily / aftermath rumors / writer 都不注入污染 reward。"""
    temp_state.save_scene(scene)
    temp_state.save_lorebook(
        Lorebook(
            entries=[
                _entry(
                    "lore_tainted",
                    keywords=["秘境石室"],
                    content="领悟剑意，解锁筑基瓶颈",
                )
            ]
        )
    )
    service = LoreService(state=temp_state, context=ContextBuilder())
    character = temp_state.load_character("char_lin")
    # 先锁定“未过滤前确实命中”，避免 filter 断言因语料不再匹配而空跑。
    corpora = [
        service.corpus_for_character(world, character, scene),
        service.corpus_for_reflection(world, character, scene),
        service.corpus_for_daily(world, character),
        service.corpus_for_aftermath_rumors(world, scene),
        service.corpus_for_writer(world, "秘境石室", []),
    ]
    for corpus in corpora:
        assert any(
            entry.id == "lore_tainted"
            for entry in service.match(corpus, allow_referee_only=False)
        )
    selections = [
        service.select_for_character(world, character, scene),
        service.select_for_reflection(world, character, scene),
        service.select_for_daily(world, character),
        service.select_for_aftermath_rumors(world, scene),
        service.select_for_writer(world, "秘境石室", []),
    ]
    for selected in selections:
        assert all(entry.id != "lore_tainted" for entry in selected)


async def test_reflection_and_daily_prompts_exclude_tainted_reward(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    """F3：完整 settle / timeskip 流程的 Prompt 也不含被污染 reward。"""
    reward = "领悟剑意，解锁筑基瓶颈"
    temp_state.save_scene(scene)
    temp_state.save_lorebook(
        Lorebook(
            entries=[
                _entry(
                    "lore_tainted",
                    keywords=["秘境石室"],
                    content=reward,
                )
            ]
        )
    )

    settle_handlers = {
        ReflectionOutput: ReflectionOutput(
            memory_summary="我活了下来。",
            updated_worldview="不能轻信他人。",
            updated_goal="寻找出口。",
            relationship_updates={},
            bottleneck_unlocked=False,
        ),
        AftermathSummaryOutput: AftermathSummaryOutput(
            summary="双方各有损耗。",
            character_notes=[],
        ),
        PublicRumorsOutput: PublicRumorsOutput(),
    }
    settle_gateway = FakeGateway(settle_handlers)  # type: ignore[arg-type]
    services = build_services(state=temp_state, gateway=settle_gateway)
    await services.settle.settle(scene.scene_id)
    reflection_calls = settle_gateway.calls_for(ReflectionOutput)
    assert reflection_calls
    assert all(reward not in call.joined for call in reflection_calls)

    daily_gateway = FakeGateway(
        {DailyBriefOutput: DailyBriefOutput(brief="无事发生。")}
    )
    daily_services = build_services(
        state=temp_state,
        gateway=daily_gateway,
    )
    await daily_services.daily.timeskip(7)
    daily_calls = daily_gateway.calls_for(DailyBriefOutput)
    assert daily_calls
    assert all(reward not in call.joined for call in daily_calls)


def test_public_entry_rejects_scene_secrets_and_private_thoughts(
    temp_state: StateManager,
    world: World,
    scene: Scene,
) -> None:
    service = LoreService(
        state=temp_state,
        context=ContextBuilder(),
    )
    bad_contents = [
        "这里曾是养蛊场。",
        "玉瓶涂有散功毒。",
        "赵无极的秘密心里话：先稳住二人，再逐个除掉。",
    ]
    for content in bad_contents:
        with pytest.raises(InvalidOperationError):
            service.validate_entries(
                world,
                [scene],
                [_entry("lore_bad", keywords=["秘密"], content=content)],
            )

    with pytest.raises(InvalidOperationError):
        service.validate_entries(
            world,
            [scene],
            [
                _entry(
                    "lore_bad_keyword",
                    keywords=["散功毒"],
                    content="无害内容",
                )
            ],
        )


def test_referee_only_allows_hidden_truth_but_not_private_thoughts(
    temp_state: StateManager,
    world: World,
    scene: Scene,
) -> None:
    service = LoreService(state=temp_state, context=ContextBuilder())
    service.validate_entries(
        world,
        [scene],
        [
            _entry(
                "lore_truth",
                keywords=["真相"],
                content="落日秘境是上古剑修设下的养蛊场。",
                visibility="referee_only",
            )
        ],
    )
    with pytest.raises(InvalidOperationError, match="内心独白"):
        service.validate_entries(
            world,
            [scene],
            [
                _entry(
                    "lore_thought",
                    keywords=["内心"],
                    content="赵无极的秘密心里话：先稳住二人，再逐个除掉。",
                    visibility="referee_only",
                )
            ],
        )


def test_public_name_is_allowed_after_prior_rumor(
    temp_state: StateManager,
    world: World,
    scene: Scene,
) -> None:
    service = LoreService(state=temp_state, context=ContextBuilder())
    updated_world = world.model_copy(deep=True)
    updated_world.macro_state.public_rumors = []
    service.validate_entries(
        updated_world,
        [scene],
        [
            _entry(
                "lore_public_name",
                keywords=["石碑"],
                content="残缺剑意石碑的传闻已传遍市井。",
            )
        ],
        prior_public_rumors=["残缺剑意石碑"],
    )


async def test_stage_injects_public_lore_only_into_character_context(
    temp_state: StateManager,
    world: World,
) -> None:
    hidden_truth = "上古剑修设下养蛊场，以秘境筛选传人。"
    state = temp_state
    state.save_lorebook(
        Lorebook(
            entries=[
                _entry(
                    "lore_public",
                    keywords=["石室"],
                    content="石室曾是剑修闭关的清修地。",
                ),
                _entry(
                    "lore_secret",
                    keywords=["石室"],
                    content=hidden_truth,
                    visibility="referee_only",
                ),
            ]
        )
    )
    handlers = {
        CharacterActionOutput: CharacterActionOutput(
            thought="先观察石室。",
            action_intent="缓步走向石室角落",
            speech="这里不对劲。",
        ),
        RefereeOutput: RefereeOutput(
            referee_result="石室角落的焦黑石碑微微发热。",
            state_diff=RefereeStateDiff(),
        ),
    }
    gateway = FakeGateway(handlers)  # type: ignore[arg-type]
    services = build_services(state=state, gateway=gateway)
    scene = services.stage.create_scene(
        CreateSceneRequest(
            scene_id="scene_lore",
            mode="DUNGEON",
            location="石室",
            participants=["char_lin", "char_zhao"],
            initial_conflict="两人同时踏入石室。",
            hidden_truth=hidden_truth,
        )
    )

    events = [
        event
        async for event in services.stage.next_turn(
            scene.scene_id,
            forced_actor_id="char_lin",
        )
    ]
    assert events[-1].name == "turn_done"

    char_calls = gateway.calls_for(CharacterActionOutput)
    assert char_calls
    joined = char_calls[0].joined
    system = char_calls[0].messages[0]["content"]
    assert "石室曾是剑修闭关的清修地。" in joined
    # Lorebook 只能进入动态尾部，不能进入静态 System。
    assert "石室曾是剑修闭关的清修地。" not in system
    # referee_only 与隐藏真相绝不进入角色上下文。
    assert hidden_truth not in joined, "referee_only 词条泄露进角色上下文"
    assert "养蛊场" not in joined

    referee_calls = gateway.calls_for(RefereeOutput)
    assert referee_calls
    assert hidden_truth in referee_calls[0].joined


async def test_lorebook_api_crud_and_secret_rejection(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services = build_services(state=temp_state, gateway=FakeGateway({}))
    app = create_app()
    app.state.services = services

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        created = await client.post(
            "/api/lorebook/entries",
            json={
                "title": "落日山脉",
                "keywords": ["落日"],
                "content": "山脉终年赤雾缭绕。",
            },
        )
        assert created.status_code == 200
        entry = created.json()
        assert entry["id"].startswith("lore_")
        assert (await client.get("/api/lorebook")).json()["entries"]

        updated = await client.put(
            f"/api/lorebook/entries/{entry['id']}",
            json={
                "id": entry["id"],
                "title": "落日山脉（改）",
                "keywords": ["落日", "山脉"],
                "content": "赤雾中偶有剑鸣。",
                "priority": 3,
            },
        )
        assert updated.status_code == 200
        assert updated.json()["title"].endswith("（改）")

        preview = await client.post(
            "/api/lorebook/preview",
            json={"corpus": "落日山脉方向传来剑鸣"},
        )
        assert preview.status_code == 200
        assert preview.json()["entries"][0]["id"] == entry["id"]

        rejected = await client.post(
            "/api/lorebook/entries",
            json={
                "title": "秘密",
                "keywords": ["秘密"],
                "content": "落日秘境是养蛊场。",
            },
        )
        assert rejected.status_code == 422

        deleted = await client.delete(
            f"/api/lorebook/entries/{entry['id']}"
        )
        assert deleted.status_code == 200
        assert (await client.get("/api/lorebook")).json()["entries"] == []


def test_replace_book_and_unknown_entry(tmp_path: Path, world: World) -> None:
    manager = StateManager(tmp_path / "data")
    manager.save_world(world)
    service = LoreService(state=manager, context=ContextBuilder())
    book = Lorebook(entries=[])
    assert service.replace_book(book) == book
    with pytest.raises(ResourceNotFoundError):
        service.delete_entry("lore_missing")
