"""Analyzer: 诊断引擎。跑规则，输出按严重度分级的问题清单。"""
from __future__ import annotations

from collections import defaultdict
from difflib import SequenceMatcher

from .models import CRITICAL, ERROR, WARN, INFO, Issue, Skill


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


class Analyzer:
    def __init__(self, skills: list[Skill], dup_threshold: float = 0.82):
        self.skills = skills
        self.dup_threshold = dup_threshold
        self.issues: list[Issue] = []

    def run(self) -> list[Issue]:
        self.issues = []
        self._check_duplicates()
        self._check_same_name()
        self._check_missing_metadata()
        self._check_dependencies()
        self._check_vague_description()
        self._check_nonstandard_location()
        self._check_version_duplicates()
        self.issues.sort(key=lambda i: (i.severity, -len(i.skills)))
        return self.issues

    # ---- 规则 ----

    def _check_duplicates(self):
        """功能重复：description 相似度超过阈值，两两比较。"""
        n = len(self.skills)
        reported: set[tuple[str, str]] = set()
        for i in range(n):
            for j in range(i + 1, n):
                a, b = self.skills[i], self.skills[j]
                if not a.description or not b.description:
                    continue
                sim = _similarity(a.description, b.description)
                if sim >= self.dup_threshold:
                    key = tuple(sorted([a.name, b.name]))
                    if key in reported:
                        continue
                    reported.add(key)
                    self.issues.append(Issue(
                        rule="duplicate-description",
                        severity=WARN,
                        message=f"功能疑似重复（描述相似度 {sim:.0%}）",
                        skills=[a.name, b.name],
                        suggestion="对比两者，保留更完整/更常用的那个，另一个可禁用或合并。",
                    ))

    def _check_same_name(self):
        """同名 skill 多个。"""
        by_name = defaultdict(list)
        for s in self.skills:
            by_name[s.name].append(s)
        for name, group in by_name.items():
            if len(group) > 1:
                self.issues.append(Issue(
                    rule="same-name",
                    severity=CRITICAL,
                    message=f"存在 {len(group)} 个同名 skill",
                    skills=[s.name for s in group],
                    suggestion="同名会导致调用冲突，选择错误的实现。保留一个，其余重命名或删除。",
                ))

    def _check_missing_metadata(self):
        """缺失元数据：无 version / 无 description。"""
        for s in self.skills:
            if not s.version:
                self.issues.append(Issue(
                    rule="missing-version",
                    severity=WARN,
                    message="缺少 version 字段",
                    skills=[s.name],
                    suggestion="在 SKILL.md frontmatter 里补 version: x.y.z，便于追踪和升级。",
                ))
            if not s.description:
                self.issues.append(Issue(
                    rule="missing-description",
                    severity=ERROR,
                    message="缺少 description 字段",
                    skills=[s.name],
                    suggestion="description 决定 skill 能否被正确触发，必须写清楚何时用、何时别用。",
                ))

    def _check_dependencies(self):
        """依赖：声明了但缺失 / 隐式依赖。"""
        names = {s.name for s in self.skills}
        for s in self.skills:
            for dep in s.dependencies:
                if dep not in names:
                    self.issues.append(Issue(
                        rule="missing-dependency",
                        severity=ERROR,
                        message=f"依赖了不存在的 skill",
                        skills=[s.name, dep],
                        suggestion="检查依赖名是否拼写正确，或先安装被依赖的 skill。",
                    ))

    def _check_vague_description(self):
        """描述含糊：中文按字符数，英文按词数。"""
        import re
        for s in self.skills:
            if not s.description:
                continue
            has_cjk = bool(re.search(r"[\u4e00-\u9fff]", s.description))
            if has_cjk:
                length = len(s.description)
                if length < 40:
                    self.issues.append(Issue(
                        rule="vague-description",
                        severity=INFO,
                        message=f"描述过短（{length} 字符），可能触发不准",
                        skills=[s.name],
                        suggestion="补充触发场景和反例，提升模型选中的准确率。",
                    ))
            else:
                words = len(s.description.split())
                if words < 8:
                    self.issues.append(Issue(
                        rule="vague-description",
                        severity=INFO,
                        message=f"描述过短（{words} 词），可能触发不准",
                        skills=[s.name],
                        suggestion="补充触发场景和反例，提升模型选中的准确率。",
                    ))

    def _check_nonstandard_location(self):
        """目录不规范：不在标准 skills 目录。bundled 来源除外（本就该在应用目录）。"""
        import os
        home = os.path.expanduser("~")
        standard_dirs = [
            os.path.join(home, ".config", "alma", "skills"),
            os.path.join(home, ".claude", "skills"),
        ]
        for s in self.skills:
            if s.source == "bundled":
                continue
            if not any(s.path.startswith(d) for d in standard_dirs):
                self.issues.append(Issue(
                    rule="nonstandard-location",
                    severity=INFO,
                    message="目录不在标准 skills 位置",
                    skills=[s.name],
                    suggestion="统一收口到 skills/<name>/SKILL.md 结构。",
                ))

    def _check_version_duplicates(self):
        """同一 skill 多版本并存（按 name 归一后版本不同）。"""
        by_base = defaultdict(list)
        for s in self.skills:
            base = s.name.rsplit("-", 1)[0] if s.name.rsplit("-", 1)[-1].isdigit() else s.name
            by_base[base].append(s)
        for base, group in by_base.items():
            versions = {s.version for s in group if s.version}
            if len(versions) > 1:
                self.issues.append(Issue(
                    rule="version-conflict",
                    severity=CRITICAL,
                    message=f"同一 skill 存在多个版本：{', '.join(sorted(versions))}",
                    skills=[s.name for s in group],
                    suggestion="锁定唯一版本，删除旧版，避免运行结果不一致。",
                ))
