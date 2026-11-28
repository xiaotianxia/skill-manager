'''来源登记：回答「这个 skill 是谁、从哪来」。只读本机已有的登记，不联网。

优先级：用户登记（provenance.json）> 安装器 lock 文件 > 内置 > magpie 库 > 目录里有 .git。
都对不上就是「来源未知」，origin 为空 dict。
'''
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

from . import config


def lock_path() -> str:
    return os.path.join(config.home(), '.agents', '.skill-lock.json')


def magpie_skills_dir() -> str:
    return os.path.join(config.home(), '.config', 'magpie', 'library', 'skills')


def load_lock() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(Path(lock_path()).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    skills = data.get('skills') if isinstance(data, dict) else None
    return skills if isinstance(skills, dict) else {}


def load_registry() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(config.registry_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_registry(data: dict[str, dict[str, Any]]) -> None:
    path = config.registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.provenance.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def resolve(skill, lock: dict, reg: dict, magpie_dir: Optional[str]) -> dict[str, Any]:
    real = skill.real_path or skill.path
    base: dict[str, Any] = {}
    for key in (os.path.basename(skill.path.rstrip('/')), os.path.basename(real.rstrip('/')), skill.name):
        e = lock.get(key)
        if isinstance(e, dict):
            base = {
                'kind': 'lock',
                'ref': e.get('sourceUrl') or e.get('source') or '',
                'source': e.get('source'),
                'source_type': e.get('sourceType'),
                'hash': e.get('skillFolderHash'),
                'skill_path': e.get('skillPath'),
                'installed_at': e.get('installedAt'),
            }
            break
    if not base:
        if skill.source == config.BUNDLED_LABEL:
            base = {'kind': 'bundled', 'ref': 'Alma.app'}
        elif magpie_dir and config.is_under(real, magpie_dir):
            base = {'kind': 'magpie', 'ref': 'magpie library'}
        elif os.path.isdir(os.path.join(real, '.git')):
            base = {'kind': 'git', 'ref': real}
    entry = reg.get(real)
    if isinstance(entry, dict):
        base = {**base, **entry}
    return base


def annotate(skills: list) -> None:
    lock = load_lock()
    reg = load_registry()
    mag = magpie_skills_dir()
    mag = mag if os.path.isdir(mag) else None
    for s in skills:
        if s.link_broken:
            continue
        s.origin = resolve(s, lock, reg, mag)
