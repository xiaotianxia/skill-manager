"""Fixer: 半自动治理。安全的改动才自动执行，危险的只出建议。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .models import Issue, Skill

_FM_START = re.compile(r"^(---)\s*\n", re.MULTILINE)


class FixResult:
    """一次修复的结果。"""

    def __init__(self, skill_name: str, action: str, applied: bool, detail: str):
        self.skill_name = skill_name
        self.action = action
        self.applied = applied
        self.detail = detail

    def __repr__(self) -> str:
        mark = "✓" if self.applied else "·"
        return f"{mark} {self.action}  `{self.skill_name}`  {self.detail}"


class Fixer:
    """只做安全修复：补 version。其他危险操作只给建议。"""

    def __init__(self, skills: list[Skill], issues: list[Issue]):
        self.skills = {s.name: s for s in skills}
        self.issues = issues

    def plan(self, version: str = "0.1.0") -> list[FixResult]:
        """生成修复计划（dry-run），不落盘。"""
        results: list[FixResult] = []
        for issue in self.issues:
            if issue.rule == "missing-version":
                for name in issue.skills:
                    if name in self.skills:
                        results.append(FixResult(
                            skill_name=name,
                            action="add-version",
                            applied=False,
                            detail=f"补 version: {version}",
                        ))
        return results

    def apply(self, version: str = "0.1.0", dry_run: bool = False) -> list[FixResult]:
        """执行安全修复。dry_run=True 只返回计划不写盘。"""
        results: list[FixResult] = []
        for issue in self.issues:
            if issue.rule != "missing-version":
                continue
            for name in issue.skills:
                skill = self.skills.get(name)
                if not skill:
                    continue
                path = Path(skill.path) / "SKILL.md"
                if not path.is_file():
                    results.append(FixResult(name, "add-version", False, "SKILL.md 不存在"))
                    continue
                if dry_run:
                    results.append(FixResult(name, "add-version", False, f"将补 version: {version}"))
                    continue
                ok, detail = self._add_version(path, version)
                results.append(FixResult(name, "add-version", ok, detail))
        return results

    def _add_version(self, path: Path, version: str) -> tuple[bool, str]:
        """在 frontmatter 里补 version 字段。返回 (是否成功, 说明)。"""
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            return False, f"读取失败: {e}"

        if re.search(r"^version:\s*\S+", text, re.MULTILINE):
            return False, "已有 version，跳过"

        m = _FM_START.search(text)
        if not m:
            return False, "无 frontmatter，跳过"

        insert_pos = m.end()
        new_text = text[:insert_pos] + f"version: {version}\n" + text[insert_pos:]

        try:
            path.write_text(new_text, encoding="utf-8")
        except OSError as e:
            return False, f"写入失败: {e}"
        return True, f"已补 version: {version}"


def render_fix_plan(results: list[FixResult]) -> str:
    lines = ["# 修复计划"]
    applied = [r for r in results if r.applied]
    planned = [r for r in results if not r.applied]
    lines.append(f"安全修复 {len(planned)} 项（dry-run 预览）")
    for r in planned:
        lines.append(f"- {r}")
    if applied:
        lines.append(f"\n已执行 {len(applied)} 项：")
        for r in applied:
            lines.append(f"- {r}")
    return "\n".join(lines)


def suggest_manual_fixes(issues: list[Issue]) -> str:
    """把危险/需人工的操作列成建议。"""
    lines = ["\n# 需要人工确认的操作（本工具不自动执行）"]
    handled = {"missing-version"}
    manual = [i for i in issues if i.rule not in handled]
    if not manual:
        lines.append("（无）")
        return "\n".join(lines)
    for i in manual:
        skill_txt = ", ".join(f"`{s}`" for s in i.skills)
        lines.append(f"- [{i.rule}] {i.message}：{skill_txt}")
        if i.suggestion:
            lines.append(f"  → {i.suggestion}")
    return "\n".join(lines)
