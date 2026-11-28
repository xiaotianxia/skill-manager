'''落后检测：本地内容和安装时记录的 hash、上游最新 hash 比较。

- 本地内容 hash 用 git 的 tree hash 算法，离线可算，和安装器 lock 里的 skillFolderHash 同口径
  （这是我的假设，需要用真实数据核对；对不上时按「本地与安装记录不一致」处理，不乱说落后）。
- 上游 hash 要联网（GitHub trees API），默认关闭，显式开启才会发请求。

状态：current 一致 / behind 本地没改、上游有新内容 / customized 本地改过 / diverged 本地改过且上游也变了
'''
from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from typing import Any, Callable, Optional

from .models import INFO, WARN, Issue

_IGNORE = {'.git', '.DS_Store'}


def _sha1(prefix: bytes, data: bytes) -> bytes:
    return hashlib.sha1(prefix + b' %d\0' % len(data) + data).digest()


def tree_hash(path: str) -> Optional[str]:
    '''git tree hash（空目录返回 None，git 里不存在空目录）。'''
    entries = []
    try:
        names = os.listdir(path)
    except OSError:
        return None
    for name in names:
        if name in _IGNORE:
            continue
        full = os.path.join(path, name)
        try:
            if os.path.islink(full):
                mode, sha = b'120000', _sha1(b'blob', os.readlink(full).encode())
            elif os.path.isdir(full):
                sub = tree_hash(full)
                if sub is None:
                    continue
                mode, sha = b'40000', bytes.fromhex(sub)
            else:
                with open(full, 'rb') as f:
                    data = f.read()
                mode = b'100755' if os.access(full, os.X_OK) else b'100644'
                sha = _sha1(b'blob', data)
        except OSError:
            continue
        entries.append((name.encode() + (b'/' if mode == b'40000' else b''), mode, name.encode(), sha))
    if not entries:
        return None
    entries.sort(key=lambda e: e[0])
    body = b''.join(mode + b' ' + name + b'\0' + sha for _k, mode, name, sha in entries)
    return _sha1(b'tree', body).hex()


def fetch_tree_shas(source: str, timeout: float = 10.0) -> dict[str, str]:
    '''owner/repo -> {目录路径: tree sha}。失败返回空 dict（离线、限流都当作「不知道」）。'''
    url = 'https://api.github.com/repos/%s/git/trees/HEAD?recursive=1' % source
    req = urllib.request.Request(url, headers={'User-Agent': 'skill-manager', 'Accept': 'application/vnd.github+json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except Exception:
        return {}
    return {e['path']: e['sha'] for e in data.get('tree', []) if e.get('type') == 'tree'}


def classify(local: Optional[str], base: Optional[str], upstream: Optional[str]) -> str:
    modified = bool(local and base and local != base)
    behind = bool(upstream and base and upstream != base)
    if modified and behind:
        return 'diverged'
    if modified:
        return 'customized'
    if behind:
        return 'behind'
    return 'current'


def check_outdated(skills: list, network: bool = False,
                   fetch: Callable[[str], dict[str, str]] = fetch_tree_shas) -> list[Issue]:
    '''给有 lock 记录的 skill 算状态写进 origin['state']；network=True 时才会返回 outdated 问题。'''
    issues: list[Issue] = []
    trees: dict[str, dict[str, str]] = {}
    for s in skills:
        o = s.origin
        if not o or o.get('kind') != 'lock' or not o.get('hash') or s.link_broken:
            continue
        o['local_hash'] = tree_hash(s.real_path or s.path)
        upstream = None
        if network and o.get('source_type') == 'github' and o.get('source') and o.get('skill_path'):
            repo = o['source']
            if repo not in trees:
                trees[repo] = fetch(repo)
            upstream = trees[repo].get(os.path.dirname(o['skill_path']))
        o['upstream_hash'] = upstream
        state = classify(o['local_hash'], o['hash'], upstream)
        o['state'] = state
        if state in ('behind', 'diverged') and o.get('pinned_upstream') != upstream:
            fork = state == 'diverged'
            issues.append(Issue(
                rule='outdated',
                severity=WARN if not fork else INFO,
                message='上游有新内容，本地已被改过（需要合并）' if fork else '上游有新内容，本地没有改动',
                skills=[s.name],
                skill_ids=[s.id],
                suggestion='本地改过的不能直接覆盖，先对比再合并。' if fork else '本地没改，可以直接升级；本工具暂不执行升级，只能固定当前版本。',
                data={'state': state, 'base': o['hash'], 'upstream': upstream, 'local': o['local_hash']},
            ))
    return issues
