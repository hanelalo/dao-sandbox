"""M3 可复现 HTTP E2E：按前端契约跑通 REST / SSE 全流程。

覆盖：建场 → 3 轮 SSE 推演 → inject（含 422 与 reveal_phrases）→
喊卡结算 → 蜕变/破境 PATCH 审批 → 余波传闻 PATCH → 7 天快进 → 作家室渲染。

默认使用确定性 Mock LLM，数据落在临时目录，不触碰 backend/data；
需要真实模型时请使用 ``scripts.demo_flow --real``。

运行：
    cd backend
    .venv/bin/python -m scripts.demo_http_flow
    .venv/bin/python -m scripts.demo_http_flow --data-dir /tmp/dao_http_demo
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx

from app.core.state_manager import StateManager
from app.main import create_app
from app.schemas.agent_io import WriterOutput
from app.services.runtime import build_services
from scripts.demo_flow import IGNORE, SEED_DATA_DIR, MockGateway


class HttpMockGateway(MockGateway):
    """在 M2 Mock 基础上补齐作家室输出。"""

    async def complete_structured(
        self,
        messages: Any,
        response_model: Any,
        *,
        tier: str = "strong",
        **kwargs: Any,
    ) -> Any:
        if response_model is WriterOutput:
            return WriterOutput(
                title="第一章 落日残碑",
                markdown="石室里没有风。\n\n林渊按住剑柄，听见毒瘴在门外合拢。",
            )
        return await super().complete_structured(
            messages,
            response_model,
            tier=tier,
            **kwargs,
        )


async def _next_turn_sse(
    client: httpx.AsyncClient,
    scene_id: str,
    actor_id: str,
) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    event_name: str | None = None
    async with client.stream(
        "POST",
        f"/api/scenes/{scene_id}/next_turn",
        json={"forced_actor_id": actor_id},
        headers={"accept": "text/event-stream"},
    ) as response:
        assert response.status_code == 200, response.status_code
        async for line in response.aiter_lines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                assert event_name is not None
                events.append((event_name, json.loads(line[5:].strip())))
    return events


async def _run_flow(client: httpx.AsyncClient) -> str:
    overview = await client.get("/api/world")
    assert overview.status_code == 200, overview.text
    assert len(overview.json()["characters"]) == 3
    print("[1/9] GET /api/world")

    create = await client.post(
        "/api/scenes",
        json={
            "mode": "DUNGEON",
            "location": "秘境石室",
            "participants": ["char_lin", "char_zhao", "char_su"],
            "initial_conflict": "石室中央玉瓶里是筑基丹，三人同时抵达。",
            "override_rules": "秘境内空间紊乱，所有传音符彻底失效；灵力消耗速度加倍。",
            "hidden_truth": (
                "落日秘境是上古剑修设下的养蛊场："
                "筑基丹涂有慢性散功毒；出口传送阵只能承受两人；"
                "真正的机缘藏在焦黑残碑里。"
            ),
            "secret_keywords": ["养蛊场", "散功毒", "传送阵"],
            "local_state": {
                "环境": "毒瘴正从门缝渗入石室。",
                "场上物件": ["石台中央的玉瓶", "西北角落的焦黑残碑"],
            },
            "ticking_clocks": [
                {
                    "id": "clk_realm_collapse",
                    "name": "落日秘境毒瘴合拢、彻底崩塌",
                    "remaining_hours": 72,
                }
            ],
            "hidden_opportunities": [
                {
                    "id": "opp_1",
                    "name": "残缺剑意石碑",
                    "trigger_condition": "放弃争夺丹药并观察角落焦黑石碑",
                    "reward": "领悟剑意，解锁筑基瓶颈",
                }
            ],
        },
    )
    assert create.status_code == 201, create.text
    scene_id = create.json()["scene_id"]
    print(f"[2/9] POST /api/scenes -> {scene_id}")

    for turn, actor_id in enumerate(("char_lin", "char_zhao", "char_su"), start=1):
        events = await _next_turn_sse(client, scene_id, actor_id)
        names = [name for name, _ in events]
        assert names == ["actor_picked", "char_acted", "turn_done"], names
        print(f"[3/9] SSE turn {turn}: {' -> '.join(names)}")

    allowed = await client.post(
        f"/api/scenes/{scene_id}/inject",
        json={"event_text": "石室北侧通道轰然坍塌，只剩南侧毒瘴出口。"},
    )
    assert allowed.status_code == 200, allowed.text

    rejected = await client.post(
        f"/api/scenes/{scene_id}/inject",
        json={"event_text": "这里其实是养蛊场。"},
    )
    assert rejected.status_code == 422, rejected.text

    revealed = await client.post(
        f"/api/scenes/{scene_id}/inject",
        json={
            "event_text": "古老铭文显露出养蛊场的字样。",
            "reveal_phrases": ["养蛊场"],
        },
    )
    assert revealed.status_code == 200, revealed.text
    assert revealed.json()["revealed_phrases"] == ["养蛊场"]
    print("[4/9] POST inject：普通事件 / 422 / reveal_phrases 均通过")

    settled = await client.post(
        f"/api/scenes/{scene_id}/settle",
        json={"trigger_evolution_ids": ["char_zhao"]},
    )
    assert settled.status_code == 200, settled.text
    payload = settled.json()
    assert payload["scene"]["status"] == "SETTLED"
    assert payload["evolution_proposals"], payload["evolution_proposals"]
    assert payload["progression_proposals"], payload["progression_proposals"]
    print(
        "[5/9] POST settle："
        f"evolution={sorted(payload['evolution_proposals'])}，"
        f"progression={sorted(payload['progression_proposals'])}"
    )

    for character_id, proposal in payload["evolution_proposals"].items():
        response = await client.patch(
            f"/api/characters/{character_id}",
            json={
                "evolving_profile": {
                    "identity": proposal["identity"],
                    "temperament": proposal["temperament"],
                    "abilities": proposal["abilities"],
                    "traits": proposal["traits"],
                }
            },
        )
        assert response.status_code == 200, response.text

    for character_id, proposal in payload["progression_proposals"].items():
        # 模拟前端审批：破境必须由作者填写新的境界名，不能沿用旧 tier。
        proposed = {**proposal["proposed"], "tier": "破境后境界"}
        response = await client.patch(
            f"/api/characters/{character_id}",
            json={"progression": proposed},
        )
        assert response.status_code == 200, response.text
    print("[6/9] PATCH 角色：蜕变与破境建议已审批")

    current = (await client.get("/api/world")).json()["world"]
    current_day = current["clock"]["current_day"]
    # 模拟前端默认勾选“建议下架”，再把新传闻转成带生命周期的 RumorItem。
    obsolete = set(payload["aftermath"]["obsolete_rumor_ids"])
    merged_rumors = [
        rumor
        for rumor in current["macro_state"]["public_rumors"]
        if rumor["id"] not in obsolete
    ]
    for index, proposal in enumerate(payload["aftermath"]["new_rumors"]):
        merged_rumors.append(
            {
                "id": f"rumor_demo_{index}",
                "content": proposal["content"],
                "created_day": current_day,
                "expires_day": current_day + proposal["ttl_days"],
            }
        )
    response = await client.patch(
        "/api/world",
        json={"macro_state": {"public_rumors": merged_rumors}},
    )
    assert response.status_code == 200, response.text
    print("[7/9] PATCH /api/world：余波传闻已确认")

    timeskip = await client.post("/api/world/timeskip", json={"days": 7})
    assert timeskip.status_code == 200, timeskip.text
    assert timeskip.json()["timeline_entry"]["days_elapsed"] == 7
    print("[8/9] POST timeskip：7 天快进")

    writer = await client.post(
        "/api/writer/render",
        json={
            "scene_ids": [scene_id],
            "pov_char_id": "omniscient",
            "word_count": 800,
        },
    )
    assert writer.status_code == 200, writer.text
    assert writer.json()["markdown"].startswith("# 第一章")
    print(f"[9/9] POST writer/render -> {writer.json()['chapter_id']}")

    return scene_id


def _verify(data_dir: Path, scene_id: str) -> None:
    state = StateManager(data_dir)
    scene = state.load_scene(scene_id)
    assert scene.status == "SETTLED", scene.status
    assert scene.aftermath is not None
    assert len(scene.events) == 5, len(scene.events)
    injected = [
        event for event in scene.events if event.type == "DIVINE_INJECT"
    ]
    assert len(injected) == 2, len(injected)
    assert any(event.revealed_phrases == ["养蛊场"] for event in injected)
    assert any(
        event.triggered_opportunity_id == "opp_1" for event in scene.events
    )

    world = state.load_world()
    assert world.clock.current_day == 8, world.clock.current_day
    assert world.macro_state.public_rumors

    lin = state.load_character("char_lin")
    assert lin.progression.exp_progress < 100 or lin.progression.bottleneck.locked
    zhao = state.load_character("char_zhao")
    assert "秘境幸存者" in zhao.evolving_profile.identity

    chapters = list((data_dir / "chapters").glob("chapter_*.md"))
    assert len(chapters) == 1, chapters
    assert not list(data_dir.rglob("*.tmp")), list(data_dir.rglob("*.tmp"))


async def run(data_dir: Path | None) -> int:
    temporary: tempfile.TemporaryDirectory[str] | None = None
    if data_dir is None:
        temporary = tempfile.TemporaryDirectory(prefix="dao_http_flow_")
        target = Path(temporary.name)
    else:
        target = data_dir.expanduser().resolve()
        if target.exists() and any(target.iterdir()):
            print(f"数据目录非空，拒绝覆盖：{target}", file=sys.stderr)
            return 2
        target.mkdir(parents=True, exist_ok=True)

    try:
        shutil.copytree(SEED_DATA_DIR, target, dirs_exist_ok=True, ignore=IGNORE)
        state = StateManager(target)
        services = build_services(state=state, gateway=HttpMockGateway())
        app = create_app()
        app.state.services = services
        transport = httpx.ASGITransport(app=app)
        try:
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://test",
            ) as client:
                scene_id = await _run_flow(client)
            _verify(target, scene_id)
        finally:
            await services.gateway.aclose()
        suffix = "（临时目录，已清理）" if temporary is not None else ""
        print(f"\nOK：HTTP E2E 通过，存档目录：{target}{suffix}")
        return 0
    finally:
        if temporary is not None:
            temporary.cleanup()


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="可选存档目录；省略时使用临时目录",
    )
    args = parser.parse_args()
    return await run(args.data_dir)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
