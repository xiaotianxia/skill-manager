#!/usr/bin/env python3
"""skill-manager CLI 入口。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from skillmanager.engine import analyze, build_sources
from skillmanager import clibackup
from skillmanager.fixer import DEFAULT_RULES, FAILED, RULE_ACTIONS, Fixer, render_fix_plan, suggest_manual_fixes, validate_version
from skillmanager.reporter import render_report, save_index


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="skill-manager",
        description="电脑里 skill 的体检与管家工具（以查为主，修复为辅）",
    )
    parser.add_argument("--source", action="append", dest="sources",
                        help="额外扫描目录，格式 label:path，可重复；追加到默认目录之外")
    parser.add_argument("--no-default-sources", action="store_true",
                        help="不扫默认目录（~/.claude/skills、~/.config/alma/skills），只扫 --source 指定的")
    parser.add_argument("--include-bundled", action="store_true",
                        help="同时扫描 Alma 内置 bundled skills（只读，不会被 --fix 修改）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 结果")
    parser.add_argument("--out", default=None, help="体检报告输出文件路径")
    parser.add_argument("--index-out", default=None, help="统一索引 JSON 输出路径")
    parser.add_argument("--dup-threshold", type=float, default=0.82,
                        help="描述相似度阈值，超过视为重复（默认 0.82）")
    parser.add_argument("--fix", action="store_true",
                        help="执行安全修复（默认只补缺失的 version；软链修复要用 --fix-rules 指定；写入前自动打成一个备份包）")
    parser.add_argument("--fix-dry-run", action="store_true",
                        help="只预览安全修复计划，不落盘")
    parser.add_argument("--fix-version", "--version", dest="fix_version", default="0.1.0",
                        help="--fix 补 version 时使用的版本号（默认 0.1.0；--version 为兼容旧用法的别名）")
    parser.add_argument("--fix-rules", default=None,
                        help="--fix / --fix-dry-run 处理哪些问题，逗号分隔：" + ",".join(RULE_ACTIONS)
                             + "（不传只补 version；broken-symlink 是移除断开的软链，必须显式写出）")
    parser.add_argument("--backups", action="store_true", help="列出备份包（可配合 --json）")
    parser.add_argument("--restore", metavar="ID", default=None,
                        help="恢复备份包；默认只预览，加 --yes 才真正写盘；恢复前会先把当前状态另存为一个备份")
    parser.add_argument("--restore-overwrite", action="store_true",
                        help="和 --restore 一起用：有冲突的项（备份之后又被改过）也覆盖；默认跳过")
    parser.add_argument("--pin", metavar="ID", default=None, help="置顶备份包（置顶的不会被建议清理，也不能删除）")
    parser.add_argument("--unpin", metavar="ID", default=None, help="取消置顶")
    parser.add_argument("--delete-backup", metavar="ID", default=None, help="删除备份包，需要加 --yes；置顶的会被拒绝")
    parser.add_argument("--export-backup", metavar="ID", default=None, help="把备份包复制到 --to 指定的已存在目录")
    parser.add_argument("--to", metavar="DIR", default=None, help="--export-backup 的目标目录")
    parser.add_argument("--yes", action="store_true", help="确认写盘：用于 --restore 和 --delete-backup")
    parser.add_argument("--serve", action="store_true", help="启动本地 HTTP API（桌面应用使用同一个引擎）")
    parser.add_argument("--port", type=int, default=8765, help="--serve 的端口（0 = 系统分配）")
    parser.add_argument("--discover", action="store_true",
                        help="列出本机所有放 skill 的目录，按 (应用, 性质) 归类；优先读缓存")
    parser.add_argument("--rediscover", action="store_true",
                        help="重新全盘发现并刷新缓存（较慢，约 1 分钟）")
    parser.add_argument("--discover-full", action="store_true",
                        help="同 --discover，但逐条展开所有分组（默认只展开默认纳入的两类）")
    parser.add_argument("--global", dest="global_scan", action="store_true",
                        help="全局扫描：按发现结果扫本机所有放 skill 的目录（默认范围：用户级、项目级；插件、运行态等只读来源用 --scopes 显式加上）")
    parser.add_argument("--scopes", default=None,
                        help="--global 的范围，逗号分隔：user,project,plugin,builtin,runtime（默认 user,project；插件和运行态只读，要看就显式加上）")
    args = parser.parse_args(argv)

    if clibackup.check_args(args, parser):
        return clibackup.run(args)

    if args.serve:
        from skillmanager.api import serve
        serve(args.port)
        return 0

    if args.discover or args.rediscover or args.discover_full:
        from skillmanager.discovery import discover, render_discovery
        locs, meta = discover(refresh=args.rediscover)
        if args.json:
            print(json.dumps({"meta": meta, "locations": [l.to_dict() for l in locs]},
                             ensure_ascii=False, indent=2))
        else:
            print(render_discovery(locs, meta, verbose=args.discover_full))
        return 0

    if not 0 < args.dup_threshold <= 1:
        parser.error("--dup-threshold 必须在 (0, 1] 之间")
    try:
        validate_version(args.fix_version)
    except ValueError as e:
        parser.error(str(e))

    fix_rules = None
    if args.fix_rules is not None:
        if not (args.fix or args.fix_dry_run):
            parser.error("--fix-rules 要和 --fix 或 --fix-dry-run 一起用")
        fix_rules = {r.strip() for r in args.fix_rules.split(",") if r.strip()}
        bad = sorted(fix_rules - set(RULE_ACTIONS))
        if bad or not fix_rules:
            parser.error(f"--fix-rules 不认识：{','.join(bad) or '(空)'}（可选：{','.join(RULE_ACTIONS)}）")

    custom: dict[str, str] = {}
    for item in args.sources or []:
        if ":" in item:
            label, path = item.split(":", 1)
            custom[label] = path
        else:
            custom[item] = item

    if args.global_scan:
        from skillmanager.engine import DEFAULT_SCOPES, build_sources_from_discovery
        valid = {"user", "project", "plugin", "builtin", "runtime"}
        scopes = tuple(s.strip() for s in args.scopes.split(",") if s.strip()) if args.scopes else DEFAULT_SCOPES
        bad = [s for s in scopes if s not in valid]
        if bad:
            parser.error(f"--scopes 里有不认识的范围：{','.join(bad)}（可选：{','.join(sorted(valid))}）")
        sources, meta = build_sources_from_discovery(scopes)
        sources.update(custom)          # 自定义目录追加，按老模式扫（不带 agent/scope）
        skills, issues = analyze(sources, args.dup_threshold, meta=meta)
    else:
        sources = build_sources(
            custom,
            include_bundled=args.include_bundled,
            use_defaults=not args.no_default_sources,
        )
        skills, issues = analyze(sources, args.dup_threshold)

    # fix 流程：dry-run 预览 或 实际执行
    if args.fix or args.fix_dry_run:
        dry_run = args.fix_dry_run
        fixer = Fixer(skills, issues)
        results = fixer.apply(version=args.fix_version, dry_run=dry_run, rules=fix_rules)
        print(render_fix_plan(results, dry_run=dry_run))
        if any(r.applied for r in results) and fixer.backup_dir:
            print(f"\n原文件已备份到：{fixer.backup_dir}")
            print(f"如需撤销：cli.py --restore {fixer.backup_dir.stem}（先预览，加 --yes 才真正恢复）")
        print(suggest_manual_fixes(issues, handled=fix_rules or DEFAULT_RULES))
        return 1 if any(r.status == FAILED for r in results) else 0

    if args.index_out:
        save_index(skills, args.index_out)

    if args.json:
        out = {
            "total": len(skills),
            "issue_count": len(issues),
            "issues": [i.to_dict() for i in issues],
            "skills": [s.to_dict() for s in skills],
        }
        print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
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
