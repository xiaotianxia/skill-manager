"""Reporter: 输出统一索引 JSON 和人类可读的体检报告。"""
from __future__ import annotations

import json
from typing import Any

from .models import SEVERITY_NAMES, Issue, Skill

_SEV_ORDER = {"critical": 0, "error": 1, "warn": 2, "info": 3}
_SEV_MARK = {"critical": "🔴", "error": "🟠", "warn": "🟡", "info": "🔵"}


def build_index(skills: list[Skill]) -> dict[str, Any]:
    return {
        "generated_by": "skill-manager",
        "total": len(skills),
        "skills": [s.to_dict() for s in skills],
    }


def save_index(skills: list[Skill], path: str) -> str:
    data = build_index(skills)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def render_report(skills: list[Skill], issues: list[Issue]) -> str:
    lines: list[str] = []
    lines.append(f"# Skill 体检报告")
    lines.append(f"共扫描 {len(skills)} 个 skill，发现 {len(issues)} 个问题。")
    lines.append("")

    by_sev: dict[str, list[Issue]] = {}
    for i in issues:
        sev_name = SEVERITY_NAMES[i.severity]
        by_sev.setdefault(sev_name, []).append(i)

    for sev in ["critical", "error", "warn", "info"]:
        group = by_sev.get(sev, [])
        if not group:
            continue
        lines.append(f"## {_SEV_MARK[sev]} {sev.upper()}（{len(group)}）")
        for i in group:
            skill_txt = ", ".join(f"`{s}`" for s in i.skills)
            lines.append(f"- {i.message}：{skill_txt}")
            if i.suggestion:
                lines.append(f"  → {i.suggestion}")
        lines.append("")

    return "\n".join(lines)
