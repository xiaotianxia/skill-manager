"""Summary: 页面需要的汇总数据都在后端算好（健康分、结论枚举、按规则统计、可修复数）。

前端只渲染，不再自己数、自己打分。结论只返回枚举 code，文案见 catalog.py。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from . import config
from .catalog import FIX_AUTO, RULES
from .fixer import APPLIED, FAILED, PLANNED, SKIPPED
from .models import CRITICAL, ERROR, INFO, SEVERITY_NAMES, WARN, Issue, Skill

# 每个 skill 只计它最严重的问题，避免海量同类 warn 把分数清零。值是该 skill 的「干净度」。
_WEIGHT = {CRITICAL: 0.0, ERROR: 0.3, WARN: 0.6, INFO: 0.85}

GOOD_MIN = 80       # 分数 >= 80：good
ATTENTION_MIN = 50  # 分数 >= 50：attention，否则 critical


def health_score(skills: list[Skill], issues: list[Issue]) -> int:
    if not skills:
        return 100
    worst: dict[str, int] = {}
    for i in issues:
        for sid in i.skill_ids:
            if sid not in worst or i.severity < worst[sid]:
                worst[sid] = i.severity
    total = sum(_WEIGHT[worst[s.id]] if s.id in worst else 1.0 for s in skills)
    return int(100 * total / len(skills) + 0.5)


def verdict_code(total: int, issues: list[Issue], score: int) -> str:
    if total == 0:
        return "empty"
    if not issues:
        return "healthy"
    if score < ATTENTION_MIN:
        return "critical"
    if score < GOOD_MIN:
        return "attention"
    # 分数不错但存在 critical 级问题，不能报「状态良好」
    if any(i.severity == CRITICAL for i in issues):
        return "attention"
    return "good"


def fixable_skill_ids(skills: list[Skill], issues: list[Issue]) -> set[str]:
    """真正能被工具自动修复的 skill：规则支持自动修复，且 skill 不在受保护位置。"""
    by_id = {s.id: s for s in skills}
    out: set[str] = set()
    for i in issues:
        if RULES.get(i.rule, {}).get("fix_mode") != FIX_AUTO:
            continue
        for sid in i.skill_ids:
            s = by_id.get(sid)
            if s is not None and not config.protect_reason(s):
                out.add(sid)
    return out


def build_summary(skills: list[Skill], issues: list[Issue]) -> dict[str, Any]:
    score = health_score(skills, issues)
    fixable = fixable_skill_ids(skills, issues)

    by_severity = {name: 0 for name in SEVERITY_NAMES.values()}
    groups: dict[str, list[Issue]] = defaultdict(list)
    for i in issues:
        by_severity[SEVERITY_NAMES[i.severity]] += 1
        groups[i.rule].append(i)

    by_rule = []
    for rule, group in groups.items():
        ids = {sid for i in group for sid in i.skill_ids}
        by_rule.append({
            "rule": rule,
            "severity": SEVERITY_NAMES[min(i.severity for i in group)],
            "count": len(group),
            "skill_count": len(ids),
            "fixable_skill_count": len(ids & fixable) if RULES.get(rule, {}).get("fix_mode") == FIX_AUTO else 0,
        })
    sev_rank = {name: rank for rank, name in SEVERITY_NAMES.items()}
    by_rule.sort(key=lambda r: (sev_rank[r["severity"]], -r["count"], r["rule"]))

    return {
        "health": {"score": score, "verdict": verdict_code(len(skills), issues, score)},
        "by_severity": by_severity,
        "by_rule": by_rule,
        "fixable_count": len(fixable),
    }


def count_statuses(results) -> dict[str, int]:
    c = Counter(r.status for r in results)
    return {s: c.get(s, 0) for s in (APPLIED, PLANNED, SKIPPED, FAILED)}


def fix_outcome(counts: dict[str, int], dry_run: bool) -> str:
    """修复结论枚举，文案见 catalog.FIX_OUTCOMES。"""
    if dry_run:
        return "preview_ready" if counts[PLANNED] else "nothing_to_fix"
    if counts[FAILED] and counts[APPLIED]:
        return "partial"
    if counts[FAILED]:
        return "failed"
    if counts[APPLIED]:
        return "applied"
    return "nothing_to_fix"
