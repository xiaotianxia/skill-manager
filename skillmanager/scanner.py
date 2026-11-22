"""Scanner: 遍历多个目录源，解析 SKILL.md 的 frontmatter 与结构。"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Optional

import yaml

from .models import Skill

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*", re.DOTALL)


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """返回 (frontmatter dict, 去掉 frontmatter 后的正文)。解析失败则返回 ({}, 原文)。"""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    raw = m.group(1)
    body = text[m.end():]
    try:
        data = yaml.safe_load(raw) or {}
    except yaml.YAMLError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return data, body


def _extract_deps(fm: dict[str, Any]) -> tuple[list[str], list[str]]:
    """从 metadata.requires 里提取 skill 依赖和 bin 依赖。"""
    meta = fm.get("metadata") or {}
    req = meta.get("requires") or {}
    if not isinstance(req, dict):
        return [], []
    skills = req.get("skills") or []
    bins = req.get("bins") or []
    if not isinstance(skills, list):
        skills = []
    if not isinstance(bins, list):
        bins = []
    return [str(s) for s in skills], [str(b) for b in bins]


def scan_skill_dir(dir_path: Path, source: str) -> list[Skill]:
    """扫描一个目录，把它下面所有含 SKILL.md 的子目录当成 skill。"""
    skills: list[Skill] = []
    if not dir_path.is_dir():
        return skills

    for entry in sorted(dir_path.iterdir()):
        if not entry.is_dir():
            continue
        skill_md = entry / "SKILL.md"
        if not skill_md.is_file():
            continue

        try:
            text = skill_md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        fm, _body = _parse_frontmatter(text)
        deps, bins = _extract_deps(fm)

        file_count = sum(
            1 for p in entry.rglob("*") if p.is_file() and ".git" not in p.parts
        )

        skills.append(Skill(
            name=str(fm.get("name") or entry.name),
            path=str(entry),
            source=source,
            description=str(fm.get("description") or "").strip(),
            version=fm.get("version"),
            dependencies=deps,
            bins=bins,
            license=fm.get("license"),
            disable_model_invocation=bool(fm.get("disable-model-invocation", False)),
            file_count=file_count,
            raw=fm,
        ))
    return skills


def scan_sources(sources: dict[str, str]) -> list[Skill]:
    """扫描多个源。sources: {source_label: dir_path}"""
    all_skills: list[Skill] = []
    for label, path in sources.items():
        all_skills.extend(scan_skill_dir(Path(path), label))
    return all_skills
