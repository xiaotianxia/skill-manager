"""API: 把引擎（scanner/analyzer/fixer）封装成 HTTP JSON API。

供 GUI 前端（Tauri webview）和未来的自动化工具调用。纯标准库实现，零依赖。

安全模型（/api/fix 能写盘，/api/scan 会暴露本机路径，所以不能对任意网页开放）：
- 只监听 127.0.0.1，并校验 Host 头（防 DNS rebinding）
- Origin 白名单：浏览器带 Origin 时必须在白名单内；CORS 只回显白名单内的 Origin
- /api/scan、/api/fix 必须带 X-SkillManager-Token（启动时随机生成，或由 SKILLMANAGER_TOKEN 注入）
- 自定义 sources 必须位于允许的根目录之下（默认 $HOME，可用 SKILLMANAGER_ALLOWED_ROOTS 调整）
- 请求体大小限制；非法输入返回 4xx 而不是悄悄跑默认扫描
"""
from __future__ import annotations

import dataclasses
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional

from . import __version__, config, progress
from . import backup as bk, history, hub, ignores, lastscan
from .engine import analyze, build_sources
from .catalog import build_meta
from .fixer import RULE_ACTIONS, Fixer, validate_version
from .summary import build_summary, count_statuses, fix_outcome

TOKEN_HEADER = "X-SkillManager-Token"
MAX_BODY = 1_000_000

DEFAULT_ALLOWED_ORIGINS = {
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "http://localhost:1420",
    "http://127.0.0.1:1420",
}


# 写盘类请求同一时间只放行一个：双击「应用」、两个窗口同时操作时，第二个直接返回 409，不排队、不交错写
_WRITE_LOCK = threading.Lock()
_SCAN_LOCK = threading.Lock()
_ALWAYS_WRITE = frozenset({"/api/backups/delete", "/api/backups/pin", "/api/backups/clear", "/api/ignores/restore"})
_WRITE_UNLESS_DRY = frozenset({"/api/fix", "/api/hub/apply", "/api/backups/restore"})


def _is_write(path: str, payload: dict) -> bool:
    if path in _ALWAYS_WRITE:
        return True
    return path in _WRITE_UNLESS_DRY and payload.get("dry_run", True) is False


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ---------- 业务函数（不依赖 HTTP，可直接测试） ----------

def _scan_options(payload: dict[str, Any]) -> tuple[dict[str, str], bool, bool, float]:
    custom = payload.get("sources") or {}
    if not isinstance(custom, dict):
        raise ApiError(400, "sources 必须是 {label: path} 对象")
    custom = {str(k): str(v) for k, v in custom.items()}
    include_bundled = payload.get("include_bundled", False)
    use_defaults = payload.get("use_defaults", True)
    if not isinstance(include_bundled, bool) or not isinstance(use_defaults, bool):
        raise ApiError(400, "include_bundled / use_defaults 必须是布尔值")
    try:
        threshold = float(payload.get("dup_threshold", 0.82))
    except (TypeError, ValueError):
        raise ApiError(400, "dup_threshold 必须是数字")
    if not (0 < threshold <= 1):
        raise ApiError(400, "dup_threshold 必须在 (0, 1] 之间")
    return custom, include_bundled, use_defaults, threshold


# 打开目录 / 打开文件只需要 skill_id → 目录。每次扫描完都记下来，打开时直接查表，
# 不再为了一个路径把整套扫描（规则检查、usage 统计）重跑一遍。表里的路径都来自引擎自己的扫描，调用方仍然不能指定路径。
_LOCATIONS: dict[str, str] = {}


def _remember(skills) -> None:
    for s in skills:
        _LOCATIONS[s.id] = s.real_path or s.path


def _scan_only(payload: dict[str, Any]):
    """只扫目录、不跑规则和 usage 统计：查表没命中时用来找 skill 的位置。"""
    from .scanner import scan_sources
    sources, meta, _ = _sources(payload)
    return scan_sources(sources, meta)


def _locate(payload: dict[str, Any], sid: str) -> str:
    """skill_id → skill 目录（或单文件 skill 的文件）。先查最近扫描记下的表；没扫过、或扫描之后被挪走了，再轻量扫一遍。"""
    root = _LOCATIONS.get(sid)
    if root and os.path.lexists(root):
        return root
    _remember(_scan_only(payload))
    root = _LOCATIONS.get(sid)
    if not root:
        raise ApiError(404, "找不到这个 skill")
    return root


def _sources(payload: dict[str, Any]):
    """按 payload 算出要扫的目录和 meta。完整扫描和轻量查找共用同一套参数校验。"""
    custom, include_bundled, use_defaults, threshold = _scan_options(payload)
    use_global = payload.get("global", False)
    if not isinstance(use_global, bool):
        raise ApiError(400, "global 必须是布尔值")
    if use_global:
        from .engine import DEFAULT_SCOPES, build_sources_from_discovery
        raw = payload.get("scopes")
        valid = {"user", "project", "plugin", "builtin", "runtime"}
        if raw is None:
            scopes = DEFAULT_SCOPES
        elif isinstance(raw, list) and all(isinstance(s, str) and s in valid for s in raw):
            scopes = tuple(raw)
        else:
            raise ApiError(400, "scopes 必须是 user/project/plugin/builtin/runtime 组成的数组")
        sources, meta = build_sources_from_discovery(scopes)
        sources.update(custom)
        return sources, meta, threshold
    return build_sources(custom, include_bundled=include_bundled, use_defaults=use_defaults), None, threshold


def _analyze(payload: dict[str, Any]):
    sources, meta, threshold = _sources(payload)
    skills, issues = analyze(sources, threshold, meta=meta)
    _remember(skills)
    return skills, issues


# 界面精简模式（slim=true）只带前端真正用到的字段：全局扫描 3000+ 条时完整数据近 8 MB，
# 其中 raw / installs / real_path 等界面从不读取，却要每次传输、解析、建模。命令行和报告仍输出完整数据。
from .installs import elsewhere as _elsewhere  # noqa: E402

_SLIM_SKILL_KEYS = ("id", "name", "path", "source", "description", "version", "file_count", "origin", "usage", "fingerprint", "allowed_tools", "capabilities")
_SLIM_DATA_KEYS = ("hits", "chain", "target", "keep", "drop", "confidence", "reason", "sim", "strip")


def _slim_skill(s) -> dict[str, Any]:
    out = {k: getattr(s, k, None) for k in _SLIM_SKILL_KEYS}
    out["install_count"] = len(getattr(s, "installs", None) or [])
    also = _elsewhere(s)   # 卡片之外的位置：界面在那些目录的分组里提示「另有 N 个在其他分组」
    if also:
        out["also"] = also
    return out


def _slim_issue(i) -> dict[str, Any]:
    d = i.to_dict()
    data = d.get("data") or {}
    return {
        "rule": d["rule"], "severity": d["severity"], "message": d["message"],
        "skills": d["skills"], "skill_ids": d["skill_ids"],
        "data": {k: data[k] for k in _SLIM_DATA_KEYS if k in data},
    }


def _scan_result(skills, issues, slim: bool, payload: dict[str, Any]) -> dict[str, Any]:
    """扫描结果的统一形状（/api/scan 和 /api/fix 带回的 scan 共用）。

    全局扫描（界面启动、重扫、治理后）记一条健康度快照，并带回近 30 天的历史画环比和趋势。
    自定义目录的扫描口径不同，不记。历史只是附加信息，读写失败不影响扫描本身。
    """
    result = {
        "total": len(skills),
        "issue_count": len(issues),
        "summary": build_summary(skills, issues),
        "issues": [_slim_issue(i) if slim else i.to_dict() for i in issues],
        "skills": [_slim_skill(s) if slim else s.to_dict() for s in skills],
    }
    try:  # 用户标为「不是问题」、现在还生效的条目：界面在待处理页列出，可以恢复
        result["ignored"] = ignores.active(skills)
    except (OSError, ValueError, TypeError):
        result["ignored"] = []
    if payload.get("global") is True and not payload.get("sources"):
        try:
            result["history"] = history.record(skills, issues)
        except (OSError, ValueError, TypeError):
            pass
        if slim:  # 界面用的全局扫描结果存一份，下次启动直接用，不再重扫；存失败不影响本次扫描
            result["scanned_at"] = time.time()
            try:
                lastscan.save(result)
            except (OSError, ValueError, TypeError):
                traceback.print_exc()
    return result


# 写盘后 skill 从原位置消失的动作；其余动作只消掉对应的那条问题
_REMOVES = frozenset({"disable-skill", "disable-flagged", "remove-link"})
_ACTION_RULE = {a: r for r, a in reversed(list(RULE_ACTIONS.items()))}  # 一个动作对应多条规则时取第一条
_ACTION_RULE["strip-hidden"] = "hidden-behavior"  # 删除涉嫌语句：消掉问题，skill 还在
_ACTION_RULE["trust-hidden"] = "hidden-behavior"  # 标记为信任：只消掉这个 skill 的夹带行为问题，文件不动


def _after_fix(skills, issues, results, version: str):
    """按修复结果就地更新修复前那次扫描的结果，代替修复后的全盘重扫。

    - 停用 / 移除软链：这个 skill 从列表里去掉，所有问题里也去掉它
    - 补 version / 重连软链：只消掉这个 skill 的对应问题（补 version 的同时更新它的 version）
    - 原本涉及多个 skill 的问题（重复、相似）剩下不到 2 个时整条去掉
    """
    applied = [r for r in results if r.applied]
    gone = {r.skill_id for r in applied if r.action in _REMOVES}
    resolved = {(_ACTION_RULE[r.action], r.skill_id) for r in applied if r.action not in _REMOVES and r.action in _ACTION_RULE}
    versioned = {r.skill_id for r in applied if r.action == "add-version"}
    out_skills = []
    for s in skills:
        if s.id in gone:
            continue
        if s.id in versioned and dataclasses.is_dataclass(s):
            s = dataclasses.replace(s, version=version)
        out_skills.append(s)
    names = {s.id: s.name for s in out_skills}
    out_issues = []
    for i in issues:
        ids = [sid for sid in i.skill_ids if sid not in gone and (i.rule, sid) not in resolved]
        if len(ids) == len(i.skill_ids):
            out_issues.append(i)
            continue
        if not ids or (len(i.skill_ids) >= 2 and len(ids) < 2):
            continue
        out_issues.append(dataclasses.replace(i, skill_ids=ids, skills=[names[x] for x in ids if x in names]))
    return out_skills, out_issues


def _rescan_after_write(payload: dict[str, Any]) -> Optional[dict[str, Any]]:
    """恢复备份 / 回滚 / 收拢写盘后，在同一个请求里顺带做一次全局扫描，结果随接口带回，界面不用再单独发起扫描。

    只有界面显式传 rescan=true 才做（命令行、测试不受影响）。扫描失败不影响写盘结果本身，界面拿不到 scan 时会自己重扫。
    """
    if payload.get("rescan") is not True:
        return None
    scan_payload = {"global": True}
    progress.begin("global")
    ok = False
    try:
        skills, issues = _analyze(scan_payload)
        result = _scan_result(skills, issues, True, scan_payload)
        ok = True
        return result
    except Exception:  # noqa: BLE001 - 顺带的扫描失败只是少了 scan，写盘已经完成
        traceback.print_exc()
        return None
    finally:
        progress.end(ok)


def _after_write(reason: Optional[str], payload: dict[str, Any], result: dict[str, Any]) -> None:
    """收拢 / 恢复备份 / 取消忽略写盘后的统一收尾：作废收拢候选缓存 → 记下治理原因 → 界面要求时顺带全局扫描并带回 scan。

    修复（/api/fix）走 _after_fix 就地更新，不在这里。
    """
    hub.invalidate_derive_cache()
    if reason:
        history.mark(reason)
    scan = _rescan_after_write(payload)
    if scan is not None:
        result["scan"] = scan


def run_scan(payload: dict[str, Any]) -> dict[str, Any]:
    """执行一次扫描。payload: sources / use_defaults / include_bundled / dup_threshold。

    自定义 sources 追加到默认目录；use_defaults=false 则只扫自定义目录（与 CLI 语义一致）。
    """
    slim = payload.get("slim", False)
    if not isinstance(slim, bool):
        raise ApiError(400, "slim 必须是布尔值")
    hub.invalidate_derive_cache()  # 手动重扫 = 要最新磁盘状态，收拢候选的缓存也作废
    progress.begin("global" if payload.get("global") is True else "local")
    ok = False
    try:
        skills, issues = _analyze(payload)
        result = _scan_result(skills, issues, slim, payload)
        ok = True
        return result
    finally:
        progress.end(ok)


def run_scan_last(payload: dict[str, Any]) -> dict[str, Any]:
    """上次全局扫描存下的结果（只读，不扫描）。应用启动时先要它：有就直接用，没有（cached=false）界面再发起扫描。"""
    r = lastscan.load()
    return {"cached": True, "scan": r} if r is not None else {"cached": False}


def run_progress(payload: dict[str, Any]) -> dict[str, Any]:
    """当前（或最近一次）扫描的进度。不含路径等本机信息，只有阶段、百分比、已用和预计剩余时间。"""
    return progress.snapshot()


def _trust_hidden(skills, issues, ids: list[str], dry_run: bool):
    """夹带行为「标记为信任」：记下这个 skill 当前的内容哈希和命中的规则。内容一变、或命中新规则，就会重新提示。不动 skill 的任何文件。"""
    from . import config, hidden
    from .fixer import APPLIED, PLANNED, SKIPPED, FixResult
    flagged: dict[str, set] = {}
    for i in issues:
        if i.rule == "hidden-behavior":
            rules = {h.get("rule") for h in (i.data or {}).get("hits", []) if h.get("level") != hidden.INFO}
            for sid in i.skill_ids:
                flagged[sid] = rules
    by_id = {s.id: s for s in skills}
    store = None if dry_run else hidden.TrustList(config.data_dir() / "hidden-trust.json")
    out = []
    for sid in ids:
        s = by_id.get(sid)
        name = s.name if s else sid
        if s is None or sid not in flagged:
            out.append(FixResult(name, "trust-hidden", SKIPPED, "这个 skill 现在没有夹带行为问题，不需要标记", sid))
        elif store is None:
            out.append(FixResult(name, "trust-hidden", PLANNED, "将标记为信任；内容一变或命中新规则会重新提示", sid))
        else:
            store.add(s.real_path or s.path, s.name, flagged[sid])
            out.append(FixResult(name, "trust-hidden", APPLIED, "已标记为信任；内容一变或命中新规则会重新提示", sid))
    if store is not None:
        store.save()
    return out


def _ignore(skills, issues, specs: list[dict], reason: str, dry_run: bool):
    """把指定的问题标为「不是问题」：只记在 Lynx 自己的数据目录，不动文件；涉及的 skill 内容一变就重新提示。"""
    from .fixer import APPLIED, PLANNED, SKIPPED, FixResult
    def work(entries):
        out = []
        for spec in specs:
            want = set(spec["skill_ids"])
            sid = spec["skill_ids"][0]
            issue = next((i for i in issues if i.rule == spec["rule"] and set(i.skill_ids) == want), None)
            if issue is None:
                out.append(FixResult(sid, "ignore", SKIPPED, "这条问题现在已经不存在，不需要标记", sid))
                continue
            name = "、".join(issue.skills) or sid
            if dry_run:
                out.append(FixResult(name, "ignore", PLANNED, "将标为「不是问题」；内容一变会重新提示", sid))
            elif ignores.add(entries, issue, skills, reason) is None:
                out.append(FixResult(name, "ignore", SKIPPED, "找不到涉及的 skill，不处理", sid))
            else:
                out.append(FixResult(name, "ignore", APPLIED, "已标为「不是问题」；内容一变会重新提示，可在待处理页的「已忽略」里恢复", sid))
        return out

    # 读改写在锁内完成：锁外先读再写，会把中间别人恢复的条目写回来
    return work(None) if dry_run else ignores.update(work)


def run_fix(payload: dict[str, Any]) -> dict[str, Any]:
    """执行修复。payload: {dry_run(默认 true), version, ...扫描参数}。只扫描一次，结果直接交给 Fixer。"""
    dry_run = payload.get("dry_run", True)
    if not isinstance(dry_run, bool):
        raise ApiError(400, "dry_run 必须是布尔值")
    version = str(payload.get("version", "0.1.0"))
    try:
        validate_version(version)
    except ValueError as e:
        raise ApiError(400, str(e))

    raw_ids = payload.get("skill_ids")
    skill_ids = None
    if raw_ids is not None:
        if not isinstance(raw_ids, list) or not all(isinstance(x, str) for x in raw_ids):
            raise ApiError(400, "skill_ids 必须是字符串数组")
        skill_ids = set(raw_ids)

    raw_rules = payload.get("rules")
    rules = None
    if raw_rules is not None:
        if not isinstance(raw_rules, list) or not raw_rules or not all(isinstance(x, str) and x in RULE_ACTIONS for x in raw_rules):
            raise ApiError(400, "rules 必须是非空数组，且只能包含：" + ", ".join(RULE_ACTIONS))
        rules = set(raw_rules)

    raw_trust = payload.get("trust_ids")
    trust_ids: list[str] = []
    if raw_trust is not None:
        if not isinstance(raw_trust, list) or not all(isinstance(x, str) for x in raw_trust):
            raise ApiError(400, "trust_ids 必须是字符串数组")
        trust_ids = list(dict.fromkeys(raw_trust))

    raw_strip = payload.get("strip_ids")
    strip_ids = None
    if raw_strip is not None:
        if not isinstance(raw_strip, list) or not all(isinstance(x, str) for x in raw_strip):
            raise ApiError(400, "strip_ids 必须是字符串数组")
        strip_ids = set(raw_strip) or None

    raw_ign = payload.get("ignore")
    ignore_specs: list[dict] = []
    if raw_ign is not None:
        ok = isinstance(raw_ign, list) and all(
            isinstance(x, dict) and isinstance(x.get("rule"), str) and isinstance(x.get("skill_ids"), list)
            and x["skill_ids"] and all(isinstance(y, str) for y in x["skill_ids"])
            for x in raw_ign
        )
        if not ok:
            raise ApiError(400, "ignore 必须是 {rule, skill_ids} 组成的数组")
        ignore_specs = raw_ign
    ignore_reason = payload.get("ignore_reason", "")
    if not isinstance(ignore_reason, str):
        raise ApiError(400, "ignore_reason 必须是字符串")

    skills, issues = _analyze(payload)
    fixer = Fixer(skills, issues)
    results = fixer.apply(version=version, dry_run=dry_run, skill_ids=skill_ids, rules=rules, strip_ids=strip_ids)
    if trust_ids:
        results = results + _trust_hidden(skills, issues, trust_ids, dry_run)
    if ignore_specs:
        results = results + _ignore(skills, issues, ignore_specs, ignore_reason, dry_run)
    if not dry_run:
        hub.invalidate_derive_cache()  # 修复写盘后，收拢候选必须重新扫描，否则 30 秒内还是修复前的样子
        if any(r.applied for r in results):
            history.mark("fix")  # 下一次全局扫描记成「修复」
    counts = count_statuses(results)
    package = fixer.backup_dir if any(r.applied and r.action not in ("trust-hidden", "ignore") for r in results) else None
    out = {
        "dry_run": dry_run,
        "backup_dir": str(package) if package else None,
        "backup_id": package.stem if package else None,
        "counts": counts,
        "outcome": fix_outcome(counts, dry_run),
        "results": [
            {
                "skill": r.skill_name,
                "skill_id": r.skill_id,
                "action": r.action,
                "status": r.status,
                "applied": r.applied,
                "detail": r.detail,
            }
            for r in results
        ],
    }
    if not dry_run:
        # 治理后不再全盘重扫：按这次的修复结果就地更新刚才那次扫描，界面直接拿去刷新大盘，同时记一条健康度快照
        slim = payload.get("slim", False) is True
        sk, iss = _after_fix(skills, issues, results, version)
        if ignore_specs:
            iss = ignores.filter_issues(sk, iss)
        out["scan"] = _scan_result(sk, iss, slim, payload)
    return out


def open_folder(path: str) -> None:
    """用系统文件管理器打开目录。"""
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", path], check=True, timeout=10)
        elif sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            subprocess.run(["xdg-open", path], check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        raise ApiError(500, "无法打开目录")


def reveal_file(path: str) -> None:
    """在系统文件管理器里显示并选中一个文件。"""
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", path], check=True, timeout=10)
        elif sys.platform.startswith("win"):
            subprocess.run(["explorer", f"/select,{path}"], timeout=10)  # explorer 的返回码不可靠，不检查
        else:
            subprocess.run(["xdg-open", os.path.dirname(path)], check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        raise ApiError(500, "无法打开会话目录")


def run_reveal_usage(payload: dict[str, Any]) -> dict[str, Any]:
    """在文件管理器里显示一条调用记录来自的会话文件。只放行各应用会话目录下的文件（按真实路径判断），不能借它打开任意路径。"""
    from . import usage
    f = payload.get("file")
    if not isinstance(f, str) or not f:
        raise ApiError(400, "file 必须是非空字符串")
    real = os.path.realpath(f)
    roots = [os.path.realpath(r) for r in usage.session_roots(config.home())]
    if not any(config.is_under(real, r) for r in roots):
        raise ApiError(403, "不是调用记录的会话文件")
    if not os.path.isfile(real):
        raise ApiError(404, "会话文件已不存在")
    reveal_file(real)
    return {"revealed": real}


def run_open(payload: dict[str, Any]) -> dict[str, Any]:
    """打开某个 skill 的代码目录。只接受 skill_id，路径由引擎自己从扫描结果里解析，调用方不能指定路径。"""
    sid = payload.get("skill_id")
    if not isinstance(sid, str) or not sid:
        raise ApiError(400, "skill_id 必须是非空字符串")
    target = _locate(payload, sid)
    if os.path.isfile(target):
        target = os.path.dirname(target)
    if not os.path.isdir(target):
        raise ApiError(404, "目录不存在（可能是失效的软链）")
    open_folder(target)
    return {"opened": target}


# ---------- 打开命中的文件并定位到行 ----------
# 从 Tauri 启动时 PATH 往往只有系统目录，所以除了 PATH 再查常见的安装位置。LYNX_EDITOR=cursor 之类可以指定优先用哪个。
_EDITORS = (
    ("code", ("/usr/local/bin/code", "/opt/homebrew/bin/code",
              "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"), "goto"),
    ("cursor", ("/usr/local/bin/cursor", "/opt/homebrew/bin/cursor",
                "/Applications/Cursor.app/Contents/Resources/app/bin/cursor"), "goto"),
    ("windsurf", ("/usr/local/bin/windsurf", "/opt/homebrew/bin/windsurf",
                  "/Applications/Windsurf.app/Contents/Resources/app/bin/windsurf"), "goto"),
    ("subl", ("/usr/local/bin/subl", "/opt/homebrew/bin/subl",
              "/Applications/Sublime Text.app/Contents/SharedSupport/bin/subl"), "colon"),
)


def _find_editor() -> Optional[tuple[str, str, str]]:
    """找一个能跳到指定行的编辑器：(名字, 可执行文件, 参数风格)。找不到返回 None。"""
    pref = os.environ.get("LYNX_EDITOR", "").strip()
    order = sorted(_EDITORS, key=lambda e: e[0] != pref) if pref else list(_EDITORS)
    for name, extra, style in order:
        for cand in (shutil.which(name), *extra):
            if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
                return name, cand, style
    return None


def editor_command(path: str, line: int, editor: tuple[str, str, str]) -> list[str]:
    _name, exe, style = editor
    loc = f"{path}:{line}"
    return [exe, "-g", loc] if style == "goto" else [exe, loc]


def resolve_skill_file(root: str, rel: Any) -> str:
    """把命中里的相对路径解析成 skill 目录里的真实文件。不允许绝对路径，解软链后也必须还在 skill 目录里。"""
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or "\x00" in rel:
        raise ApiError(400, "file 必须是 skill 目录里的相对路径")
    base = os.path.realpath(root)
    if os.path.isfile(base):
        base = os.path.dirname(base)
    full = os.path.realpath(os.path.join(base, rel))
    if os.path.commonpath([base, full]) != base:
        raise ApiError(400, "文件不在这个 skill 的目录里")
    if not os.path.isfile(full):
        raise ApiError(404, "文件不存在（扫描之后可能被改动过）")
    return full


_ANCHORS = ("description", "version")


def anchor_line(path: str, key: str) -> int:
    """frontmatter 里某个字段所在的行号。字段不存在时停在 frontmatter 的结束行（要补的字段就加在那里）；没有 frontmatter 返回 1。"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return 1
    if not lines or lines[0].strip() != "---":
        return 1
    for no, text in enumerate(lines[1:], start=2):
        bare = text.strip()
        if bare == "---":
            return no
        if bare.startswith(key) and bare[len(key):].lstrip().startswith(":"):
            return no
    return 1


def resolve_main_file(root: str) -> str:
    """skill 的主文件：单文件 skill 就是它自己，目录型 skill 是里面的 SKILL.md。"""
    real = os.path.realpath(root)
    if os.path.isfile(real):
        return real
    for name in ("SKILL.md", "skill.md"):
        cand = os.path.join(real, name)
        if os.path.isfile(cand):
            return cand
    raise ApiError(404, "找不到这个 skill 的 SKILL.md")


def run_open_file(payload: dict[str, Any]) -> dict[str, Any]:
    """用编辑器打开 skill 里的文件并定位到行。只接受 skill_id、相对路径、行号或 frontmatter 字段名，绝对路径由引擎自己解析。
    不传 file 表示 skill 的主文件；不传 line 时按 anchor（description / version）在 frontmatter 里找行。"""
    sid = payload.get("skill_id")
    if not isinstance(sid, str) or not sid:
        raise ApiError(400, "skill_id 必须是非空字符串")
    line = payload.get("line")
    if line is not None and (isinstance(line, bool) or not isinstance(line, int) or line < 1):
        raise ApiError(400, "line 必须是正整数")
    anchor = payload.get("anchor")
    if anchor is not None and anchor not in _ANCHORS:
        raise ApiError(400, "anchor 只能是 description 或 version")
    root = _locate(payload, sid)
    rel = payload.get("file")
    full = resolve_main_file(root) if rel is None else resolve_skill_file(root, rel)
    if line is None:
        line = anchor_line(full, anchor) if anchor else 1
    ed = _find_editor()
    if ed:
        try:
            subprocess.Popen(editor_command(full, line, ed), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return {"opened": full, "line": line, "editor": ed[0], "located": True}
        except OSError:
            pass
    # 没有能跳行的编辑器：用系统默认的文本编辑器打开，定位不到行
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", "-t", full], check=True, timeout=10)
        elif sys.platform.startswith("win"):
            os.startfile(full)  # type: ignore[attr-defined]
        else:
            subprocess.run(["xdg-open", full], check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        raise ApiError(500, "无法打开文件")
    return {"opened": full, "line": line, "editor": None, "located": False}


# ---------- 重复安装收拢（hub merge） ----------

def _hub_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except hub.HubError as e:
        raise ApiError(400, str(e))


def run_hub_plan(payload: dict[str, Any]) -> dict[str, Any]:
    """收拢候选（只读）。hub 可选覆盖默认共享目录；必须是中立目录。"""
    hub_path = payload.get("hub")
    if hub_path is not None and (not isinstance(hub_path, str) or not hub_path):
        raise ApiError(400, "hub 必须是非空字符串")
    return _hub_call(hub.plan_merge, hub_path)


def run_hub_open(payload: dict[str, Any]) -> dict[str, Any]:
    """在文件管理器里打开收拢候选里的某处安装。只放行候选发现看到过的安装位置，不能借它打开任意路径。"""
    from . import hub as hubmod
    p = payload.get("path")
    if not isinstance(p, str) or not p:
        raise ApiError(400, "path 必须是非空字符串")
    if p not in hubmod.install_paths():
        raise ApiError(403, "不是收拢候选里的安装位置")
    # 单文件 skill 打开所在目录；路径已经不存在的不退回到上级目录，直接报 404
    target = os.path.dirname(p) if os.path.isfile(p) else p
    if not os.path.isdir(target):
        raise ApiError(404, "目录不存在（可能是失效的软链）")
    open_folder(target)
    return {"opened": target}


def run_hub_apply(payload: dict[str, Any], roots: Optional[list[str]] = None) -> dict[str, Any]:
    """执行收拢。names 是组名数组；dry_run 默认 true（只预览）。"""
    names = payload.get("names")
    if not isinstance(names, list) or not names or not all(isinstance(x, str) for x in names):
        raise ApiError(400, "names 必须是非空字符串数组")
    dry_run = _bool_field(payload, "dry_run", True)
    hub_path = payload.get("hub")
    if hub_path is not None and (not isinstance(hub_path, str) or not hub_path):
        raise ApiError(400, "hub 必须是非空字符串")
    if hub_path is not None:
        hub_path = os.path.expanduser(hub_path)
        allowed = [os.path.realpath(r) for r in (roots if roots is not None else [config.home()])]
        if not any(config.is_under(os.path.realpath(hub_path), r) for r in allowed):
            raise ApiError(403, "目标目录不在允许范围内")
    options = {}
    if "disable_others" in payload:
        keepers = payload["disable_others"]
        if not isinstance(keepers, dict) or not all(
            isinstance(key, str) and isinstance(value, str) and value for key, value in keepers.items()
        ):
            raise ApiError(400, "disable_others 必须按组指定保留路径")
        options["disable_others"] = keepers
    if "revision" in payload:
        if not isinstance(payload["revision"], str):
            raise ApiError(400, "revision 必须是字符串")
        options["revision"] = payload["revision"]
    result = _hub_call(hub.apply_merge, names, hub=hub_path, dry_run=dry_run, **options)
    if not dry_run:
        _after_write("hub", payload, result)  # 下一次全局扫描记成「收拢」
    return result


def run_ignores_restore(payload: dict[str, Any]) -> dict[str, Any]:
    """取消「不是问题」：keys 来自扫描结果里的 ignored[].key。传 rescan=true 时同一请求里带回全局扫描结果。"""
    keys = payload.get("keys")
    if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
        raise ApiError(400, "keys 必须是非空字符串数组")
    result: dict[str, Any] = {"restored": ignores.remove(keys)}
    if result["restored"]:
        _after_write(None, payload, result)
    return result


# ---------- 备份与恢复 ----------

def _backup_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except bk.BackupError as e:
        raise ApiError(400, str(e))


def _backup_id(payload: dict[str, Any]) -> str:
    bid = payload.get("backup_id")
    if not isinstance(bid, str) or not bid:
        raise ApiError(400, "backup_id 必须是非空字符串")
    return bid


def _bool_field(payload: dict[str, Any], key: str, default: bool) -> bool:
    value = payload.get(key, default)
    if not isinstance(value, bool):
        raise ApiError(400, f"{key} 必须是布尔值")
    return value


def run_backups(payload: dict[str, Any]) -> dict[str, Any]:
    """备份包列表（含状态、大小、建议清理标记）。会暴露本机路径相关信息，所以和 /api/scan 一样要 token。"""
    return _backup_call(bk.list_backups, verify=_bool_field(payload, "verify", True))


def run_backup_restore(payload: dict[str, Any], roots: Optional[list[str]] = None) -> dict[str, Any]:
    """恢复备份包。dry_run 默认 true（只预览）；on_conflict: skip（默认）/ overwrite；indexes 可选，只恢复其中几项。"""
    bid = _backup_id(payload)
    dry_run = _bool_field(payload, "dry_run", True)
    on_conflict = payload.get("on_conflict", "skip")
    if not isinstance(on_conflict, str):
        raise ApiError(400, "on_conflict 必须是字符串")
    indexes = payload.get("indexes")
    if indexes is not None and not (
        isinstance(indexes, list) and all(isinstance(i, int) and not isinstance(i, bool) for i in indexes)
    ):
        raise ApiError(400, "indexes 必须是整数数组")
    approvals = payload.get("approvals")
    if approvals is not None and (not isinstance(approvals, dict) or not all(
        isinstance(key, str) and key.isdigit() and isinstance(value, str) for key, value in approvals.items()
    )):
        raise ApiError(400, "approvals 必须按条目索引提供预览版本")
    result = _backup_call(bk.restore, bid, indexes=indexes, dry_run=dry_run, on_conflict=on_conflict, roots=roots,
                          approvals=approvals)
    if not dry_run and any(r.get("applied") for r in result.get("results", [])):
        _after_write("restore", payload, result)
    return result


def run_backup_delete(payload: dict[str, Any]) -> dict[str, Any]:
    """删除一个备份包。只在用户显式确认后由界面调用；置顶的包会被拒绝。"""
    bid = _backup_id(payload)
    _backup_call(bk.delete_backup, bid)
    return {"deleted": bid}


def run_backup_pin(payload: dict[str, Any]) -> dict[str, Any]:
    bid = _backup_id(payload)
    pinned = _bool_field(payload, "pinned", True)
    _backup_call(bk.pin_backup, bid, pinned)
    return {"id": bid, "pinned": pinned}


def run_backup_export(payload: dict[str, Any], roots: Optional[list[str]] = None) -> dict[str, Any]:
    """把备份包复制到用户指定目录；目录必须在允许的根目录之下。"""
    bid = _backup_id(payload)
    dest = payload.get("dest_dir")
    if not isinstance(dest, str) or not dest:
        raise ApiError(400, "dest_dir 必须是非空字符串")
    allowed = [os.path.realpath(r) for r in (roots if roots is not None else [config.home()])]
    if not any(config.is_under(os.path.realpath(dest), r) for r in allowed):
        raise ApiError(403, "导出目录不在允许范围内")
    return {"exported": _backup_call(bk.export_backup, bid, dest)}


def run_backups_clear(payload: dict[str, Any]) -> dict[str, Any]:
    """清空历史数据：删除全部备份包（含置顶的）。只在用户显式确认（点两次）后由界面调用。"""
    return _backup_call(bk.clear_backups)


def run_backup_open(payload: dict[str, Any]) -> dict[str, Any]:
    """用系统文件管理器打开备份目录。路径固定为引擎自己的备份根目录，调用方不能指定。"""
    root = config.backup_root()
    os.makedirs(root, mode=0o700, exist_ok=True)
    open_folder(str(root))
    return {"opened": str(root)}


# ---------- HTTP 层 ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "skill-manager/" + __version__

    # -- 响应 --

    def _cors_headers(self) -> dict[str, str]:
        origin = self.headers.get("Origin")
        if origin and origin in self.server.allowed_origins:
            return {
                "Access-Control-Allow-Origin": origin,
                "Vary": "Origin",
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                "Access-Control-Allow-Headers": f"Content-Type, {TOKEN_HEADER}",
            }
        return {}

    def _send(self, code: int, data: Any) -> None:
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in self._cors_headers().items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    # -- 校验 --

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        return origin is None or origin in self.server.allowed_origins

    def _token_ok(self) -> bool:
        supplied = self.headers.get(TOKEN_HEADER, "")
        return hmac.compare_digest(supplied.encode("utf-8"), self.server.token.encode("utf-8"))

    def _gate(self, require_token: bool) -> bool:
        """通过返回 True；否则已经发送了错误响应。"""
        if not self._host_ok():
            self._send(403, {"error": "forbidden host"})
            return False
        if not self._origin_ok():
            self._send(403, {"error": "forbidden origin"})
            return False
        if require_token and not self._token_ok():
            self._send(401, {"error": f"missing or invalid {TOKEN_HEADER}"})
            return False
        return True

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            raise ApiError(400, "Content-Length 非法")
        limit = self.server.max_body
        if length > limit:
            raise ApiError(413, f"请求体过大（上限 {limit} 字节）")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ApiError(400, "请求体不是合法 JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "请求体必须是 JSON 对象")
        return data

    def _check_sources(self, payload: dict[str, Any]) -> None:
        """自定义 sources 必须位于允许的根目录之下。"""
        custom = payload.get("sources") or {}
        if not isinstance(custom, dict):
            return  # 交给 _scan_options 报 400
        roots = [os.path.realpath(r) for r in self.server.allowed_roots]
        for label, path in custom.items():
            real = os.path.realpath(str(path))
            if not any(config.is_under(real, r) for r in roots):
                raise ApiError(403, f"目录不在允许范围内：{label}")

    # -- 路由 --

    def do_OPTIONS(self):  # CORS preflight：浏览器不会带自定义头，所以只校验 Host/Origin
        if not self._host_ok() or self.headers.get("Origin") not in self.server.allowed_origins:
            self._send(403, {"error": "forbidden"})
            return
        self.send_response(204)
        for k, v in self._cors_headers().items():
            self.send_header(k, v)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if not self._gate(require_token=False):
            return
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            self._send(200, {"ok": True, "version": __version__})
        elif path == "/api/meta":  # 规则目录 / 结论枚举，纯静态，不含本机信息
            self._send(200, build_meta())
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._gate(require_token=True):
            return
        path = self.path.split("?", 1)[0]
        roots = self.server.allowed_roots
        handlers = {
            "/api/scan": run_scan,
            "/api/scan/last": run_scan_last,
            "/api/fix": run_fix,
            "/api/open": run_open,
            "/api/open-file": run_open_file,
            "/api/usage/reveal": run_reveal_usage,
            "/api/progress": run_progress,
            "/api/backups": run_backups,
            "/api/backups/restore": lambda p: run_backup_restore(p, roots),
            "/api/backups/delete": run_backup_delete,
            "/api/backups/pin": run_backup_pin,
            "/api/backups/export": lambda p: run_backup_export(p, roots),
            "/api/backups/open": run_backup_open,
            "/api/backups/clear": run_backups_clear,
            "/api/hub/plan": run_hub_plan,
            "/api/hub/open": run_hub_open,
            "/api/hub/apply": lambda p: run_hub_apply(p, roots),
            "/api/ignores/restore": run_ignores_restore,
        }
        fn = handlers.get(path)
        if fn is None:
            self._send(404, {"error": "not found"})
            return
        try:
            payload = self._read_json()
            self._check_sources(payload)
            if _is_write(path, payload):
                if not _WRITE_LOCK.acquire(blocking=False):
                    raise ApiError(409, "另一项写操作正在进行，请等它完成后再试")
                try:
                    with _SCAN_LOCK:
                        result = fn(payload)
                finally:
                    _WRITE_LOCK.release()
            elif path == "/api/scan":
                with _SCAN_LOCK:
                    result = fn(payload)
            else:
                result = fn(payload)
            self._send(200, result)
        except ApiError as e:
            self._send(e.status, {"error": e.message})
        except ValueError as e:
            self._send(400, {"error": str(e)})
        except Exception:
            traceback.print_exc(file=sys.stderr)
            self._send(500, {"error": "internal error"})

    def log_message(self, fmt, *args):  # 静默日志，避免污染 GUI 侧 stdout
        pass


def make_server(
    port: int = 8765,
    token: Optional[str] = None,
    allowed_origins: Optional[set[str]] = None,
    allowed_roots: Optional[list[str]] = None,
) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.token = token or secrets.token_urlsafe(32)
    origins = set(DEFAULT_ALLOWED_ORIGINS if allowed_origins is None else allowed_origins)
    extra = os.environ.get("SKILLMANAGER_ALLOWED_ORIGINS", "")
    origins.update(o.strip() for o in extra.split(",") if o.strip())
    server.allowed_origins = origins
    if allowed_roots is None:
        env_roots = os.environ.get("SKILLMANAGER_ALLOWED_ROOTS", "")
        allowed_roots = [r for r in env_roots.split(os.pathsep) if r] or [config.home()]
    server.allowed_roots = allowed_roots
    server.max_body = MAX_BODY
    return server


def _exit_with_parent() -> None:
    """桌面壳拉起时（LYNX_EXIT_WITH_PARENT=1）：父进程一没（被杀、崩溃、退出），引擎跟着退出，不留孤儿进程。

    冻结成单文件后进程是两层（PyInstaller 引导进程 → 真正的 Python 进程），壳只能杀掉外层，
    里层要靠这里发现父进程变了（被 launchd 接管）自己退出。
    """
    if os.environ.get("LYNX_EXIT_WITH_PARENT") != "1":
        return
    parent = os.getppid()
    # 壳把自己的 pid 传进来：单文件引擎的里层进程，直接父进程是引导进程，壳崩溃时引导进程还活着，只看 getppid 发现不了
    try:
        shell = int(os.environ.get("LYNX_PARENT_PID", "0"))
    except ValueError:
        shell = 0

    def alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def watch() -> None:
        while True:
            time.sleep(1)
            if os.getppid() != parent or (shell > 1 and not alive(shell)):
                # 壳没了也先等手头的写盘做完，不留改到一半的目录
                _wait_writes()
                os._exit(0)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


# 退出前最多等这么久，让正在进行的写盘操作（修复、收拢、恢复备份…）做完。
# 壳发 SIGTERM 后等 8 秒才强杀（src-tauri/src/main.rs 的 STOP_GRACE），这里要比它短
_EXIT_GRACE = 6.0


def _wait_writes() -> None:
    """等手头的写盘做完再退出，避免留下改到一半的目录；超过 _EXIT_GRACE 就不等了"""
    if _WRITE_LOCK.acquire(timeout=_EXIT_GRACE):
        _WRITE_LOCK.release()


def _stop_on_sigterm(server: ThreadingHTTPServer) -> None:
    """收到 SIGTERM（壳退出）时停止接新请求；serve_forever 返回后由 serve 的 finally 等写盘做完再退出。

    Python 默认收到 SIGTERM 直接终止，finally 都不跑。signal.signal 只能在主线程调用，在别的线程起服务时跳过。
    """
    import signal

    if not hasattr(signal, "SIGTERM") or threading.current_thread() is not threading.main_thread():
        return

    def on_term(signum, frame) -> None:
        # shutdown() 要等 serve_forever 退出，而 serve_forever 和信号处理都在主线程上：必须另起线程调用
        threading.Thread(target=server.shutdown, name="sigterm-shutdown", daemon=True).start()

    signal.signal(signal.SIGTERM, on_term)


def serve(port: int = 8765, token: Optional[str] = None) -> None:
    # 环境变量设成空串时按未设置处理：否则 generated 判成 False，随机 token 不打印，壳等不到握手
    token = token or os.environ.get("SKILLMANAGER_TOKEN") or None
    generated = token is None
    server = make_server(port, token)
    _exit_with_parent()
    print(f"skill-manager API listening on http://127.0.0.1:{server.server_address[1]}", flush=True)
    if generated:
        # 随机 token 只在启动时打印一次，供拉起进程（Tauri）读取；也可改用环境变量 SKILLMANAGER_TOKEN 注入
        print(f"SKILLMANAGER_TOKEN={server.token}", flush=True)
    _stop_on_sigterm(server)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        _wait_writes()


if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    serve(p)
