"""使用手册同步评估与完整性校验工具。

功能：
1. 基于 `docs/tutorial/manifest.json` 分析 Git 变更或指定文件列表，判断：
   - 是否需要更新使用手册（区分测试/内部文件 vs 用户可见变更）；
   - 如需更新，具体受影响哪些章节、需逐条复核哪些要点、哪些实机截图可能过期；
   - 是否存在尚未纳管的新弹窗（`modals/*.tsx`）或新 API 模块（`api/*.py`）。
2. 执行 `docs/tutorial/` 全盘完整性校验（无未登记、无断链、无孤立图）。

示例：
    cd backend
    .venv/bin/python -m scripts.check_tutorial_sync
    .venv/bin/python -m scripts.check_tutorial_sync --staged --strict
    .venv/bin/python -m scripts.check_tutorial_sync --base main --strict
    .venv/bin/python -m scripts.check_tutorial_sync --files <path>
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
MANIFEST_PATH = REPO_ROOT / "docs" / "tutorial" / "manifest.json"
TUTORIAL_DIR = REPO_ROOT / "docs" / "tutorial"
IMAGES_DIR = TUTORIAL_DIR / "images"

_REL_LINK_RE = re.compile(r"\[[^\]]*\]\((\.[^)#]+)")


def _matches_pattern(path_str: str, pattern: str) -> bool:
    """支持 `**` 递归通配与普通 fnmatch 的路径匹配。"""
    norm_path = path_str.replace("\\", "/").lstrip("./")
    norm_pat = pattern.replace("\\", "/").lstrip("./")
    if norm_pat.endswith("/**"):
        prefix = norm_pat[:-3].rstrip("/")
        return norm_path == prefix or norm_path.startswith(f"{prefix}/")
    if "**" in norm_pat:
        regex_parts = []
        i = 0
        while i < len(norm_pat):
            if norm_pat[i : i + 2] == "**":
                regex_parts.append(".*")
                i += 2
                if i < len(norm_pat) and norm_pat[i] == "/":
                    regex_parts.append("(?:/)?")
                    i += 1
            elif norm_pat[i] == "*":
                regex_parts.append("[^/]*")
                i += 1
            elif norm_pat[i] == "?":
                regex_parts.append("[^/]")
                i += 1
            else:
                regex_parts.append(re.escape(norm_pat[i]))
                i += 1
        return bool(re.fullmatch("".join(regex_parts), norm_path))
    return fnmatch.fnmatch(norm_path, norm_pat) or PurePosixPath(
        norm_path
    ).match(norm_pat)


def _matches_any(path_str: str, patterns: list[str]) -> bool:
    return any(_matches_pattern(path_str, pat) for pat in patterns)


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


@dataclass(frozen=True)
class ScreenshotImpact:
    file: str
    matched_triggers: list[str]
    updated_in_diff: bool


@dataclass(frozen=True)
class ChapterImpact:
    id: str
    file: str
    title: str
    matched_triggers: list[str]
    check_points: list[str]
    screenshots: list[ScreenshotImpact]
    updated_in_diff: bool


@dataclass
class EvaluationResult:
    changed_files: list[str]
    ignored_files: list[str]
    needs_review: bool
    chapter_impacts: list[ChapterImpact] = field(default_factory=list)
    unmapped_tracked_modules: list[str] = field(default_factory=list)
    integrity_errors: list[str] = field(default_factory=list)

    def pending_chapters(self) -> list[ChapterImpact]:
        return [ch for ch in self.chapter_impacts if not ch.updated_in_diff]

    def has_blocking_issues(self, *, ack_no_update: str | None = None) -> bool:
        if self.integrity_errors or self.unmapped_tracked_modules:
            return True
        return bool(self.pending_chapters() and not ack_no_update)

    def to_dict(self) -> dict[str, Any]:
        return {
            "changed_files": self.changed_files,
            "ignored_files": self.ignored_files,
            "needs_review": self.needs_review,
            "unmapped_tracked_modules": self.unmapped_tracked_modules,
            "integrity_errors": self.integrity_errors,
            "chapter_impacts": [
                {
                    "id": ch.id,
                    "file": ch.file,
                    "title": ch.title,
                    "matched_triggers": ch.matched_triggers,
                    "check_points": ch.check_points,
                    "updated_in_diff": ch.updated_in_diff,
                    "screenshots": [
                        {
                            "file": sc.file,
                            "matched_triggers": sc.matched_triggers,
                            "updated_in_diff": sc.updated_in_diff,
                        }
                        for sc in ch.screenshots
                    ],
                }
                for ch in self.chapter_impacts
            ],
        }


def check_integrity(
    repo_root: Path = REPO_ROOT,
    manifest: dict[str, Any] | None = None,
) -> list[str]:
    resolved_manifest = manifest or load_manifest(
        repo_root / "docs" / "tutorial" / "manifest.json"
    )
    tutorial_dir = repo_root / "docs" / "tutorial"
    images_dir = tutorial_dir / "images"
    errors: list[str] = []

    if not tutorial_dir.is_dir():
        return [f"缺少教程目录：{tutorial_dir}"]

    chapters = resolved_manifest.get("chapters", [])
    declared_md_files: set[str] = set()
    declared_png_files: set[str] = set()
    referenced_pngs: set[str] = set()

    for ch in chapters:
        rel_file = str(ch["file"])
        declared_md_files.add(Path(rel_file).name)
        md_path = repo_root / rel_file
        if not md_path.is_file():
            errors.append(f"清单声明的教程文件不存在：{rel_file}")
            continue
        text = md_path.read_text(encoding="utf-8")
        if not text.strip():
            errors.append(f"教程文件为空：{rel_file}")

        for m in _REL_LINK_RE.finditer(text):
            rel = m.group(1)
            target = (md_path.parent / rel).resolve()
            if not target.exists():
                errors.append(f"{rel_file} 存在断链：{rel}")
            if rel.startswith("./images/"):
                referenced_pngs.add(Path(rel).name)

        for trig in ch.get("triggers", []):
            if not any(sym in trig for sym in ("*", "?", "[")) and not (
                repo_root / trig
            ).exists():
                errors.append(
                    f"章节 {ch['id']} 的触发源路径不存在（可能已重命名）：{trig}"
                )

        for sc in ch.get("screenshots", []):
            sc_rel = str(sc["file"])
            declared_png_files.add(Path(sc_rel).name)
            sc_path = repo_root / sc_rel
            if not sc_path.is_file() or sc_path.stat().st_size == 0:
                errors.append(f"清单声明的截图缺失或为空：{sc_rel}")
            for ui_trig in sc.get("ui_triggers", []):
                if not any(sym in ui_trig for sym in ("*", "?", "[")) and not (
                    repo_root / ui_trig
                ).exists():
                    errors.append(
                        f"截图 {sc_rel} 的 UI 触发源不存在：{ui_trig}"
                    )

    actual_mds = {
        p.name
        for p in tutorial_dir.iterdir()
        if p.is_file() and p.suffix == ".md"
    }
    for extra_md in sorted(actual_mds - declared_md_files):
        errors.append(f"教程文件未在 manifest.json 中登记：docs/tutorial/{extra_md}")

    if images_dir.is_dir():
        actual_pngs = {
            p.name
            for p in images_dir.iterdir()
            if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
        }
        for zero in sorted(actual_pngs):
            if (images_dir / zero).stat().st_size == 0:
                errors.append(f"存在零字节截图：docs/tutorial/images/{zero}")
        for unref in sorted(actual_pngs - referenced_pngs):
            errors.append(f"存在未被任何教程引用的孤立截图：docs/tutorial/images/{unref}")
        for undecl in sorted(actual_pngs - declared_png_files):
            errors.append(
                f"存在未在 manifest.json 中登记的截图：docs/tutorial/images/{undecl}"
            )

    return errors


def evaluate_impact(
    changed_files: list[str],
    manifest: dict[str, Any],
    *,
    repo_root: Path = REPO_ROOT,
) -> EvaluationResult:
    ignore_patterns: list[str] = list(manifest.get("ignore_paths", []))
    tracked_globs: list[str] = list(manifest.get("tracked_module_globs", []))
    ignored_modules: set[str] = set(manifest.get("ignored_tracked_modules", []))
    chapters = manifest.get("chapters", [])

    normalized = sorted({f.replace("\\", "/").lstrip("./") for f in changed_files if f})
    changed_set = set(normalized)
    ignored_files = [f for f in normalized if _matches_any(f, ignore_patterns)]
    active_files = [f for f in normalized if not _matches_any(f, ignore_patterns)]

    all_chapter_triggers: list[str] = []
    for ch in chapters:
        all_chapter_triggers.extend(ch.get("triggers", []))

    unmapped_tracked: list[str] = []
    for path_str in active_files:
        if path_str in ignored_modules:
            continue
        if _matches_any(path_str, tracked_globs) and not _matches_any(
            path_str, all_chapter_triggers
        ):
            unmapped_tracked.append(path_str)

    impacts: list[ChapterImpact] = []
    for ch in chapters:
        triggers: list[str] = list(ch.get("triggers", []))
        matched = [f for f in active_files if _matches_any(f, triggers)]
        if not matched:
            continue

        sc_impacts: list[ScreenshotImpact] = []
        for sc in ch.get("screenshots", []):
            ui_trigs = list(sc.get("ui_triggers", []))
            sc_matched = [f for f in matched if _matches_any(f, ui_trigs)]
            if sc_matched:
                sc_impacts.append(
                    ScreenshotImpact(
                        file=str(sc["file"]),
                        matched_triggers=sc_matched,
                        updated_in_diff=str(sc["file"]) in changed_set,
                    )
                )

        impacts.append(
            ChapterImpact(
                id=str(ch["id"]),
                file=str(ch["file"]),
                title=str(ch["title"]),
                matched_triggers=matched,
                check_points=[str(x) for x in ch.get("check_points", [])],
                screenshots=sc_impacts,
                updated_in_diff=str(ch["file"]) in changed_set,
            )
        )

    integrity_errors = check_integrity(repo_root=repo_root, manifest=manifest)
    needs_review = bool(impacts or unmapped_tracked)
    return EvaluationResult(
        changed_files=normalized,
        ignored_files=ignored_files,
        needs_review=needs_review,
        chapter_impacts=impacts,
        unmapped_tracked_modules=unmapped_tracked,
        integrity_errors=integrity_errors,
    )


def _git_lines(args: list[str], repo_root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"git {' '.join(args)} failed")
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def collect_changed_files(
    *,
    repo_root: Path = REPO_ROOT,
    staged: bool = False,
    base: str | None = None,
    explicit_files: list[str] | None = None,
) -> list[str]:
    if explicit_files:
        return sorted({f.replace("\\", "/").lstrip("./") for f in explicit_files})
    if staged:
        return sorted(
            set(_git_lines(["diff", "--name-only", "--cached"], repo_root))
        )
    if base:
        return sorted(
            set(_git_lines(["diff", "--name-only", f"{base}...HEAD"], repo_root))
        )
    # 默认：工作区全部变更（已暂存 + 未暂存 + 未跟踪）
    tracked = _git_lines(["diff", "--name-only", "HEAD"], repo_root)
    untracked = _git_lines(
        ["ls-files", "--others", "--exclude-standard"], repo_root
    )
    return sorted(set(tracked) | set(untracked))


def _print_report(
    res: EvaluationResult,
    *,
    strict: bool,
    ack_no_update: str | None,
) -> None:
    print("=== 使用手册（Tutorial）同步评估报告 ===")
    print(
        f"变更文件数：{len(res.changed_files)} "
        f"（已忽略非用户向文件 {len(res.ignored_files)} 个）"
    )
    if res.integrity_errors:
        print("\n[!] 教程与清单完整性校验失败：")
        for err in res.integrity_errors:
            print(f"  - {err}")
    else:
        print("[OK] 教程目录与 manifest.json 完整性校验通过")

    if res.unmapped_tracked_modules:
        print("\n[!] 发现尚未纳管到 docs/tutorial/manifest.json 的新模块：")
        for mod in res.unmapped_tracked_modules:
            print(f"  - {mod}")

    if not res.chapter_impacts:
        print("\n[结论] 本次变更未命中任何需要同步教程的模块（无需修改 tutorial）。")
    else:
        pending = res.pending_chapters()
        print(
            f"\n[结论] 共命中 {len(res.chapter_impacts)} 篇教程章节"
            f"（其中 {len(pending)} 篇在本次变更中尚未同步修改）："
        )
        for ch in res.chapter_impacts:
            status = "已同步更新" if ch.updated_in_diff else "待评估/更新"
            print(f"\n- [{status}] {ch.title} ({ch.file})")
            print(f"  命中源码：{', '.join(ch.matched_triggers)}")
            if ch.check_points:
                print("  待复核要点：")
                for cp in ch.check_points:
                    print(f"    * {cp}")
            if ch.screenshots:
                print("  可能受影响的实机截图：")
                for sc in ch.screenshots:
                    sc_state = "已重截" if sc.updated_in_diff else "请核对是否需重截"
                    matched_str = ", ".join(sc.matched_triggers)
                    print(f"    * {sc.file} [{sc_state}] <- {matched_str}")

    if strict and res.has_blocking_issues(ack_no_update=ack_no_update):
        print(
            "\n[BLOCKED] 严格门禁未通过：请同步对应教程章节与 manifest，"
            '或确认确无需改文案时传入 --ack-no-update "<原因>"。'
        )
    elif ack_no_update and res.pending_chapters():
        print(f"\n[ACK] 已记录免更新理由：{ack_no_update}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="天道沙盒使用手册同步评估与校验工具")
    parser.add_argument("--staged", action="store_true", help="仅评估 git 暂存区变更")
    parser.add_argument("--base", type=str, default=None, help="对比 git base")
    parser.add_argument("--files", nargs="+", default=None, help="显式指定变更文件路径")
    parser.add_argument(
        "--strict", action="store_true", help="严格门禁模式（未同步返回 1）"
    )
    parser.add_argument(
        "--ack-no-update",
        type=str,
        default=None,
        help="当评估确属纯内部改动无需修改教程文案时，记录说明以通过 --strict",
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出评估报告")
    args = parser.parse_args(argv)

    manifest = load_manifest()
    changed = collect_changed_files(
        staged=args.staged,
        base=args.base,
        explicit_files=args.files,
    )
    result = evaluate_impact(changed, manifest)

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        _print_report(
            result,
            strict=args.strict,
            ack_no_update=args.ack_no_update,
        )

    if args.strict:
        return 1 if result.has_blocking_issues(ack_no_update=args.ack_no_update) else 0
    return 1 if result.integrity_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
