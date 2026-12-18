'''同内容归并：同一个 skill 装在多个应用 / 多个目录里，只留一条，其余记入 installs。

判断：同名且目录内容、文件执行位、软链目标一致。保留所有入口的加载范围。
代表（卡片上展示的那条）按范围优先级挑：用户级 > 项目级 > 插件 > 内置 > 运行态；同级按路径排序，结果稳定。
只对带 scope 的 skill 生效（全局发现模式）；默认三个目录的老模式不动，仍由 duplicate 规则处理。
'''
from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from typing import Any

from . import backup
from .models import Skill

_RANK = {'user': 0, 'project': 1, 'plugin': 2, 'builtin': 3, 'runtime': 4}


def directory_tree(path: str) -> dict:
    state = backup.snapshot(os.path.realpath(path))
    if state['kind'] != 'dir' or not os.path.isfile(os.path.join(path, 'SKILL.md')):
        raise backup.BackupError(f'安装目录已变化：{path}')
    entries = {name: ('file', sha, state['modes'][name] & 0o111) for name, sha in state['files'].items()}
    entries.update({name: ('link', target) for name, target in state['links'].items()})
    entries.update({name: ('dir',) for name in state['dirs']})
    return entries


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _entry(s: Skill) -> dict[str, Any]:
    return {'id': s.id, 'path': s.path, 'source': s.source, 'agent': s.agent, 'scope': s.scope,
            'link': bool(s.link_chain), 'aliases': list(s.alias_entries)}


def locations(skill: Skill) -> list[dict[str, Any]]:
    entries = []
    for member in skill.installs or [_entry(skill)]:
        primary = {key: value for key, value in member.items() if key != 'aliases'}
        entries.append(primary)
        for alias in member.get('aliases', []):
            entries.append({**primary, 'link': True, **alias})
    return entries


def conflicting_variants(variants: dict[str, list]) -> set[str]:
    scopes: dict[tuple, set[str]] = {}
    for key, members in variants.items():
        for entry in members:
            scope = entry['scope']
            project = entry['source'] if scope == 'project' else ''
            scopes.setdefault((entry['agent'], scope, project), set()).add(key)
    return {key for keys in scopes.values() if len(keys) > 1 for key in keys}


def merge_installs(skills: list[Skill]) -> list[Skill]:
    groups: dict[tuple[str, str], list[Skill]] = {}
    counts = Counter(skill.name for skill in skills if skill.scope and not skill.link_broken)
    for s in skills:
        if s.link_broken or not s.scope or counts[s.name] < 2:
            continue
        try:
            key = digest(directory_tree(s.path))
        except (OSError, backup.BackupError):
            continue
        groups.setdefault((s.name, key), []).append(s)

    drop: set[str] = set()
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda m: (_RANK.get(m.scope, 9), m.path))
        rep = members[0]
        rep.installs = [_entry(m) for m in members]
        drop.update(m.id for m in members[1:])
    return [s for s in skills if s.id not in drop]


def elsewhere(s: Skill) -> list[dict[str, Any]]:
    """卡片之外，这个 skill 还出现在哪些位置：归并掉的同内容副本，加上指向同一真实目录的软链（含副本的软链）。

    「全部技能」按卡片的来源分组；这些位置所在的目录分组会提示「另有 N 个在其他分组」。
    """
    out: list[dict[str, Any]] = []
    seen = {s.path}
    for m in s.installs or [_entry(s)]:
        locs = [(m.get('path'), m.get('source'), bool(m.get('link')))]
        locs += [(a.get('path'), a.get('source'), a.get('link', True)) for a in m.get('aliases') or []]
        for path, source, link in locs:
            if path and source and path not in seen:
                seen.add(path)
                out.append({'path': path, 'source': source, 'link': link})
    return out
