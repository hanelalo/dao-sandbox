"""WriterService：POV 隔离、结算场景限制与 Markdown 落盘。"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.context_builder import ContextIsolationError
from app.core.state_manager import StateManager
from app.schemas.agent_io import AftermathOutput, WriterOutput
from app.schemas.api import WriterRenderRequest
from app.schemas.scene import Scene, SceneEvent
from app.schemas.world import RumorItem
from app.services.errors import (
    InvalidOperationError,
    ResourceNotFoundError,
)
from app.services.runtime import Services, build_services
from tests.fakes import FakeGateway

WRITER_RESULT = WriterOutput(
    title="第一章 落日残碑",
    markdown="石室里没有风，只有毒瘴摩擦门缝的细响。",
)


def _services(
    state: StateManager,
    handlers: dict[type, Any],
) -> tuple[Services, FakeGateway]:
    gateway = FakeGateway(handlers)  # type: ignore[arg-type]
    return build_services(state=state, gateway=gateway), gateway


async def test_character_pov_keeps_other_thoughts_out(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)
    services, gateway = _services(
        temp_state,
        {WriterOutput: WRITER_RESULT},
    )

    result = await services.writer.render(
        WriterRenderRequest(
            scene_ids=[scene.scene_id],
            pov_char_id="char_lin",
            word_count=1200,
        )
    )

    call = gateway.calls_for(WriterOutput)[0]
    assert call.tier == "strong"
    assert call.kwargs["max_tokens"] == 3600
    assert "以林渊（char_lin）为限知视角" in call.joined
    assert "赵师兄先请" in call.joined
    assert "赵无极的秘密心里话" not in call.joined
    assert "苏晚只对空气说的秘密" not in call.joined
    assert "小女子只求活命" not in call.joined
    assert "养蛊场" not in call.joined

    assert result.chapter_id.startswith("chapter_")
    assert result.title == "第一章 落日残碑"
    assert result.markdown.startswith("# 第一章 落日残碑")
    chapter_path = temp_state.chapter_path(result.chapter_id)
    assert chapter_path.is_file()
    assert "石室里没有风" in chapter_path.read_text(encoding="utf-8")
    assert list(temp_state.data_dir.rglob("*.tmp")) == []


async def test_omniscient_pov_can_use_private_thoughts(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)
    services, gateway = _services(
        temp_state,
        {WriterOutput: WRITER_RESULT},
    )

    await services.writer.render(
        WriterRenderRequest(
            scene_ids=[scene.scene_id],
            pov_char_id="omniscient",
            word_count=2000,
        )
    )

    call = gateway.calls_for(WriterOutput)[0]
    assert "上帝视角" in call.joined
    assert "赵无极的秘密心里话" in call.joined
    assert "苏晚只对空气说的秘密" in call.joined
    assert "养蛊场" not in call.joined


async def test_character_pov_aftermath_excludes_global_summary(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    scene.aftermath = AftermathOutput(
        summary="全知总结：赵无极暗中盘算如何除掉两人。",
        new_rumors=[{"content": "石室传出剑鸣。", "ttl_days": 14}],
        character_notes=[
            {"character_id": "char_lin", "note": "左臂留下剑伤。"},
            {"character_id": "char_zhao", "note": "袖口沾上毒粉。"},
        ],
    )
    temp_state.save_scene(scene)
    world = temp_state.load_world()
    world.macro_state.public_rumors.append(
        RumorItem(
            id="rumor_sword",
            content="石室传出剑鸣。",
            created_day=1,
            expires_day=15,
        )
    )
    temp_state.save_world(world)
    services, gateway = _services(
        temp_state,
        {WriterOutput: WRITER_RESULT},
    )

    await services.writer.render(
        WriterRenderRequest(
            scene_ids=[scene.scene_id],
            pov_char_id="char_lin",
            word_count=1200,
        )
    )

    prompt = gateway.calls_for(WriterOutput)[0].joined
    assert "全知总结" not in prompt
    assert "袖口沾上毒粉" not in prompt
    assert "左臂留下剑伤" in prompt
    assert "石室传出剑鸣" in prompt


async def test_omniscient_pov_includes_global_summary(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    scene.aftermath = AftermathOutput(
        summary="全知总结：赵无极暗中盘算如何除掉两人。",
        new_rumors=[{"content": "石室传出剑鸣。", "ttl_days": 14}],
        character_notes=[
            {"character_id": "char_lin", "note": "左臂留下剑伤。"},
            {"character_id": "char_zhao", "note": "袖口沾上毒粉。"},
        ],
    )
    temp_state.save_scene(scene)
    services, gateway = _services(
        temp_state,
        {WriterOutput: WRITER_RESULT},
    )

    await services.writer.render(
        WriterRenderRequest(
            scene_ids=[scene.scene_id],
            pov_char_id="omniscient",
            word_count=1200,
        )
    )

    prompt = gateway.calls_for(WriterOutput)[0].joined
    assert "全知总结" in prompt
    assert "袖口沾上毒粉" in prompt


async def test_character_pov_blocks_leaked_secret(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    scene.events.append(
        SceneEvent(
            turn=5,
            type="DIVINE_INJECT",
            referee_result="这里其实是养蛊场。",
        )
    )
    temp_state.save_scene(scene)
    services, gateway = _services(
        temp_state,
        {WriterOutput: WRITER_RESULT},
    )

    with pytest.raises(ContextIsolationError, match="限知素材"):
        await services.writer.render(
            WriterRenderRequest(
                scene_ids=[scene.scene_id],
                pov_char_id="char_lin",
                word_count=1200,
            )
        )
    assert gateway.calls_for(WriterOutput) == []


async def test_writer_after_revealed_inject(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    scene.events.append(
        SceneEvent(
            turn=5,
            type="DIVINE_INJECT",
            referee_result="这里其实是养蛊场。",
            revealed_phrases=["养蛊场"],
        )
    )
    temp_state.save_scene(scene)
    services, gateway = _services(
        temp_state,
        {WriterOutput: WRITER_RESULT},
    )

    result = await services.writer.render(
        WriterRenderRequest(
            scene_ids=[scene.scene_id],
            pov_char_id="char_lin",
            word_count=1200,
        )
    )

    assert "养蛊场" in gateway.calls_for(WriterOutput)[0].joined
    assert temp_state.chapter_path(result.chapter_id).is_file()


async def test_writer_output_leaking_secret_is_not_saved(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)
    services, _ = _services(
        temp_state,
        {
            WriterOutput: WriterOutput(
                title="第一章",
                markdown="这里其实是养蛊场。",
            )
        },
    )

    with pytest.raises(ContextIsolationError, match="作家正文"):
        await services.writer.render(
            WriterRenderRequest(
                scene_ids=[scene.scene_id],
                pov_char_id="char_lin",
                word_count=1200,
            )
        )

    assert not temp_state.chapters_dir.exists() or not any(
        temp_state.chapters_dir.iterdir()
    )


async def test_active_scene_cannot_be_rendered(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, gateway = _services(
        temp_state,
        {WriterOutput: WRITER_RESULT},
    )

    with pytest.raises(InvalidOperationError, match="尚未结算"):
        await services.writer.render(
            WriterRenderRequest(
                scene_ids=[scene.scene_id],
                pov_char_id="char_lin",
                word_count=1200,
            )
        )
    assert gateway.calls == []


async def test_pov_must_be_participant_of_selected_scene(
    temp_state: StateManager,
) -> None:
    scene = Scene(
        scene_id="scene_nopov",
        mode="NORMAL",
        status="SETTLED",
        location="落日谷外围",
        participants=["char_lin", "char_zhao"],
        initial_conflict="封锁谷口。",
    )
    temp_state.save_scene(scene)
    services, _ = _services(
        temp_state,
        {WriterOutput: WRITER_RESULT},
    )

    with pytest.raises(InvalidOperationError, match="未参与"):
        await services.writer.render(
            WriterRenderRequest(
                scene_ids=[scene.scene_id],
                pov_char_id="char_su",
                word_count=1200,
            )
        )


async def test_unknown_pov_is_rejected(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)
    services, _ = _services(
        temp_state,
        {WriterOutput: WRITER_RESULT},
    )

    with pytest.raises(ResourceNotFoundError, match="角色不存在"):
        await services.writer.render(
            WriterRenderRequest(
                scene_ids=[scene.scene_id],
                pov_char_id="char_ghost",
                word_count=1200,
            )
        )
