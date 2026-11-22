#!/usr/bin/env python3
"""skill-manager CLI 入口。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from skillmanager.analyzer import Analyzer
from skillmanager.fixer import Fixer, render_fix_plan, suggest_manual_fixes
from skillmanager.reporter import build_index, render_report, save_index
from skillmanager.scanner import scan_sources


def _default_sources() -> dict[str, str]:
    home = os.path.expanduser("~")
    return {
        "claude-code": os.path.join(home, ".claude", "skills"),
        "alma-user": os.path.join(home, ".config", "alma", "skills"),
    }


def _discover_bundled() -> str | None:
    """自动探测 Alma.app 的 bundled skills 目录。"""
    candidates = [
        "/Applications/Alma.app/Contents/Resources/alma-server/resources/bundled-skills",
    ]
    for c in candidates:
        if os.path.isdir(c):
            return c
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="skill-manager",
        description="电脑里 skill 的体检与管家工具",
    )
    parser.add_argument("--source", action="append", dest="sources",
                        help="额外扫描目录，格式 label:path，可重复")
    parser.add_argument("--include-bundled", action="store_true",
                        help="同时扫描 Alma 内置 bundled skills")
    parser.add_argument("--json", action="store_true", help="输出 JSON 结果")
    parser.add_argument("--out", default=None, help="体检报告输出文件路径")
    parser.add_argument("--index-out", default=None, help="统一索引 JSON 输出路径")
    parser.add_argument("--dup-threshold", type=float, default=0.82,
                        help="描述相似度阈值，超过视为重复（默认 0.82）")
    parser.add_argument("--fix", action="store_true",
                        help="执行安全修复（当前只补缺失的 version 字段）")
    parser.add_argument("--fix-dry-run", action="store_true",
                        help="只预览安全修复计划，不落盘")
    parser.add_argument("--version", default="0.1.0",
                        help="--fix 补 version 时使用的版本号（默认 0.1.0）")
    args = parser.parse_args(argv)

    sources = _default_sources()
    if args.include_bundled:
        bundled = _discover_bundled()
        if bundled:
            sources["bundled"] = bundled

    if args.sources:
        for item in args.sources:
            if ":" in item:
                label, path = item.split(":", 1)
                sources[label] = path
            else:
                sources[item] = item

    skills = scan_sources(sources)
    analyzer = Analyzer(skills, dup_threshold=args.dup_threshold)
    issues = analyzer.run()

    # fix 流程：dry-run 预览 或 实际执行
    if args.fix or args.fix_dry_run:
        fixer = Fixer(skills, issues)
        results = fixer.apply(version=args.version, dry_run=args.fix_dry_run)
        print(render_fix_plan(results))
        print(suggest_manual_fixes(issues))
        return 0

    index = build_index(skills)
    if args.index_out:
        save_index(skills, args.index_out)

    if args.json:
        out = {
            "total": len(skills),
            "issue_count": len(issues),
            "issues": [i.to_dict() for i in issues],
            "skills": [s.to_dict() for s in skills],
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    report = render_report(skills, issues)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"报告已写入 {args.out}")
    else:
        print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
