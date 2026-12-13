'''「这不是问题」：用户可以对任意一条问题标记忽略，记在 Lynx 自己的数据目录（~/.skill-manager/ignores.json），不改 skill 文件。

一条问题的身份 = 规则 + 涉及的 skill 真实路径（排序后）。同时记下这些目录当时的内容哈希：
内容一变（比如更新后真的变坏了），忽略就自动失效，问题重新出现。和夹带行为的「标记为信任」是同一个思路，但对所有规则通用。
引擎每次扫描后统一过滤，CLI 和界面看到的是同一份结果；还对得上的忽略条目由界面在「已忽略」里列出，可以随时恢复。
'''
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from . import config

FILENAME = 'ignores.json'
MAX_REASON = 200
_lock = threading.Lock()


def path() -> Path:
    return config.data_dir() / FILENAME


def _root(skill) -> str:
    return os.path.realpath(skill.real_path or skill.path)


def _hash(root: str) -> str:
    '''目录型 skill 用和「标记为信任」同一套内容哈希；单文件 skill 直接哈希文件内容。读不出来当作空。'''
    try:
        if os.path.isfile(root):
            with open(root, 'rb') as f:
                return hashlib.sha1(f.read()).hexdigest()
        from .hidden import content_hash
        return content_hash(root)
    except OSError:
        return ''


def issue_key(rule: str, roots: Iterable[str]) -> str:
    return rule + '|' + '|'.join(sorted(set(roots)))


def load() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    entries = data.get('entries') if isinstance(data, dict) else None
    return entries if isinstance(entries, dict) else {}


def save(entries: dict[str, dict[str, Any]]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix='.ignores.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump({'entries': entries}, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _roots_of(issue, by_id: dict[str, str]) -> Optional[list[str]]:
    roots = [by_id.get(sid) for sid in issue.skill_ids]
    return roots if roots and all(roots) else None  # type: ignore[return-value]


def _valid(entry: Any, roots: Iterable[str]) -> bool:
    hashes = entry.get('hashes') if isinstance(entry, dict) else None
    return isinstance(hashes, dict) and all(hashes.get(r) == _hash(r) for r in set(roots))


def filter_issues(skills: list, issues: list, entries: Optional[dict] = None) -> list:
    '''去掉用户标为「不是问题」、且涉及的 skill 内容没变的问题。没有任何忽略条目时原样返回。'''
    entries = load() if entries is None else entries
    if not entries:
        return list(issues)
    by_id = {s.id: _root(s) for s in skills}
    out = []
    for i in issues:
        roots = _roots_of(i, by_id)
        e = entries.get(issue_key(i.rule, roots)) if roots else None
        if e is not None and _valid(e, roots):
            continue
        out.append(i)
    return out


def add(entries: dict, issue, skills: list, reason: str) -> Optional[str]:
    '''把一条问题记成忽略（只改 entries，由调用方 save）。找不到涉及的 skill 返回 None。'''
    by_id = {s.id: _root(s) for s in skills}
    roots = _roots_of(issue, by_id)
    if not roots:
        return None
    key = issue_key(issue.rule, roots)
    entries[key] = {
        'rule': issue.rule,
        'roots': sorted(set(roots)),
        'names': list(issue.skills),
        'reason': (reason or '').strip()[:MAX_REASON],
        'at': int(time.time()),
        'hashes': {r: _hash(r) for r in set(roots)},
    }
    return key


def active(skills: list, entries: Optional[dict] = None) -> list[dict[str, Any]]:
    '''现在还对得上的忽略条目（涉及的 skill 都还在、内容没变），新的在前。'''
    entries = load() if entries is None else entries
    if not entries:
        return []
    id_by_root: dict[str, str] = {}
    for s in skills:
        id_by_root.setdefault(_root(s), s.id)
    out = []
    for key, e in entries.items():
        if not isinstance(e, dict):
            continue
        roots = [r for r in (e.get('roots') or []) if isinstance(r, str)]
        ids = [id_by_root.get(r) for r in roots]
        if not ids or not all(ids) or not _valid(e, roots):
            continue
        out.append({
            'key': key,
            'rule': e.get('rule', ''),
            'skill_ids': ids,
            'skills': e.get('names') or [],
            'reason': e.get('reason') or '',
            'at': e.get('at'),
        })
    out.sort(key=lambda x: -(x['at'] or 0))
    return out


@contextlib.contextmanager
def locked():
    '''读改写 ignores.json 时持有：线程锁 + 跨进程文件锁。'''
    with _lock, config.file_lock(path()):
        yield


def update(fn):
    '''锁内完成 load → fn(entries) → 有变化才 save，返回 fn 的结果。
    不能在锁外先 load 再 save：中间别人恢复或标记的条目会被这份旧数据覆盖掉。'''
    with locked():
        entries = load()
        before = json.dumps(entries, sort_keys=True, default=str)
        out = fn(entries)
        if json.dumps(entries, sort_keys=True, default=str) != before:
            save(entries)
        return out


def remove(keys: Iterable[str]) -> int:
    '''恢复（取消忽略），返回实际删掉的条数。'''
    with locked():
        entries = load()
        n = sum(1 for k in set(keys) if entries.pop(k, None) is not None)
        if n:
            save(entries)
        return n
