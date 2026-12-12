"""规则目录与结论枚举：页面上所有「结论性文案」的唯一来源。

前端不再写死任何规则标题、影响说明、修复建议、健康度文案；
后端在 /api/meta 里下发这份目录，扫描结果只带枚举 code（rule / verdict / outcome），
前端按 code 查表渲染。新增规则时只改这里，前端无需改动；
前端遇到目录里没有的 code 会退回到 Issue 自带的 message / suggestion。

文案里的 {占位符} 由前端用扫描/修复结果里的数值填充。
"""
from __future__ import annotations

from typing import Any

FIX_AUTO = "auto"       # 工具可以安全地自动修复
FIX_MANUAL = "manual"   # 只给建议，需要人工确认

FIX_MODES = {
    FIX_AUTO: "可一键修复",
    FIX_MANUAL: "需人工确认",
}

# 页面级的词汇（统计栏、分组标题等）
LABELS = {
    "stat_total": "skill 总数",
    "stat_issues": "发现问题",
    "stat_fixable": "可一键修复",
    "pipeline_title": "待处理",
    "drawer_impact": "影响",
    "drawer_fix": "修复",
    "drawer_skills": "涉及的 skill",
}

SEVERITIES = {
    "critical": "严重",
    "error": "错误",
    "warn": "警告",
    "info": "提示",
}

# 每条规则：标题 / 影响 / 修复方式 / 修复建议
RULES: dict[str, dict[str, str]] = {
    "invalid-frontmatter": {
        "title": "SKILL.md 无法解析",
        "impact": "frontmatter 损坏或文件读不出来，这个 skill 很可能根本加载不了。",
        "fix_mode": FIX_MANUAL,
        "fix_hint": "SKILL.md 必须以 --- 开头的 YAML frontmatter 起始，并包含 name / description。",
    },
    "same-name": {
        "title": "同名冲突",
        "impact": "同名 skill 会让调用落到错误的实现上。",
        "fix_mode": FIX_MANUAL,
        "fix_hint": "保留一个，其余重命名或删除。两份时可在治理向导里选保留哪一个，另一个会先备份再停用（可恢复）。",
    },
    "version-conflict": {
        "title": "版本冲突",
        "impact": "同名 skill 存在多个版本，运行结果可能不一致。",
        "fix_mode": FIX_MANUAL,
        "fix_hint": "锁定唯一版本，删除旧版。可在治理向导里选保留哪一个，另一个会先备份再停用（可恢复）。",
    },
    "duplicate-description": {
        "title": "功能重复",
        "impact": "多个 skill 描述高度相似，模型可能选错调用目标。",
        "fix_mode": FIX_MANUAL,
        "fix_hint": "对比两者，保留更完整的那个。在治理向导里选保留哪一个，另一个会先备份再停用（可恢复）；工具不会自动合并。",
    },
    "missing-version": {
        "title": "缺少版本号",
        "impact": "只是提示：Lynx 用内容指纹追踪变化，不靠 version 判断新旧（version 多半是占位符）。",
        "fix_mode": FIX_AUTO,
        "fix_hint": "不需要处理。要对外发布时可用 --fix 在 frontmatter 补上 version: {fix_version}，写入前自动备份。内置 skill 受保护，不会被修改。",
    },
    "missing-description": {
        "title": "缺少描述",
        "impact": "description 决定 skill 能否被正确触发，缺了就很难被选中。",
        "fix_mode": FIX_MANUAL,
        "fix_hint": "写清楚何时用、何时别用。",
    },
    "missing-dependency": {
        "title": "依赖缺失",
        "impact": "依赖的 skill 不存在，运行到依赖处会失败。",
        "fix_mode": FIX_MANUAL,
        "fix_hint": "检查依赖名是否拼写正确，或先安装被依赖的 skill。",
    },
    "vague-description": {
        "title": "描述含糊",
        "impact": "描述过短，模型可能触发不准。",
        "fix_mode": FIX_MANUAL,
        "fix_hint": "补充触发场景和反例。",
    },
    "nonstandard-location": {
        "title": "目录不规范",
        "impact": "skill 不在标准目录里，部分工具可能发现不了它。",
        "fix_mode": FIX_MANUAL,
        "fix_hint": "统一收口到 skills/<name>/SKILL.md 结构。",
    },
    "unused": {
        "title": "从没用过",
        "impact": "装了但没有任何调用记录，只会占用上下文预算。",
        "fix_mode": FIX_MANUAL,
        "fix_hint": "确认不用后在治理向导里停用（先备份，可恢复）；刚装的可以过几天再看，或标为「不是问题」。",
    },
}

# 健康结论枚举。tone 决定颜色（good / warn / bad / neutral），阈值在 summary.py。
VERDICTS: dict[str, dict[str, str]] = {
    "empty": {
        "label": "暂无 skill",
        "tone": "neutral",
        "headline": "还没有 skill",
        "detail": "当前扫描目录是空的。装一个 skill，或换一个目录再扫一次。",
    },
    "healthy": {
        "label": "健康",
        "tone": "good",
        "headline": "一切正常",
        "detail": "{total} 个 skill 都没有发现问题。",
    },
    "good": {
        "label": "状态良好",
        "tone": "good",
        "headline": "有少量问题",
        "detail": "共 {issue_count} 个问题，大多不影响使用。",
    },
    "attention": {
        "label": "需要关注",
        "tone": "warn",
        "headline": "有问题需要处理",
        "detail": "共 {issue_count} 个问题，建议逐项处理。",
    },
    "critical": {
        "label": "亟需治理",
        "tone": "bad",
        "headline": "问题较多",
        "detail": "共 {issue_count} 个问题，其中有会直接影响调用的严重问题。",
    },
}

FIX_STATUSES = {
    "applied": "已修复",
    "planned": "将修复",
    "skipped": "已跳过",
    "failed": "失败",
}

# 修复结论枚举（dry-run 预览 / 实际写盘）
FIX_OUTCOMES: dict[str, dict[str, str]] = {
    "preview_ready": {
        "title": "修复预览",
        "detail": "共 {planned} 项可安全修复。当前仍是 dry-run，不会写入磁盘。",
    },
    "nothing_to_fix": {
        "title": "没有可自动修复的项",
        "detail": "剩下的问题需要人工确认（跳过 {skipped} 项）。",
    },
    "applied": {
        "title": "修复完成",
        "detail": "已修复 {applied} 项，原文件已备份到 {backup_dir}。",
    },
    "partial": {
        "title": "部分修复",
        "detail": "已修复 {applied} 项，失败 {failed} 项，请查看失败原因。",
    },
    "failed": {
        "title": "修复失败",
        "detail": "{failed} 项写入失败，请查看失败原因。",
    },
}

DEFAULTS = {
    "fix_version": "0.1.0",
    "dup_threshold": 0.82,
    "include_bundled": True,
}


def build_meta() -> dict[str, Any]:
    from . import __version__

    return {
        "version": __version__,
        "defaults": DEFAULTS,
        "labels": LABELS,
        "severities": SEVERITIES,
        "rules": RULES,
        "verdicts": VERDICTS,
        "fix_modes": FIX_MODES,
        "fix_statuses": FIX_STATUSES,
        "fix_outcomes": FIX_OUTCOMES,
    }
