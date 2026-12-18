#!/usr/bin/env python3
"""lynx: skill 的体检与管家工具（子命令：scan / fix / ignore / backups / discover / serve）。

和桌面端 Lynx 共用同一个引擎（skillmanager 包）；"lynx" 这个名字本来就是这套引擎内部早已在用的代号
（临时文件前缀 .lynx-、桌面应用也叫 Lynx），命令行用同名不是新造的牌子。

设计取舍：
- 覆盖 GUI 大部分核心能力：扫描诊断、治理（含收拢重复 / 夹带行为处理 / 停用从未调用）、备份管理都有命令行入口。
- 终端输出按严重度分组、逐条编号，结尾直接给出下一步要敬的命令。
- 治理以推荐方案为主：`fix` 不加参数就按规则自动处理安全项，`--only <编号>` 对其余项按推荐处理，不需要记规则名或 skill id。
- 命令行本身永久免费、不计次；试用计数是桌面端自己的事，和这支命令行无关。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from skillmanager import cliformat, clibackup, discovery, ignores
from skillmanager.engine import analyze, build_sources, build_sources_from_discovery
from skillmanager.fixer import Fixer, render_fix_plan, validate_version
from skillmanager.models import CRITICAL, ERROR
from skillmanager.reporter import save_index

_SUBCOMMANDS = ("scan", "fix", "ignore", "backups", "discover", "serve")


def _split_custom(items):
    custom = {}
    for item in items or []:
        if ":" in item:
            label, path = item.split(":", 1)
            custom[label] = path
        else:
            custom[item] = item
    return custom


def _build_scan_sources(args):
    custom = _split_custom(getattr(args, "source", None))
    if getattr(args, "legacy_dirs", False):
        sources = build_sources(custom, include_bundled=getattr(args, "include_bundled", False),
                                 use_defaults=not getattr(args, "no_default_sources", False))
        return sources, None
    if getattr(args, "no_default_sources", False):
        return custom, None
    scopes_arg = getattr(args, "scopes", None)
    scopes = tuple(s.strip() for s in scopes_arg.split(",") if s.strip()) if scopes_arg else None
    sources, meta = build_sources_from_discovery(scopes)
    sources.update(custom)
    return sources, meta


def _add_scan_source_args(p):
    p.add_argument("--source", action="append", help="\u989d\u5916\u626b\u63cf\u76ee\u5f55\uff0c\u683c\u5f0f label:path\uff0c\u53ef\u91cd\u590d")
    p.add_argument("--no-default-sources", action="store_true", help="\u4e0d\u7528\u9ed8\u8ba4\u8303\u56f4\uff0c\u53ea\u626b --source \u6307\u5b9a\u7684\u76ee\u5f55")
    p.add_argument("--include-bundled", action="store_true", help="\u540c\u65f6\u626b\u63cf\u5185\u7f6e bundled skills\uff08\u53ea\u8bfb\uff0c\u8981\u914d\u5408 --legacy-dirs\uff09")
    p.add_argument("--scopes", default=None, help="\u5168\u5c40\u53d1\u73b0\u7684\u8303\u56f4\uff0c\u9017\u53f7\u5206\u9694\uff1auser,project,plugin,builtin,runtime\uff08\u9ed8\u8ba4 user,project\uff09")
    p.add_argument("--legacy-dirs", action="store_true", help="\u7528\u65e7\u7684\u4e24\u4e2a\u56fa\u5b9a\u76ee\u5f55\u4ee3\u66ff\u5168\u5c40\u53d1\u73b0")
    p.add_argument("--dup-threshold", type=float, default=0.82, help="\u91cd\u590d\u68c0\u6d4b\u9608\u503c\uff08\u9ed8\u8ba4 0.82\uff09")


def _parse_numbers(raw: str) -> list[int]:
    nums = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nums.append(int(part))
        except ValueError:
            print(f"\u9519\u8bef\uff1a\u7f16\u53f7\u5fc5\u987b\u662f\u6570\u5b57\uff1a{part!r}", file=sys.stderr)
            raise SystemExit(2)
    return nums


# ---------- scan ----------

def cmd_scan(args) -> int:
    sources, meta = _build_scan_sources(args)
    if not sources:
        print("\u9519\u8bef\uff1a\u6ca1\u6709\u53ef\u626b\u63cf\u7684\u76ee\u5f55\uff08\u68c0\u67e5 --source / --no-default-sources \u7684\u7ec4\u5408\uff09", file=sys.stderr)
        return 2
    try:
        skills, issues = analyze(sources, args.dup_threshold, meta=meta)
    except ValueError as e:
        print(f"\u9519\u8bef\uff1a{e}", file=sys.stderr)
        return 2
    numbered = cliformat.number_issues(issues)
    cliformat.save_last_scan(sources, args.dup_threshold, meta, numbered)
    if args.index_out:
        save_index(skills, args.index_out)
    if args.json:
        payload = {
            "total": len(skills),
            "issue_count": len(issues),
            "issues": [
                {"number": row["number"], **row["issue"].to_dict(), "auto": row["auto"],
                 "recommend": row["recommend"], "can_only": row["can_only"]}
                for row in numbered
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0
    report = cliformat.render_scan(numbered, len(skills), plain=args.plain)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"\u62a5\u544a\u5df2\u5199\u5165 {args.out}")
    else:
        print(report)
    return 0


# ---------- fix ----------

def _apply_one(fixer: Fixer, issue, version: str, dry_run: bool):
    rule = issue.rule
    if rule in cliformat.AUTO_SAFE_RULES:
        return fixer.apply(version=version, dry_run=dry_run, rules={rule}, skill_ids=set(issue.skill_ids))
    if rule in ("same-name", "version-conflict"):
        data = issue.data or {}
        drop = data.get("drop")
        if not drop:
            why = data.get("reason") or "\u6bd4\u8f83\u7ed3\u8bba\u4e0d\u4e00\u81f4"
            print(f"\u9519\u8bef\uff1a\u65e0\u6cd5\u786e\u5b9a\u8be5\u505c\u7528\u8c01\uff08{why}\uff09\uff0c\u547d\u4ee4\u884c\u4e0d\u81ea\u52a8\u5904\u7406\u8fd9\u4e00\u6761", file=sys.stderr)
            return []
        return fixer.apply(version=version, dry_run=dry_run, rules={rule}, skill_ids=set(drop))
    if rule == "hidden-behavior":
        data = issue.data or {}
        if data.get("strip"):
            return fixer.apply(version=version, dry_run=dry_run, rules=set(), strip_ids=set(issue.skill_ids))
        return fixer.apply(version=version, dry_run=dry_run, rules={"hidden-behavior"}, skill_ids=set(issue.skill_ids))
    if rule == "unused":
        return fixer.apply(version=version, dry_run=dry_run, rules={"unused"}, skill_ids=set(issue.skill_ids))
    print(f"\u9519\u8bef\uff1a[{rule}] \u547d\u4ee4\u884c\u6682\u4e0d\u63d0\u4f9b\u81ea\u52a8\u5904\u7406\uff0c\u9700\u8981\u4eba\u5de5\u590d\u6838", file=sys.stderr)
    return []


def cmd_fix(args) -> int:
    cache = cliformat.load_last_scan()
    only = _parse_numbers(args.only) if args.only else None
    if only is not None and not cache:
        print("\u9519\u8bef\uff1a\u8fd8\u6ca1\u6709\u626b\u63cf\u8bb0\u5f55\uff0c\u8bf7\u5148\u8fd0\u884c lynx scan", file=sys.stderr)
        return 1
    if cache:
        sources, meta, dup_threshold = cache["sources"], (cache.get("meta") or None), cache.get("dup_threshold", 0.82)
    else:
        sources, meta = _build_scan_sources(args)
        dup_threshold = args.dup_threshold
        if not sources:
            print("\u9519\u8bef\uff1a\u6ca1\u6709\u53ef\u626b\u63cf\u7684\u76ee\u5f55", file=sys.stderr)
            return 2
    version = args.version or "0.1.0"
    try:
        validate_version(version)
    except ValueError as e:
        print(f"\u9519\u8bef\uff1a{e}", file=sys.stderr)
        return 2
    try:
        skills, issues = analyze(sources, dup_threshold, meta=meta)
    except ValueError as e:
        print(f"\u9519\u8bef\uff1a{e}", file=sys.stderr)
        return 2
    fixer = Fixer(skills, issues)

    all_results = []
    handled_ids: set[str] = set()

    if only is not None:
        found, missing = cliformat.resolve_numbers(cache, only)
        for n in missing:
            print(f"#{n} \u627e\u4e0d\u5230\uff08\u8bf7\u91cd\u65b0\u8fd0\u884c lynx scan \u540e\u518d\u8bd5\uff09", file=sys.stderr)
        for n in sorted(found):
            fresh = cliformat.match_fresh_issue(found[n], issues)
            if fresh is None:
                print(f"#{n} \u5df2\u7ecf\u4e0d\u662f\u95ee\u9898\u4e86\uff08\u53ef\u80fd\u5df2\u5904\u7406\uff0c\u6216\u626b\u63cf\u4e4b\u540e\u53d1\u751f\u4e86\u53d8\u5316\uff09\uff0c\u8bf7\u91cd\u65b0\u8fd0\u884c lynx scan", file=sys.stderr)
                continue
            results = _apply_one(fixer, fresh, version, args.dry_run)
            all_results.extend(results)
            if any(r.status == "applied" for r in results):
                handled_ids.update(fresh.skill_ids)
    else:
        all_results.extend(fixer.apply(version=version, dry_run=args.dry_run, rules=set(cliformat.AUTO_SAFE_RULES)))
        for rule in ("same-name", "version-conflict"):
            drop_ids: set[str] = set()
            for issue in issues:
                if issue.rule != rule:
                    continue
                data = issue.data or {}
                if data.get("confidence") == "high" and data.get("keep") and data.get("drop"):
                    drop_ids.update(data["drop"])
            if drop_ids:
                all_results.extend(fixer.apply(version=version, dry_run=args.dry_run, rules={rule}, skill_ids=drop_ids))
        handled_ids = {r.skill_id for r in all_results if r.status == "applied" and r.skill_id}

    if args.json:
        print(json.dumps([
            {"skill": r.skill_name, "action": r.action, "status": r.status, "detail": r.detail}
            for r in all_results
        ], ensure_ascii=False, indent=2))
    else:
        print(render_fix_plan(all_results, dry_run=args.dry_run))
        if not all_results:
            print("\u6ca1\u6709\u53ef\u5904\u7406\u7684\u95ee\u9898\u3002" if only is None else "\u6ca1\u6709\u5e94\u7528\u4efb\u4f55\u6539\u52a8\u3002")

    if any(r.status == "failed" for r in all_results):
        return 1
    if args.dry_run:
        return 0

    remaining = 0
    for issue in issues:
        if issue.severity not in (CRITICAL, ERROR):
            continue
        c = cliformat.classify_issue(issue)
        if c["auto"]:
            continue
        if set(issue.skill_ids) & handled_ids:
            continue
        remaining += 1
    if remaining and not args.json:
        print(f"\n\u8fd8\u6709 {remaining} \u6761\u8f83\u4e25\u91cd\u7684\u95ee\u9898\u9700\u8981\u4eba\u5de5\u786e\u8ba4\uff1a\u8fd0\u884c lynx scan \u67e5\u770b\u7f16\u53f7\uff0c\u518d\u7528 lynx fix --only <\u7f16\u53f7> \u5904\u7406\u3002")
    return 1 if remaining else 0


# ---------- ignore ----------

def cmd_ignore(args) -> int:
    cache = cliformat.load_last_scan()
    if args.restore:
        n = ignores.remove([args.restore])
        print(f"\u5df2\u6062\u590d {n} \u6761" if n else "\u6ca1\u627e\u5230\u8fd9\u4e2a\u5ffd\u7565\u6761\u76ee")
        return 0 if n else 1
    if args.list:
        if cache:
            sources, meta, dup_threshold = cache["sources"], (cache.get("meta") or None), cache.get("dup_threshold", 0.82)
        else:
            sources, meta = _build_scan_sources(args)
            dup_threshold = args.dup_threshold
        skills, _issues = analyze(sources, dup_threshold, meta=meta)
        active = ignores.active(skills)
        if args.json:
            print(json.dumps(active, ensure_ascii=False, indent=2, default=str))
        elif not active:
            print("\u6ca1\u6709\u5df2\u5ffd\u7565\u7684\u95ee\u9898\u3002")
        else:
            for e in active:
                sep = "\u3001"
                names = sep.join(e["skills"])
                reason = e["reason"] or "\uff08\u672a\u586b\u5199\uff09"
                print(f"- {e['key']}\n  [{e['rule']}] {names}\n  \u539f\u56e0\uff1a{reason}")
        return 0
    if not args.numbers:
        print("\u7528\u6cd5\uff1alynx ignore <\u7f16\u53f7...> --reason \"...\"  |  lynx ignore --list  |  lynx ignore --restore <key>", file=sys.stderr)
        return 2
    if not cache:
        print("\u9519\u8bef\uff1a\u8fd8\u6ca1\u6709\u626b\u63cf\u8bb0\u5f55\uff0c\u8bf7\u5148\u8fd0\u884c lynx scan", file=sys.stderr)
        return 1
    sources, meta, dup_threshold = cache["sources"], (cache.get("meta") or None), cache.get("dup_threshold", 0.82)
    skills, issues = analyze(sources, dup_threshold, meta=meta)
    numbers = _parse_numbers(",".join(args.numbers))
    found, missing = cliformat.resolve_numbers(cache, numbers)
    for n in missing:
        print(f"#{n} \u627e\u4e0d\u5230\uff08\u8bf7\u91cd\u65b0\u8fd0\u884c lynx scan\uff09", file=sys.stderr)
    ok = 0

    def _do(entries):
        nonlocal ok
        for n in sorted(found):
            fresh = cliformat.match_fresh_issue(found[n], issues)
            if fresh is None:
                print(f"#{n} \u5df2\u7ecf\u4e0d\u662f\u95ee\u9898\u4e86\uff0c\u4e0d\u9700\u8981\u5ffd\u7565", file=sys.stderr)
                continue
            key = ignores.add(entries, fresh, skills, args.reason or "")
            if key:
                ok += 1
            else:
                print(f"#{n} \u6ca1\u80fd\u6807\u8bb0\u4e3a\u5ffd\u7565\uff08\u627e\u4e0d\u5230\u5bf9\u5e94\u7684 skill\uff09", file=sys.stderr)

    ignores.update(_do)
    print(f"\u5df2\u6807\u8bb0 {ok} \u6761\u4e3a\u300c\u4e0d\u662f\u95ee\u9898\u300d")
    return 0 if ok and ok == len(found) else (1 if found else 2)


# ---------- backups ----------

def cmd_backups(args) -> int:
    shim = argparse.Namespace(
        backups=(args.action == "list") or None,
        restore=args.id if args.action == "restore" else None,
        restore_overwrite=getattr(args, "overwrite", False),
        pin=args.id if args.action == "pin" else None,
        unpin=args.id if args.action == "unpin" else None,
        delete_backup=args.id if args.action == "delete" else None,
        export_backup=args.id if args.action == "export" else None,
        to=getattr(args, "to", None),
        yes=getattr(args, "yes", False),
        json=args.json,
        fix=False, fix_dry_run=False, fix_rules=None,
    )
    if args.action == "delete" and not shim.yes:
        print("\u9519\u8bef\uff1a\u5220\u9664\u5907\u4efd\u4e0d\u53ef\u6492\u9500\uff0c\u9700\u8981\u52a0 --yes \u786e\u8ba4", file=sys.stderr)
        return 2
    return clibackup.run(shim)


# ---------- discover ----------

def cmd_discover(args) -> int:
    locs, meta = discovery.discover(refresh=args.rediscover)
    if args.json:
        print(json.dumps({"meta": meta, "locations": [l.to_dict() for l in locs]}, ensure_ascii=False, indent=2))
    else:
        print(discovery.render_discovery(locs, meta, verbose=args.full))
    return 0


# ---------- serve ----------

def cmd_serve(args) -> int:
    from skillmanager.api import serve
    serve(args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx", description="\u7535\u8111\u91cc skill \u7684\u4f53\u68c0\u4e0e\u7ba1\u5bb6\u5de5\u5177")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("scan", help="\u626b\u63cf\u5e76\u751f\u6210\u4f53\u68c0\u62a5\u544a\uff08\u9ed8\u8ba4\u5b50\u547d\u4ee4\uff09")
    _add_scan_source_args(p)
    p.add_argument("--json", action="store_true")
    p.add_argument("--plain", action="store_true", help="\u4e0d\u7528\u989c\u8272/emoji\uff0c\u9002\u5408\u5199\u8fdb CI \u65e5\u5fd7")
    p.add_argument("--out", default=None, help="\u62a5\u544a\u8f93\u51fa\u6587\u4ef6\u8def\u5f84")
    p.add_argument("--index-out", default=None, help="\u7edf\u4e00\u7d22\u5f15 JSON \u8f93\u51fa\u8def\u5f84")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("fix", help="\u6309\u63a8\u8350\u65b9\u6848\u5904\u7406\u95ee\u9898")
    _add_scan_source_args(p)
    p.add_argument("--dry-run", action="store_true", help="\u53ea\u9884\u89c8\uff0c\u4e0d\u843d\u76d8")
    p.add_argument("--only", default=None, metavar="N,N2", help="\u53ea\u5904\u7406 lynx scan \u62a5\u544a\u91cc\u7684\u8fd9\u4e9b\u7f16\u53f7")
    p.add_argument("--version", default="0.1.0", help="\u8865 version \u65f6\u4f7f\u7528\u7684\u7248\u672c\u53f7")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_fix)

    p = sub.add_parser("ignore", help="\u628a\u95ee\u9898\u6807\u8bb0\u4e3a\u300c\u4e0d\u662f\u95ee\u9898\u300d")
    p.add_argument("numbers", nargs="*", help="lynx scan \u62a5\u544a\u91cc\u7684\u7f16\u53f7")
    p.add_argument("--reason", default="", help="\u5ffd\u7565\u539f\u56e0")
    p.add_argument("--list", action="store_true", help="\u5217\u51fa\u5f53\u524d\u5df2\u5ffd\u7565\u7684\u95ee\u9898")
    p.add_argument("--restore", metavar="KEY", default=None, help="\u6062\u590d\uff08\u53d6\u6d88\u5ffd\u7565\uff09")
    _add_scan_source_args(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_ignore)

    p = sub.add_parser("backups", help="\u5907\u4efd\u7ba1\u7406")
    bsub = p.add_subparsers(dest="action", required=True)
    b = bsub.add_parser("list")
    b.add_argument("--json", action="store_true")
    b = bsub.add_parser("restore")
    b.add_argument("id")
    b.add_argument("--yes", action="store_true")
    b.add_argument("--overwrite", action="store_true")
    b.add_argument("--json", action="store_true")
    b = bsub.add_parser("pin")
    b.add_argument("id")
    b.add_argument("--json", action="store_true")
    b = bsub.add_parser("unpin")
    b.add_argument("id")
    b.add_argument("--json", action="store_true")
    b = bsub.add_parser("delete")
    b.add_argument("id")
    b.add_argument("--yes", action="store_true")
    b.add_argument("--json", action="store_true")
    b = bsub.add_parser("export")
    b.add_argument("id")
    b.add_argument("--to", required=True)
    b.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_backups)

    p = sub.add_parser("discover", help="\u5217\u51fa\u672c\u673a\u6240\u6709\u653e skill \u7684\u76ee\u5f55")
    p.add_argument("--rediscover", action="store_true")
    p.add_argument("--full", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("serve", help="\u542f\u52a8\u672c\u5730 HTTP API\uff08\u4f9b\u684c\u9762\u7aef\u4f7f\u7528\uff09")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_serve)

    return parser


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or (argv[0] not in _SUBCOMMANDS and argv[0] not in ("-h", "--help")):
        argv = ["scan", *argv]
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
