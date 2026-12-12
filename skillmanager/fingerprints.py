'''内容指纹：由 Lynx 自己给每个 skill 记「版本」，不往用户文件里写 version。

frontmatter 里的 version 多半是占位符（1.0.0），不能用来判断变没变；真正可靠的是内容本身。
记在 ~/.skill-manager/fingerprints.json：{真实路径: {hash, sig, first_seen, changed_at}}。
- hash：目录里文件的相对路径 + 内容的 sha1（跳过 .git / node_modules 等）
- sig：文件的 (相对路径, 大小, mtime) 摘要。sig 没变就沿用上次的 hash，不重新读文件，扫描几乎不多花时间
- first_seen：第一次扫到它的时间；changed_at：内容最近一次变化被发现的时间
'''
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from . import config

FILENAME = 'fingerprints.json'
SKIP_DIRS = frozenset({'.git', 'node_modules', '__pycache__', '.venv', 'venv'})
_lock = threading.Lock()


def path() -> Path:
    return config.data_dir() / FILENAME


def _files(root: str):
    if os.path.isfile(root):
        yield os.path.basename(root), root
        return
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(files):
            full = os.path.join(dirpath, fn)
            yield os.path.relpath(full, root), full


def stat_sig(root: str) -> str:
    h = hashlib.sha1()
    for rel, full in _files(root):
        try:
            st = os.lstat(full)
        except OSError:
            continue
        h.update(('%s|%d|%d\n' % (rel, st.st_size, st.st_mtime_ns)).encode('utf-8', 'ignore'))
    return h.hexdigest()


def content_hash(root: str) -> str:
    h = hashlib.sha1()
    for rel, full in _files(root):
        if os.path.islink(full):
            data = os.readlink(full).encode('utf-8', 'ignore')
        else:
            try:
                with open(full, 'rb') as f:
                    data = f.read()
            except OSError:
                continue
        h.update(rel.encode('utf-8', 'ignore') + b'\0' + data + b'\0')
    return h.hexdigest()


def _load() -> dict[str, Any]:
    try:
        data = json.loads(path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data: dict[str, Any]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix='.fingerprints.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def annotate(skills: list, now: Optional[datetime] = None) -> None:
    '''给每个 skill 挂上 fingerprint = {hash(前 12 位), first_seen, changed_at}，并更新记录文件。读写失败不影响扫描。'''
    stamp = (now or datetime.now().astimezone()).isoformat(timespec='seconds')
    with _lock:
        data = _load()
        dirty = False
        for s in skills:
            if getattr(s, 'link_broken', False):
                continue
            root = os.path.realpath(s.real_path or s.path)
            if not os.path.exists(root):
                continue
            sig = stat_sig(root)
            e = data.get(root)
            if not (isinstance(e, dict) and e.get('sig') == sig and e.get('hash')):
                h = content_hash(root)
                if not isinstance(e, dict) or not e.get('hash'):
                    e = {'hash': h, 'sig': sig, 'first_seen': stamp, 'changed_at': stamp}
                elif e['hash'] != h:
                    e = {**e, 'hash': h, 'sig': sig, 'changed_at': stamp}
                else:
                    e = {**e, 'sig': sig}  # 只是 mtime 变了，内容没变
                data[root] = e
                dirty = True
            s.fingerprint = {'hash': e['hash'][:12], 'first_seen': e.get('first_seen'), 'changed_at': e.get('changed_at')}
        if dirty:
            try:
                _save(data)
            except OSError:
                pass
