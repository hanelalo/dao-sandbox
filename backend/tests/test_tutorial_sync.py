"""使用手册映射清单与同步检查器单元测试。"""

from __future__ import annotations

from scripts.check_tutorial_sync import (
    REPO_ROOT,
    check_integrity,
    evaluate_impact,
    load_manifest,
)


def test_manifest_integrity_against_repo() -> None:
    manifest = load_manifest()
    errors = check_integrity(repo_root=REPO_ROOT, manifest=manifest)
    assert errors == [], f"教程与 manifest.json 存在完整性错误：{errors}"


def test_evaluate_impact_classification() -> None:
    manifest = load_manifest()

    # 1. 纯测试与内部评审文档改动不触发教程复核
    res_ignored = evaluate_impact(
        [
            "backend/tests/test_tutorial_api.py",
            "docs/review-phase-3.md",
            "frontend/src/components/ui/button.tsx",
        ],
        manifest,
    )
    assert res_ignored.needs_review is False
    assert res_ignored.chapter_impacts == []
    assert res_ignored.has_blocking_issues() is False

    # 2. 修改快捷键与顶栏应命中 01 篇及 01/02 截图，未改文档时 strict 门禁拦截
    res_ui = evaluate_impact(
        ["frontend/src/hooks/use-hotkeys.ts", "frontend/src/components/top-bar.tsx"],
        manifest,
    )
    assert res_ui.needs_review is True
    hit_ids = {ch.id for ch in res_ui.chapter_impacts}
    assert "01-quickstart-and-setup" in hit_ids
    ch01 = next(
        ch for ch in res_ui.chapter_impacts if ch.id == "01-quickstart-and-setup"
    )
    assert ch01.updated_in_diff is False
    shot_files = {sc.file for sc in ch01.screenshots}
    assert "docs/tutorial/images/01-workbench-onboarding.png" in shot_files
    assert "docs/tutorial/images/02-hotkeys-dialog.png" in shot_files
    assert res_ui.has_blocking_issues() is True
    assert res_ui.has_blocking_issues(ack_no_update="仅微调样式未改交互") is False

    # 3. 若同步更新了所有受影响章节且无未纳管新模块，门禁放行
    res_synced = evaluate_impact(
        [
            "frontend/src/hooks/use-hotkeys.ts",
            "docs/tutorial/01-quickstart-and-setup.md",
        ],
        manifest,
    )
    assert res_synced.pending_chapters() == []
    assert res_synced.has_blocking_issues() is False

    # 4. 新增未在 manifest 登记的弹窗或 API 路由时，必须告警阻断
    res_unmapped = evaluate_impact(
        ["frontend/src/components/modals/new-secret-feature-dialog.tsx"],
        manifest,
    )
    assert res_unmapped.unmapped_tracked_modules == [
        "frontend/src/components/modals/new-secret-feature-dialog.tsx"
    ]
    assert res_unmapped.has_blocking_issues() is True
