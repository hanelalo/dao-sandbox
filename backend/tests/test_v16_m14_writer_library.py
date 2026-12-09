"""V1.6 Milestone 14（离线作家室升级：可连载章节库）专项集成与隔离测试。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.config import SCHEMA_VERSION
from app.core.context_builder import ContextBuilder
from app.core.llm_gateway import LLMGateway
from app.core.pricing_table import PricingTable
from app.core.state_manager import StateManager, StateWrites
from app.core.usage_tracker import UsageTracker
from app.main import create_app
from app.schemas.agent_io import WriterOutput
from app.schemas.chapter import ChapterIndex, ChapterMeta, count_chapter_words
from app.schemas.manifest import DataManifest
from app.schemas.scene import Scene, SceneEvent
from app.services.prompt_service import PromptService
from app.services.runtime import build_services
from tests.fakes import FakeGateway


def _client_for(
    state: StateManager,
    gateway: Any,
) -> httpx.AsyncClient:
    app = create_app()
    app.state.services = build_services(state=state, gateway=gateway)
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def _consume_writer_sse(
    client: httpx.AsyncClient,
    payload: dict[str, Any],
) -> tuple[int, list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    event_name: str | None = None
    async with client.stream(
        "POST",
        "/api/writer/render_stream",
        json=payload,
        headers={"accept": "text/event-stream"},
    ) as response:
        if response.status_code != 200:
            await response.aread()
            return response.status_code, events
        async for line in response.aiter_lines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                assert event_name is not None
                events.append((event_name, json.loads(line[5:].strip())))
    return 200, events


# ---------------------------------------------------------------------------
# 1. 确定性字数统计单元测试
# ---------------------------------------------------------------------------


def test_count_chapter_words_strips_markdown_syntax() -> None:
    sample = (
        "# 第一章 落日残碑\n\n"
        "> 毒瘴缓缓渗入石室。\n\n"
        "- **林渊**收起 `Sword-01`，低声道：\"Run away!\"\n"
        "1. [查看石碑](https://example.com/secret)\n\n"
        "---\n\n"
        "```text\nhello world\n```\n"
    )
    # 中文 26 字（第一章 3 + 落日残碑 4 + 毒瘴缓缓渗入石室 8 + 林渊收起 4 + 低声道 3
    # + 查看石碑 4）+ 英文 5 词（Sword-01, Run, away, hello, world；URL 不计入）
    assert count_chapter_words(sample) == 26 + 5
    assert count_chapter_words("   \n# \n") == 0


# ---------------------------------------------------------------------------
# 2. 章节库 CRUD、Git 时光机联动与事务回滚
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chapter_library_crud_and_time_machine_restore(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)
    gateway = FakeGateway(
        {
            WriterOutput: [
                WriterOutput(
                    title="第一回 石室初逢",
                    markdown="寒风刮过青石台，林渊按住剑柄。",
                ),
                WriterOutput(
                    title="第二回 暗流涌动",
                    markdown="赵无极冷笑一声，袖口微微一抖。",
                ),
            ]
        }
    )
    async with _client_for(temp_state, gateway) as client:
        r1 = await client.post(
            "/api/writer/render",
            json={
                "scene_ids": [scene.scene_id],
                "pov_char_id": "char_lin",
                "word_count": 1000,
                "style_instruction": "冷峻克制",
            },
        )
        assert r1.status_code == 200, r1.text
        p1 = r1.json()
        c1_id = p1["chapter_id"]
        assert p1["chapter"]["chapter_id"] == c1_id
        assert p1["chapter"]["style_instruction"] == "冷峻克制"
        assert p1["chapter"]["pov_char_id"] == "char_lin"
        assert p1["chapter"]["word_count"] > 0

        r2 = await client.post(
            "/api/writer/render",
            json={
                "scene_ids": [scene.scene_id],
                "pov_char_id": "omniscient",
                "word_count": 1200,
                "previous_chapter_id": c1_id,
            },
        )
        assert r2.status_code == 200, r2.text
        c2_id = r2.json()["chapter_id"]
        assert r2.json()["chapter"]["previous_chapter_id"] == c1_id

        # 磁盘 index.json 与 .md 存在，无 .tmp 残留
        assert temp_state.chapter_index_path.is_file()
        assert temp_state.chapter_path(c1_id).is_file()
        assert temp_state.chapter_path(c2_id).is_file()
        assert list(temp_state.data_dir.rglob("*.tmp")) == []

        # 列表 asc / desc
        asc = await client.get("/api/writer/chapters?order=asc")
        assert asc.status_code == 200
        assert [item["chapter_id"] for item in asc.json()] == [c1_id, c2_id]

        desc = await client.get("/api/writer/chapters?order=desc")
        assert desc.status_code == 200
        assert [item["chapter_id"] for item in desc.json()] == [c2_id, c1_id]

        # 详情 + 404 / 422
        detail = await client.get(f"/api/writer/chapters/{c1_id}")
        assert detail.status_code == 200
        assert "林渊按住剑柄" in detail.json()["markdown"]

        missing = await client.get("/api/writer/chapters/chapter_missing")
        assert missing.status_code == 404
        bad_id = await client.get("/api/writer/chapters/not-valid")
        assert bad_id.status_code == 422

        # 在线精修 PATCH
        new_md = "# 第一回 残碑惊风（修订）\n\n夜雨骤落，石门轰然紧闭，寒意透骨。"
        patched = await client.patch(
            f"/api/writer/chapters/{c1_id}",
            json={"title": "第一回 残碑惊风（修订）", "markdown": new_md},
        )
        assert patched.status_code == 200, patched.text
        patched_json = patched.json()
        assert patched_json["title"] == "第一回 残碑惊风（修订）"
        assert patched_json["word_count"] == count_chapter_words(new_md)
        assert (
            temp_state.read_chapter_markdown(c1_id).strip() == new_md.strip()
        )
        reloaded_meta = next(
            item
            for item in temp_state.load_chapter_index().chapters
            if item.chapter_id == c1_id
        )
        assert reloaded_meta.title == "第一回 残碑惊风（修订）"
        assert reloaded_meta.word_count == count_chapter_words(new_md)

        # 空正文拦截
        empty_patch = await client.patch(
            f"/api/writer/chapters/{c1_id}",
            json={"markdown": "   \n  "},
        )
        assert empty_patch.status_code == 422

        # 记录删除前的 Git 提交 SHA，验证删除与时光机恢复
        history_before = await client.get("/api/history")
        assert history_before.status_code == 200
        commits = history_before.json()["commits"]
        ops = [item["operation"] for item in commits]
        assert "write_chapter" in ops
        assert "edit_chapter" in ops
        pre_delete_sha = commits[0]["sha"]

        # 删除第一章
        deleted = await client.delete(f"/api/writer/chapters/{c1_id}")
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": True, "chapter_id": c1_id}
        assert not temp_state.chapter_path(c1_id).exists()
        after_list = await client.get("/api/writer/chapters")
        assert [item["chapter_id"] for item in after_list.json()] == [c2_id]

        # 时光机恢复后第一章及其索引完整复原
        restored = await client.post(
            "/api/history/restore",
            json={"commit_sha": pre_delete_sha},
        )
        assert restored.status_code == 200, restored.text
        assert temp_state.chapter_path(c1_id).is_file()
        restored_list = await client.get("/api/writer/chapters")
        assert [item["chapter_id"] for item in restored_list.json()] == [
            c1_id,
            c2_id,
        ]


def test_chapter_commit_rolls_back_on_write_failure(
    temp_state: StateManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initial_md = "# 原章\n\n原有内容。\n"
    initial_meta = ChapterMeta(
        chapter_id="chapter_keep",
        title="原章",
        word_count=count_chapter_words(initial_md),
    )
    temp_state.commit(
        StateWrites(
            chapter=("chapter_keep", initial_md),
            chapter_index=ChapterIndex(chapters=[initial_meta]),
        )
    )

    real_write_json = StateManager._atomic_write_json
    fail_once = {"armed": True}

    def flaky_write_json(path: Path, payload: Any) -> None:
        if fail_once["armed"] and path == temp_state.chapter_index_path:
            fail_once["armed"] = False
            raise OSError("模拟写索引磁盘故障")
        real_write_json(path, payload)

    monkeypatch.setattr(
        StateManager, "_atomic_write_json", staticmethod(flaky_write_json)
    )

    with pytest.raises(OSError, match="模拟写索引磁盘故障"):
        temp_state.commit(
            StateWrites(
                chapter=("chapter_new", "# 新章\n\n新正文。"),
                chapter_index=ChapterIndex(chapters=[]),
                delete_chapter_ids=["chapter_keep"],
            )
        )

    assert temp_state.chapter_path("chapter_keep").is_file()
    assert "原有内容" in temp_state.read_chapter_markdown("chapter_keep")
    assert not temp_state.chapter_path("chapter_new").exists()
    assert [
        item.chapter_id for item in temp_state.load_chapter_index().chapters
    ] == ["chapter_keep"]


# ---------------------------------------------------------------------------
# 3. 索引自愈与 1.5.0 → 1.6.0 迁移补建
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chapter_index_self_heals_missing_and_stale_entries(
    temp_state: StateManager,
) -> None:
    # 写入一个遗留 .md 但没有 index.json
    legacy_md = "# 遗留旧章\n\n石室尘埃落定，三人各怀心思。\n"
    temp_state.save_chapter("chapter_legacy01", legacy_md)
    assert not temp_state.chapter_index_path.exists()

    async with _client_for(temp_state, FakeGateway({})) as client:
        res = await client.get("/api/writer/chapters")
        assert res.status_code == 200
        items = res.json()
        assert len(items) == 1
        assert items[0]["chapter_id"] == "chapter_legacy01"
        assert items[0]["title"] == "遗留旧章"
        assert items[0]["word_count"] == count_chapter_words(legacy_md)

    # 再写入一条指向不存在文件的幽灵索引，应自动过滤掉
    temp_state.save_chapter_index(
        ChapterIndex(
            chapters=[
                ChapterMeta(chapter_id="chapter_ghost99", title="幽灵章节"),
                ChapterMeta(
                    chapter_id="chapter_legacy01",
                    title="遗留旧章",
                    word_count=count_chapter_words(legacy_md),
                ),
            ]
        )
    )
    reconciled = temp_state.load_chapter_index()
    assert [item.chapter_id for item in reconciled.chapters] == [
        "chapter_legacy01"
    ]


def test_manifest_migration_from_150_rebuilds_chapter_index(
    tmp_path: Path,
) -> None:
    state = StateManager(tmp_path / "data")
    state.ensure_dirs()
    state.seed_initial_if_missing()
    old_manifest = DataManifest(
        schema_version="1.5.0",
        app_version="1.5.0",
        created_at=datetime.now(UTC) - timedelta(days=2),
        updated_at=datetime.now(UTC) - timedelta(days=1),
    )
    StateManager._atomic_write_json(
        state.manifest_path,
        old_manifest.model_dump(mode="json"),
    )
    state.save_chapter("chapter_v15", "# 旧版章节\n\n剑光寒冽。\n")
    assert not state.chapter_index_path.exists()

    migrated = state.ensure_manifest()
    assert migrated.schema_version == SCHEMA_VERSION
    assert state.chapter_index_path.is_file()
    index = state.load_chapter_index()
    assert [item.chapter_id for item in index.chapters] == ["chapter_v15"]
    assert index.chapters[0].title == "旧版章节"
    assert (
        state.backups_dir / f"migrate_1.5.0_to_{SCHEMA_VERSION}" / "manifest.json"
    ).is_file()


# ---------------------------------------------------------------------------
# 4. 跨章衔接、文风指令与严格 POV 信息隔离负向测试
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_continuity_and_style_prompt_injection(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)
    # 构造 >600 字的上一章正文，断言仅截取末尾 600 字且前缀不被泄露
    early_marker = "第一章极早期段落标记_EARLY_PREFIX"
    tail_marker = "末尾锚点：赵无极收剑退到石门边。"
    long_body = (
        f"# 第一章\n\n{early_marker}\n"
        + ("风声呜咽。" * 180)
        + f"\n{tail_marker}\n"
    )
    temp_state.commit(
        StateWrites(
            chapter=("chapter_prev01", long_body),
            chapter_index=ChapterIndex(
                chapters=[
                    ChapterMeta(
                        chapter_id="chapter_prev01",
                        title="第一章",
                        scene_ids=[scene.scene_id],
                        pov_char_id="char_lin",
                        word_count=count_chapter_words(long_body),
                    )
                ]
            ),
        )
    )
    gateway = FakeGateway(
        {
            WriterOutput: WriterOutput(
                title="第二章 僵持",
                markdown="石门边的火光摇曳不定，林渊并未松懈。",
            )
        }
    )
    async with _client_for(temp_state, gateway) as client:
        res = await client.post(
            "/api/writer/render",
            json={
                "scene_ids": [scene.scene_id],
                "pov_char_id": "char_lin",
                "word_count": 1000,
                "style_instruction": "短句如刀，突出冷意。",
                "previous_chapter_id": "chapter_prev01",
            },
        )
        assert res.status_code == 200, res.text
        prompt = gateway.calls_for(WriterOutput)[0].joined
        assert "短句如刀，突出冷意。" in prompt
        assert tail_marker in prompt
        assert early_marker not in prompt


@pytest.mark.asyncio
async def test_continuity_blocks_leaked_secret_and_other_private_thought(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)

    # 另建第二个已结算场景，用于测试“跨场景续写”仍拦截第一场里的他人内心。
    scene2 = Scene(
        scene_id="scene_later",
        mode="NORMAL",
        status="SETTLED",
        location="落日谷外道",
        participants=["char_lin", "char_zhao"],
        initial_conflict="两人离开石室后在谷口对峙。",
        events=[
            SceneEvent(
                turn=1,
                type="CHARACTER_TURN",
                actor_id="char_lin",
                actor_name="林渊",
                private_thought="先稳住他。",
                action_intent="抱拳试探",
                speech="赵师兄，此地不宜久留。",
                referee_result="林渊主动开口，气氛紧绷。",
            )
        ],
    )
    temp_state.save_scene(scene2)

    # A. 上一章末尾含他人 private_thought（包含实际完整的他人内心句子）
    thought_md = (
        "# 第一章 全知版\n\n"
        "夜色沉沉，其实赵无极的秘密心里话：先稳住二人，再逐个除掉。\n"
    )
    # B. 上一章末尾含未揭示秘密词
    secret_md = "# 第一章 泄露版\n\n石碑下藏着真正的养蛊场秘密。\n"
    temp_state.commit(
        StateWrites(
            chapter=("chapter_thought", thought_md),
            chapter_index=ChapterIndex(
                chapters=[
                    ChapterMeta(
                        chapter_id="chapter_thought",
                        title="第一章 全知版",
                        pov_char_id="omniscient",
                        word_count=count_chapter_words(thought_md),
                    ),
                    ChapterMeta(
                        chapter_id="chapter_secret",
                        title="第一章 泄露版",
                        pov_char_id="omniscient",
                        word_count=count_chapter_words(secret_md),
                    ),
                ]
            ),
        )
    )
    temp_state.save_chapter("chapter_secret", secret_md)

    gateway = FakeGateway(
        {
            WriterOutput: WriterOutput(
                title="第二章 对峙",
                markdown="谷口风寒，两人剑拔弩张。",
            )
        }
    )
    async with _client_for(temp_state, gateway) as client:
        # 1) 限知 POV 跨场景续写含赵无极内心的第一章 → 422 且 0 次 LLM 调用
        bad_pov = await client.post(
            "/api/writer/render",
            json={
                "scene_ids": ["scene_later"],
                "pov_char_id": "char_lin",
                "word_count": 800,
                "previous_chapter_id": "chapter_thought",
            },
        )
        assert bad_pov.status_code == 422
        assert "上一章结尾包含当前 POV 不可知的信息" in bad_pov.json()["detail"]
        assert gateway.calls_for(WriterOutput) == []

        # 2) stream 接口在打开 SSE 前同样应直接返回 HTTP 422
        stream_status, _ = await _consume_writer_sse(
            client,
            {
                "scene_ids": ["scene_later"],
                "pov_char_id": "char_lin",
                "word_count": 800,
                "previous_chapter_id": "chapter_thought",
            },
        )
        assert stream_status == 422

        # 3) 全知 POV 续写含他人内心但不含秘密的第一章 → 允许通过
        ok_omni = await client.post(
            "/api/writer/render",
            json={
                "scene_ids": ["scene_later"],
                "pov_char_id": "omniscient",
                "word_count": 800,
                "previous_chapter_id": "chapter_thought",
            },
        )
        assert ok_omni.status_code == 200, ok_omni.text

        # 4) 含未揭示秘密的第一章，无论限知还是全知 POV 都必须拦截
        for pov_id in ("char_lin", "omniscient"):
            bad_secret = await client.post(
                "/api/writer/render",
                json={
                    "scene_ids": ["scene_later"],
                    "pov_char_id": pov_id,
                    "word_count": 800,
                    "previous_chapter_id": "chapter_secret",
                },
            )
            assert bad_secret.status_code == 422

        # 5) 文风指令夹带秘密或他人内心 → 422
        bad_style = await client.post(
            "/api/writer/render",
            json={
                "scene_ids": [scene.scene_id],
                "pov_char_id": "char_lin",
                "word_count": 800,
                "style_instruction": (
                    "强调赵无极的秘密心里话：先稳住二人，再逐个除掉，与养蛊场悬念"
                ),
            },
        )
        assert bad_style.status_code == 422


# ---------------------------------------------------------------------------
# 5. 流式成文 SSE（真实 LLMGateway + 块级 JSON 流）与泄密零落盘
# ---------------------------------------------------------------------------


class _FakeStreamClient:
    def __init__(self, payloads: list[list[str]]) -> None:
        self._payloads = payloads
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    async def _create(self, **kwargs: Any) -> Any:
        assert kwargs.get("stream") is True
        chunks = self._payloads.pop(0)

        async def _gen() -> AsyncIterator[Any]:
            for idx, piece in enumerate(chunks):
                usage = (
                    {
                        "prompt_tokens": 120,
                        "completion_tokens": 45,
                        "prompt_tokens_details": {"cached_tokens": 60},
                    }
                    if idx == len(chunks) - 1
                    else None
                )
                yield {
                    "choices": [{"delta": {"content": piece}}],
                    **({"usage": usage} if usage is not None else {}),
                }

        return _gen()


@pytest.mark.asyncio
async def test_render_stream_emits_deltas_then_persists_and_blocks_secret(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)

    good_json = json.dumps(
        {
            "title": "流光初现",
            "markdown": "第一段。\n\n石室门缝透进一道冷风。",
        },
        ensure_ascii=False,
    )
    bad_json = json.dumps(
        {
            "title": "泄密章节",
            "markdown": "这里其实就是上古养蛊场。",
        },
        ensure_ascii=False,
    )
    # 故意按 7 字符切分，验证转义换行与中文在 chunk 边界的流式提取
    good_chunks = [good_json[i : i + 7] for i in range(0, len(good_json), 7)]
    bad_chunks = [bad_json[i : i + 7] for i in range(0, len(bad_json), 7)]

    usage_tracker = UsageTracker(
        state=temp_state,
        pricing=PricingTable(Path("/nonexistent/pricing.json")),
    )
    gateway = LLMGateway(
        client=_FakeStreamClient([good_chunks, bad_chunks]),
        usage_tracker=usage_tracker,
    )

    async with _client_for(temp_state, gateway) as client:
        status_ok, events_ok = await _consume_writer_sse(
            client,
            {
                "scene_ids": [scene.scene_id],
                "pov_char_id": "char_lin",
                "word_count": 800,
                "style_instruction": "冷峻短句",
            },
        )
        assert status_ok == 200
        deltas = [data for name, data in events_ok if name == "writer_delta"]
        done_events = [data for name, data in events_ok if name == "writer_done"]
        assert deltas
        title_text = "".join(
            item["delta"] for item in deltas if item["field"] == "title"
        )
        body_text = "".join(
            item["delta"] for item in deltas if item["field"] == "markdown"
        )
        assert title_text == "流光初现"
        assert body_text == "第一段。\n\n石室门缝透进一道冷风。"
        assert len(done_events) == 1
        done_payload = done_events[0]
        assert done_payload["title"] == "流光初现"
        assert done_payload["chapter"]["style_instruction"] == "冷峻短句"
        assert done_payload["usage"]["calls"] == 1
        assert temp_state.chapter_path(done_payload["chapter_id"]).is_file()

        # 第二次流式返回未揭示秘密：应发 error 事件且绝对不写入新章节
        chapters_before = temp_state.load_chapter_index().chapters
        status_bad, events_bad = await _consume_writer_sse(
            client,
            {
                "scene_ids": [scene.scene_id],
                "pov_char_id": "char_lin",
                "word_count": 800,
            },
        )
        assert status_bad == 200
        error_events = [data for name, data in events_bad if name == "error"]
        assert len(error_events) == 1
        assert not any(name == "writer_done" for name, _ in events_bad)
        chapters_after = temp_state.load_chapter_index().chapters
        assert len(chapters_after) == len(chapters_before)


@pytest.mark.asyncio
async def test_render_stream_falls_back_when_gateway_has_no_stream(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)
    gateway = FakeGateway(
        {
            WriterOutput: WriterOutput(
                title="降级成文",
                markdown="即使网关无流式能力也能落盘。",
            )
        }
    )
    async with _client_for(temp_state, gateway) as client:
        status_code, events = await _consume_writer_sse(
            client,
            {
                "scene_ids": [scene.scene_id],
                "pov_char_id": "char_lin",
                "word_count": 800,
            },
        )
        assert status_code == 200
        assert [name for name, _ in events] == ["writer_done"]
        assert events[0][1]["title"] == "降级成文"


# ---------------------------------------------------------------------------
# 6. 单章与合集导出、模板 / Prompt 兼容
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_export_chapters_single_collection_and_errors(
    temp_state: StateManager,
) -> None:
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    t1 = t0 + timedelta(minutes=5)
    md1 = "# 第一回 山雨\n\n山雨欲来风满楼。\n"
    md2 = "# 第二回 残灯\n\n石室内残灯如豆。\n"
    temp_state.commit(
        StateWrites(
            chapter=("chapter_001", md1),
            chapter_index=ChapterIndex(
                chapters=[
                    ChapterMeta(
                        chapter_id="chapter_001",
                        title="第一回 山雨",
                        word_count=count_chapter_words(md1),
                        created_at=t0,
                        updated_at=t0,
                    ),
                    ChapterMeta(
                        chapter_id="chapter_002",
                        title="第二回 残灯",
                        word_count=count_chapter_words(md2),
                        created_at=t1,
                        updated_at=t1,
                    ),
                ]
            ),
        )
    )
    temp_state.save_chapter("chapter_002", md2)

    async with _client_for(temp_state, FakeGateway({})) as client:
        # 导出全部（按 created_at 升序以 --- 分隔）
        all_res = await client.get("/api/writer/chapters/export")
        assert all_res.status_code == 200
        assert "text/markdown" in all_res.headers["content-type"]
        assert "filename*=UTF-8''" in all_res.headers["content-disposition"]
        assert all_res.text == f"{md1.strip()}\n\n---\n\n{md2.strip()}\n"

        # 按指定顺序导出指定章节
        custom = await client.get(
            "/api/writer/chapters/export?chapter_ids=chapter_002,chapter_001"
        )
        assert custom.status_code == 200
        assert custom.text == f"{md2.strip()}\n\n---\n\n{md1.strip()}\n"

        # 单章导出
        single = await client.get(
            "/api/writer/chapters/export?chapter_ids=chapter_002"
        )
        assert single.status_code == 200
        assert single.text == md2

        # 不存在的章节 ID → 404
        missing = await client.get(
            "/api/writer/chapters/export?chapter_ids=chapter_nope"
        )
        assert missing.status_code == 404


@pytest.mark.asyncio
async def test_template_and_prompt_compatibility_with_chapter_index(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)
    md = "# 模板章节\n\n夜风凛冽。\n"
    temp_state.commit(
        StateWrites(
            chapter=("chapter_tpl1", md),
            chapter_index=ChapterIndex(
                chapters=[
                    ChapterMeta(
                        chapter_id="chapter_tpl1",
                        title="模板章节",
                        scene_ids=[scene.scene_id],
                        word_count=count_chapter_words(md),
                    )
                ]
            ),
        )
    )

    services = build_services(state=temp_state, gateway=FakeGateway({}))
    # 模板保存（include_history=True）→ 导出 zip → 激活，chapters/index.json 完整保留
    services.templates.save_current(
        __import__(
            "app.schemas.template", fromlist=["TemplateCreateRequest"]
        ).TemplateCreateRequest(
            id="tpl_with_chapters",
            name="带章节库模板",
            include_history=True,
        )
    )
    tpl_files = temp_state.read_template_tree("tpl_with_chapters")
    assert "chapters/index.json" in tpl_files
    assert "chapters/chapter_tpl1.md" in tpl_files

    zip_path = services.templates.export("tpl_with_chapters")
    services.templates.delete("tpl_with_chapters")
    services.templates.import_zip(zip_path.read_bytes(), overwrite=False)
    services.templates.activate("tpl_with_chapters", confirm=True)
    assert [
        item.chapter_id for item in temp_state.load_chapter_index().chapters
    ] == ["chapter_tpl1"]

    # Prompt 热更新：新模板与旧版无新增变量的自定义覆盖均能通过渲染
    prompt_svc = PromptService(
        state=temp_state,
        context=ContextBuilder(override_dir=temp_state.prompts_dir),
    )
    default_writer = prompt_svc.detail("writer_render.j2").default_text
    prompt_svc.validate("writer_render.j2", default_writer)
    preview = prompt_svc.preview("writer_render.j2", default_writer)
    assert preview.warnings == []

    legacy_override = (
        "基调：{{ tone }}｜主题：{{ theme }}｜视角：{{ pov_label }}｜"
        "字数：{{ word_count }}\n{{ scenes_text }}\n"
        '输出：{"title": "t", "markdown": "m"}'
    )
    saved = prompt_svc.save_override("writer_render.j2", legacy_override)
    assert saved.is_override is True
    rendered = services.context.render(
        "writer_render.j2",
        tone="冷峻",
        theme="求生",
        pov_label="全知",
        word_count=800,
        style_instruction="短句",
        previous_excerpt="上一章末尾",
        scenes_text="场景文本",
        lore_entries=[],
    )
    assert "场景文本" in rendered
