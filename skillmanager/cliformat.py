"""lynx 命令行专用：扫描报告编号、默认治理建议、上次扫描缓存。

不改动 reporter.py / fixer.py 的既有行为（界面和旧 cli.py 还在用），这里只是在它们之上
加一层«终端怎么展示、默认点哪个按钮»的逻辑。

编号的身份 = 规则 + skill_ids 集合：`lynx scan` 把这次排序后的 issue 列表按 1..N 编号并存盘，
`lynx fix --only` / `lynx ignore` 再次运行时重新扫一遍（现状可能变了），按缓存里的 (rule, skill_ids)
在新结果里找对应的 issue，找不到就说这条已经不是问题了，让用户重新 scan。
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from . import config
from .models import SEVERITY_NAMES, Issue

FILENAME = "lynx-last-scan.json"

_SEV_MARK = {"critical": "\U0001F534", "error": "\U0001F7E0", "warn": "\U0001F7E1", "info": "\u2139\ufe0f"}
_SEV_LABEL = {"critical": "critical", "error": "error", "warn": "\u9700\u6574\u7406", "info": "info"}

# 规则 -> `lynx fix`（不加 --only）默认会自动处理的那一类：都是确定性操作，不会误删东西。
AUTO_SAFE_RULES = frozenset({"missing-version", "broken-symlink", "double-hop-symlink"})

_ACTION_LABEL = {
    "missing-version": "\u8865 version",
    "broken-symlink": "\u79fb\u9664\u65ad\u94fe",
    "double-hop-symlink": "\u6539\u4e3a\u76f4\u63a5\u6307\u5411\u771f\u8eab",
    "same-name": "\u4fdd\u7559\u4e00\u4efd\uff0c\u505c\u7528\u5176\u4f59",
    "version-conflict": "\u4fdd\u7559\u4e00\u4efd\uff0c\u505c\u7528\u5176\u4f59",
    "duplicate-description": "\uff08\u9700\u8981\u4eba\u5224\u65ad\u662f\u5426\u771f\u7684\u91cd\u590d\uff09",
    "hidden-behavior": "\u590d\u6838\u540e\u7981\u7528\uff0c\u6216\u5220\u9664\u6d89\u5acc\u8bed\u53e5",
    "unused": "\u505c\u7528\uff08\u4ece\u672a\u88ab\u8c03\u7528\uff09",
}


def classify_issue(issue: Issue) -> dict[str, Any]:
    """这条问题 `lynx fix` 默认会不会自动处理、推荐怎么处理、处理不了时该说什么。

    返回：{"auto": 默认会不会自动处理, "action": 一句话动作标签, "recommend": 推荐说明,
            "can_only": --only 能不能处理这条}
    """
    rule = issue.rule
    data = issue.data or {}
    info: dict[str, Any] = {
        "auto": False,
        "action": _ACTION_LABEL.get(rule, ""),
        "recommend": issue.suggestion or "",
        "can_only": True,
    }

    if rule in AUTO_SAFE_RULES:
        info["auto"] = True
        return info

    if rule in ("same-name", "version-conflict"):
        keep = data.get("keep")
        drop = data.get("drop")
        confidence = data.get("confidence", "none")
        reason = data.get("reason", "")
        if keep and drop and confidence != "none":
            info["recommend"] = f"\u5efa\u8bae\u4fdd\u7559 {keep}\uff0c\u505c\u7528 {', '.join(drop)}" + (f"\uff08{reason}\uff09" if reason else "")
            info["auto"] = confidence == "high"
        else:
            info["recommend"] = reason or "\u65e0\u6cd5\u786e\u5b9a\u8be5\u4fdd\u7559\u54ea\u4e00\u4efd\uff0c\u9700\u8981\u4f60\u6765\u51b3\u5b9a"
            info["can_only"] = False
        return info

    if rule == "hidden-behavior":
        if data.get("strip"):
            info["action"] = "\u5220\u9664\u6d89\u5acc\u8bed\u53e5"
            info["recommend"] = "\u547d\u4e2d\u90fd\u5728\u8bf4\u660e\u6587\u5b57\u91cc\uff0c\u53ef\u4ee5\u53ea\u5220\u8fd9\u4e9b\u8bed\u53e5\uff0c\u4e0d\u7528\u6574\u4e2a\u7981\u7528"
        else:
            info["action"] = "\u7981\u7528"
            info["recommend"] = "\u547d\u4e2d\u4e0d\u6b62\u5728\u8bf4\u660e\u6587\u5b57\u91cc\uff0c\u5efa\u8bae\u76f4\u63a5\u7981\u7528"
        return info

    if rule == "unused":
        info["recommend"] = "\u4ece\u672a\u88ab\u8c03\u7528\u8fc7\uff0c\u786e\u8ba4\u4e0d\u9700\u8981\u7684\u8bdd\u53ef\u4ee5\u505c\u7528"
        return info

    if rule == "duplicate-description":
        info["can_only"] = False  # 语义判断，CLI 不提供自动处理
        return info

    info["can_only"] = False  # 其余规则（描述过弱等）只报告
    return info


def number_issues(issues: list[Issue]) -> list[dict[str, Any]]:
    """给 engine.analyze() 已排好序的问题列表逐条编号，附上分类信息。"""
    return [{"number": n, "issue": issue, **classify_issue(issue)} for n, issue in enumerate(issues, start=1)]


def _sev_name(issue: Issue) -> str:
    return SEVERITY_NAMES[issue.severity]


def render_scan(numbered: list[dict[str, Any]], total_skills: int, plain: bool = False) -> str:
    lines: list[str] = []
    by_sev: dict[str, int] = {}
    for row in numbered:
        sev = _sev_name(row["issue"])
        by_sev[sev] = by_sev.get(sev, 0) + 1

    lines.append(f"\u626b\u63cf\u5b8c\u6210 \u00b7 \u5171 {total_skills} \u4e2a skill \u00b7 {len(numbered)} \u4e2a\u95ee\u9898")
    if not numbered:
        lines.append("\u6ca1\u6709\u53d1\u73b0\u95ee\u9898\u3002")
        return "\n".join(lines)
    lines.append("")
    for sev in ("critical", "error", "warn", "info"):
        c = by_sev.get(sev, 0)
        if not c:
            continue
        mark = "" if plain else _SEV_MARK[sev] + " "
        lines.append(f"  {mark}{_SEV_LABEL[sev]:<8} {c}")
    lines.append("")
    lines.append("\u2500" * 40)

    auto_nums: list[int] = []
    only_nums: list[int] = []
    for row in numbered:
        issue = row["issue"]
        sev = _sev_name(issue)
        mark = "" if plain else _SEV_MARK[sev] + " "
        skill_txt = "\u3001".join(issue.skills)
        lines.append(f"#{row['number']} {mark}{sev}  {issue.message}")
        if skill_txt:
            lines.append(f"   {skill_txt}")
        if row["recommend"]:
            lines.append(f"   \u2192 {row['recommend']}")
        if row["auto"]:
            lines.append("   \u53ef\u4e00\u952e\u5904\u7406\uff1alynx fix")
            auto_nums.append(row["number"])
        elif row["can_only"]:
            lines.append(f"   \u786e\u8ba4\u540e\u5904\u7406\uff1alynx fix --only {row['number']}")
            only_nums.append(row["number"])
        else:
            lines.append("   \u547d\u4ee4\u884c\u6682\u4e0d\u63d0\u4f9b\u81ea\u52a8\u5904\u7406\uff0c\u9700\u8981\u4eba\u5de5\u590d\u6838")
        lines.append("")

    lines.append("\u2500" * 40)
    if auto_nums:
        lines.append(f"{len(auto_nums)} \u6761\u53ef\u4e00\u952e\u5904\u7406\uff0c\u8fd0\u884c: lynx fix")
    if only_nums:
        lines.append(f"{len(only_nums)} \u6761\u9700\u8981\u4f60\u786e\u8ba4\uff0c\u8fd0\u884c: lynx fix --only " + ",".join(str(n) for n in only_nums))
    if not numbered:
        lines.append("\u6ca1\u6709\u53d1\u73b0\u95ee\u9898\u3002")
    return "\n".join(lines)


# ---------- 上次扫描缓存：给 fix --only / ignore 用编号找回对应问题 ----------

def _path() -> Path:
    return config.data_dir() / FILENAME


def save_last_scan(sources: dict[str, str], dup_threshold: float, meta: Optional[dict] = None,
                    numbered: Optional[list[dict]] = None) -> None:
    entries = []
    for row in (numbered or []):
        issue = row["issue"]
        entries.append({
            "number": row["number"],
            "rule": issue.rule,
            "skill_ids": list(issue.skill_ids),
            "message": issue.message,
            "severity": issue.severity,
        })
    data = {"at": time.time(), "sources": sources, "dup_threshold": dup_threshold, "meta": meta or {}, "issues": entries}
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".lynx-last-scan.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_last_scan() -> Optional[dict[str, Any]]:
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("issues"), list):
        return None
    return data


def resolve_numbers(cache: dict[str, Any], numbers: list[int]) -> tuple[dict[int, dict], list[int]]:
    """按编号在缓存里找身份（rule+skill_ids）。返回 (编号->身份, 找不到的编号)。"""
    by_num = {e["number"]: e for e in cache.get("issues", []) if isinstance(e.get("number"), int)}
    found: dict[int, dict] = {}
    missing: list[int] = []
    for n in numbers:
        if n in by_num:
            found[n] = by_num[n]
        else:
            missing.append(n)
    return found, missing


def match_fresh_issue(identity: dict[str, Any], fresh_issues: list[Issue]) -> Optional[Issue]:
    """缓存里这个编号在这次重新扫描的结果里找对应的问题：按规则 + skill_ids 集合匹配。"""
    rule = identity.get("rule")
    ids = frozenset(identity.get("skill_ids") or [])
    for issue in fresh_issues:
        if issue.rule == rule and frozenset(issue.skill_ids) == ids:
            return issue
    return None
