"""Analyzer: 诊断引擎。跑规则，输出按严重度分级的问题清单。

Issue 同时带 skills（展示用名字，可能重名）和 skill_ids（精确引用）。
"""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

from . import config
from .installs import conflicting_variants, locations
from .models import CRITICAL, ERROR, WARN, INFO, Issue, Skill


def _ids(group: list[Skill]) -> list[str]:
    return [s.id for s in group]


def _names(group: list[Skill]) -> list[str]:
    return [s.name for s in group]


class Analyzer:
    def __init__(self, skills: list[Skill], dup_threshold: float = 0.82, check_dups: bool = True):
        self.skills = skills
        self.dup_threshold = dup_threshold
        self.check_dups = check_dups   # 引擎用 checks.check_duplicates 重做了重复检测，会关掉这里避免白算
        self.issues: list[Issue] = []

    def run(self) -> list[Issue]:
        self.issues = []
        self._check_load_errors()
        self._check_same_name()
        if self.check_dups:
            self._check_duplicates()
        self._check_missing_metadata()
        self._check_dependencies()
        self._check_vague_description()
        self._check_nonstandard_location()
        self.issues.sort(key=lambda i: (i.severity, -len(i.skills)))
        return self.issues

    # ---- 规则 ----

    def _check_load_errors(self):
        """frontmatter 损坏 / 文件读不出来：单独报，不再连带误报 missing-*。"""
        for s in self.skills:
            if s.load_error:
                self.issues.append(Issue(
                    rule="invalid-frontmatter",
                    severity=ERROR,
                    message=f"SKILL.md 无法正确解析：{s.load_error}",
                    skills=[s.name],
                    skill_ids=[s.id],
                    suggestion="SKILL.md 必须以 --- 开头的 YAML frontmatter 起始，且包含 name / description。",
                ))

    def _check_same_name(self):
        """同名 skill 多个。版本不一致时报更具体的 version-conflict，否则报 same-name（不重复报）。"""
        by_name: dict[str, list[Skill]] = defaultdict(list)
        for s in self.skills:
            by_name[s.name].append(s)
        for name, members in by_name.items():
            if len(members) < 2:
                continue
            conflicts = conflicting_variants({skill.id: locations(skill) for skill in members})
            group = [skill for skill in members if skill.id in conflicts]
            if len(group) < 2:
                continue
            where = "、".join(s.source for s in group)
            versions = sorted({s.version for s in group if s.version})
            if len(versions) > 1:
                self.issues.append(Issue(
                    rule="version-conflict",
                    severity=CRITICAL,
                    message=f"同名 skill「{name}」存在多个版本：{', '.join(versions)}（来源：{where}）",
                    skills=_names(group),
                    skill_ids=_ids(group),
                    suggestion="比较目录差异后，选择共享一个版本、停用其他安装或保持独立。",
                ))
            else:
                self.issues.append(Issue(
                    rule="same-name",
                    severity=CRITICAL,
                    message=f"存在 {len(group)} 个同名 skill（来源：{where}）",
                    skills=_names(group),
                    skill_ids=_ids(group),
                    suggestion="核对调用范围和目录差异，选择共享一份、停用其他安装或保持独立。",
                ))

    def _check_duplicates(self):
        """功能重复：description 相似度超过阈值，两两比较。同名的已由 same-name 覆盖，这里不再重复报。"""
        cands = [s for s in self.skills if s.description and not s.load_error]
        n = len(cands)
        for i in range(n):
            a = cands[i]
            for j in range(i + 1, n):
                b = cands[j]
                if a.name == b.name or (a.agent, a.scope) != (b.agent, b.scope):
                    continue
                sm = SequenceMatcher(None, a.description.lower(), b.description.lower())
                # real_quick_ratio / quick_ratio 是 ratio 的上界，低于阈值可直接跳过
                if sm.real_quick_ratio() < self.dup_threshold or sm.quick_ratio() < self.dup_threshold:
                    continue
                sim = sm.ratio()
                if sim >= self.dup_threshold:
                    self.issues.append(Issue(
                        rule="duplicate-description",
                        severity=WARN,
                        message=f"功能疑似重复（描述相似度 {sim:.0%}）",
                        skills=[a.name, b.name],
                        skill_ids=[a.id, b.id],
                        suggestion="对比两者，保留更完整/更常用的那个，另一个可禁用或合并。",
                    ))

    def _check_missing_metadata(self):
        """缺失元数据：无 version / 无 description。解析失败的 skill 已由 invalid-frontmatter 报告，跳过。"""
        for s in self.skills:
            if s.load_error:
                continue
            if s.version is None:
                protected = config.protect_reason(s)
                suggestion = (
                    f"{protected}，本工具不会修改；需由上游在新版本里补 version。"
                    if protected
                    else "Lynx 已按内容指纹追踪这个 skill 的变化，不需要为此改文件；要对外发布时再在 frontmatter 里补 version（也可用 --fix 补）。"
                )
                self.issues.append(Issue(
                    rule="missing-version",
                    severity=INFO,
                    message="缺少 version 字段",
                    skills=[s.name],
                    skill_ids=[s.id],
                    suggestion=suggestion,
                ))
            if not s.description:
                self.issues.append(Issue(
                    rule="missing-description",
                    severity=ERROR,
                    message="缺少 description 字段",
                    skills=[s.name],
                    skill_ids=[s.id],
                    suggestion="description 决定 skill 能否被正确触发，必须写清楚何时用、何时别用。",
                ))

    def _check_dependencies(self):
        """依赖：声明了但缺失。"""
        names = {s.name for s in self.skills}
        for s in self.skills:
            for dep in s.dependencies:
                if dep not in names:
                    self.issues.append(Issue(
                        rule="missing-dependency",
                        severity=ERROR,
                        message="依赖了不存在的 skill",
                        skills=[s.name, dep],
                        skill_ids=[s.id],
                        suggestion="检查依赖名是否拼写正确，或先安装被依赖的 skill。",
                    ))

    def _check_vague_description(self):
        """描述含糊：中文按字符数，英文按词数。"""
        for s in self.skills:
            if not s.description:
                continue
            if re.search(r"[\u4e00-\u9fff]", s.description):
                length = len(s.description)
                too_short = length < 40
                msg = f"描述过短（{length} 字符），可能触发不准"
            else:
                length = len(s.description.split())
                too_short = length < 8
                msg = f"描述过短（{length} 词），可能触发不准"
            if too_short:
                self.issues.append(Issue(
                    rule="vague-description",
                    severity=INFO,
                    message=msg,
                    skills=[s.name],
                    skill_ids=[s.id],
                    suggestion="补充触发场景和反例，提升模型选中的准确率。",
                ))

    def _check_nonstandard_location(self):
        """目录不规范：不在标准 skills 目录。bundled 来源除外（本就该在应用目录）。"""
        standard = config.standard_dirs()
        for s in self.skills:
            if s.source == config.BUNDLED_LABEL or s.scope:
                continue   # 全局发现模式（带 scope）的目录本来就散在各处，不按三个标准目录判定
            if not any(config.is_under(s.path, d) for d in standard):
                self.issues.append(Issue(
                    rule="nonstandard-location",
                    severity=INFO,
                    message="目录不在标准 skills 位置",
                    skills=[s.name],
                    skill_ids=[s.id],
                    suggestion="统一收口到 skills/<name>/SKILL.md 结构。",
                ))
