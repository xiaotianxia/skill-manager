"""命令行里的备份管理：列表、恢复、置顶、删除、导出。

和 /api/backups 系列接口对应，用的是同一个 backup 模块。安全默认：
- 恢复默认只预览，加 --yes 才真正写盘；有冲突的项默认跳过，加 --restore-overwrite 才覆盖
- 删除必须加 --yes；置顶的备份会被拒绝
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any

from . import backup as bk

COMMANDS = ("backups", "restore", "pin", "unpin", "delete_backup", "export_backup")

_FLAGS = {
    "backups": "--backups",
    "restore": "--restore",
    "pin": "--pin",
    "unpin": "--unpin",
    "delete_backup": "--delete-backup",
    "export_backup": "--export-backup",
}

_STATUS = {
    "ready": "将恢复", "unchanged": "无需恢复", "conflict": "有冲突",
    "refused": "已拒绝", "restored": "已恢复", "failed": "失败",
}
_OPS = {"add-version": "补充 version", "fix-symlinks": "整理软链", "disable-skill": "停用重复 skill", "pre-restore": "恢复前的状态", "mixed": "混合修改"}
_CLEANUP = {"expired": "已过期", "restored": "已恢复"}


def selected(args) -> list[str]:
    return [n for n in COMMANDS if getattr(args, n, None) not in (None, False)]


def check_args(args, parser) -> bool:
    """校验参数组合；返回 True 表示这次是备份命令。不合法直接 parser.error（退出码 2）。"""
    chosen = selected(args)
    if not chosen:
        if args.yes or args.restore_overwrite or args.to:
            parser.error("--yes / --restore-overwrite / --to 只能和备份命令一起用")
        return False
    if len(chosen) > 1:
        parser.error("一次只能用一个备份命令：" + " / ".join(_FLAGS[n] for n in chosen))
    if args.fix or args.fix_dry_run or args.fix_rules is not None:
        parser.error("备份命令不能和 --fix / --fix-dry-run / --fix-rules 同时用")
    if args.restore_overwrite and args.restore is None:
        parser.error("--restore-overwrite 只能和 --restore 一起用")
    if args.to and args.export_backup is None:
        parser.error("--to 只能和 --export-backup 一起用")
    if args.export_backup is not None and not args.to:
        parser.error("--export-backup 需要用 --to 指定导出目录")
    if args.yes and args.restore is None and args.delete_backup is None:
        parser.error("--yes 只用于 --restore 和 --delete-backup")
    if args.delete_backup is not None and not args.yes:
        parser.error("删除备份不可撤销，需要加 --yes 确认")
    return True


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


def _time(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError, OSError):
        return "?"


def render_backups(data: dict[str, Any]) -> str:
    rows = data["backups"]
    lines = [f"# 备份包（{len(rows)} 个 · {_size(data['total_bytes'])}）"]
    if data.get("size_warning"):
        lines.append("提示：占用较大，可以清理不需要的旧备份（只提示，不会自动删除）。")
    if not rows:
        lines.append("（还没有备份。修复写入文件之前会自动建立。）")
    for r in rows:
        tags = []
        if r["pinned"]:
            tags.append("置顶")
        if r["status"] == "restored":
            tags.append("已恢复")
        if r["status"] == "corrupt":
            tags.append("已损坏")
        if r.get("suggest_cleanup"):
            tags.append("建议清理:" + _CLEANUP.get(r["suggest_cleanup"], r["suggest_cleanup"]))
        op = _OPS.get(r.get("op") or "", r.get("op") or "其他修改")
        tail = f"  [{', '.join(tags)}]" if tags else ""
        lines.append(f"- {r['id']}  {op}  {_time(r['created'])}  {r['skills']} 个技能/{r['entries']} 项  {_size(r['size'])}{tail}")
        if r.get("error"):
            lines.append(f"    错误：{r['error']}")
    return "\n".join(lines)


def render_restore(res: dict[str, Any], bid: str) -> str:
    items = res["results"]
    dry = res["dry_run"]
    lines = [f"# 恢复预览（未写盘）：{bid}" if dry else f"# 恢复结果：{bid}"]
    for it in items:
        lines.append(f"- [{_STATUS.get(it['status'], it['status'])}] {it['path']}  {it['detail']}")
    if not items:
        lines.append("（这个备份里没有可恢复的项）")
    ready = sum(1 for i in items if i["status"] == "ready")
    conflict = sum(1 for i in items if i["status"] == "conflict")
    if dry:
        lines.append(f"\n将恢复 {ready} 项，有冲突 {conflict} 项。")
        if conflict:
            lines.append("有冲突的项默认跳过；加 --restore-overwrite 才会覆盖备份之后的改动。")
        lines.append(f"以上只是预览。确认后执行：--restore {bid} --yes")
    else:
        done = sum(1 for i in items if i.get("applied"))
        lines.append(f"\n已恢复 {done} 项。")
        if res.get("pre_restore_backup"):
            lines.append(f"恢复前的状态已另存为备份：{res['pre_restore_backup']}（想撤销这次恢复，就恢复它）")
    return "\n".join(lines)


def _restore(args) -> int:
    res = bk.restore(
        args.restore,
        dry_run=not args.yes,
        on_conflict="overwrite" if args.restore_overwrite else "skip",
    )
    print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else render_restore(res, args.restore))
    return 1 if any(i["status"] == "failed" for i in res["results"]) else 0


def run(args) -> int:
    """执行备份命令。引擎报的错误（id 不存在、置顶不能删……）打到 stderr，退出码 1。"""
    try:
        if args.backups:
            data = bk.list_backups()
            print(json.dumps(data, ensure_ascii=False, indent=2) if args.json else render_backups(data))
        elif args.restore is not None:
            return _restore(args)
        elif args.pin is not None:
            bk.pin_backup(args.pin, True)
            print(f"已置顶：{args.pin}")
        elif args.unpin is not None:
            bk.pin_backup(args.unpin, False)
            print(f"已取消置顶：{args.unpin}")
        elif args.delete_backup is not None:
            bk.delete_backup(args.delete_backup)
            print(f"已删除：{args.delete_backup}")
        elif args.export_backup is not None:
            print(f"已导出：{bk.export_backup(args.export_backup, args.to)}")
    except bk.BackupError as e:
        print(f"错误：{e}", file=sys.stderr)
        return 1
    return 0
