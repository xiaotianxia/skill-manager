'''同内容归并：同一个 skill 装在多个应用 / 多个目录里，只留一条，其余记入 installs。

判断：frontmatter 的 name 相同，且 SKILL.md 内容完全相同。内容不同的同名 skill 不合并，交给 same-name 规则去报。
代表（卡片上展示的那条）按范围优先级挑：用户级 > 项目级 > 插件 > 内置 > 运行态；同级按路径排序，结果稳定。
只对带 scope 的 skill 生效（全局发现模式）；默认三个目录的老模式不动，仍由 duplicate 规则处理。
'''
from __future__ import annotations

import hashlib
import os
from typing import Any

from .models import Skill

_RANK = {'user': 0, 'project': 1, 'plugin': 2, 'builtin': 3, 'runtime': 4}


def _key(s: Skill) -> tuple[str, str]:
    real = s.real_path or s.path
    try:
        with open(os.path.join(real, 'SKILL.md'), 'rb') as f:
            digest = hashlib.sha1(f.read()).hexdigest()
    except OSError:
        digest = 'unreadable:' + real      # 读不了的不归并，免得误伤
    return s.name, digest


def _entry(s: Skill) -> dict[str, str]:
    return {'id': s.id, 'path': s.path, 'source': s.source, 'agent': s.agent, 'scope': s.scope,
            'link': bool(s.link_chain), 'aliases': list(s.alias_entries)}


def merge_installs(skills: list[Skill]) -> list[Skill]:
    groups: dict[tuple[str, str], list[Skill]] = {}
    for s in skills:
        if s.link_broken or not s.scope:
            continue
        groups.setdefault(_key(s), []).append(s)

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
        locs += [(a.get('path'), a.get('source'), True) for a in m.get('aliases') or []]
        for path, source, link in locs:
            if path and source and path not in seen:
                seen.add(path)
                out.append({'path': path, 'source': source, 'link': link})
    return out
