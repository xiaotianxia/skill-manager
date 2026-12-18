'''备份包：一次「应用」生成一个 zip，包既是备份，也是隔离区。

包内容：
- manifest.json：每项的动作、skill id、原路径、类型（file/dir/symlink）、权限位、改动前 sha256；软链只记指向字符串
- payload/<序号>/...：被改文件或被移走目录的原始内容

约定：
- 先写临时文件，校验 zip 完整性和每个文件的哈希，再原子改名；校验不过不留半成品，调用方不得继续改动原文件
- 改动完成后调用 seal() 记录「改动后」状态，恢复时据此判断备份之后是否又被人改过（冲突）
- 恢复前先把当前状态也打成 pre-restore 包，恢复本身也能撤销
- 只写回 manifest 里记录的路径，且必须在允许的根目录内；bundled / .app 内一律拒绝
- 不自动删除任何包：list_backups 只给出「建议清理」，删除要调用方显式确认
'''
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Optional

from . import config

FORMAT = 1
MANIFEST = 'manifest.json'
KEEP_DAYS = 30
KEEP_RECENT = 10
RESTORED_KEEP_DAYS = 7
SIZE_WARN_BYTES = 500 * 1024 * 1024
_DAY = 86400


class BackupError(Exception):
    '''备份包相关的可预期错误（损坏、非法路径、冲突等）。'''


# ---------- 基础：哈希与快照 ----------

def _clean(text: str) -> str:
    return ''.join(c if c.isalnum() or c in '._-' else '_' for c in str(text))[:40] or 'op'


def _sha_file(path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _digest(files: dict, links: dict, dirs: list) -> str:
    blob = json.dumps({'f': files, 'l': links, 'd': sorted(dirs)}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()


def _safe_rel(rel: str) -> str:
    parts = rel.replace(os.sep, '/').split('/')
    if not rel or rel.startswith('/') or any(p in ('', '..') for p in parts):
        raise BackupError(f'非法的相对路径：{rel}')
    return rel


def _walk_error(error: OSError) -> None:
    raise error


def snapshot(path: str) -> dict[str, Any]:
    '''当前状态快照：kind 为 file / dir / symlink / missing。目录内的软链只记指向，不跟随。'''
    p = str(path)
    if os.path.islink(p):
        target = os.readlink(p)
        return {'kind': 'symlink', 'link_target': target, 'mode': None,
                'sha256': hashlib.sha256(target.encode('utf-8')).hexdigest()}
    if os.path.isfile(p):
        return {'kind': 'file', 'mode': os.stat(p).st_mode & 0o7777, 'sha256': _sha_file(p)}
    if os.path.isdir(p):
        files: dict[str, str] = {}
        modes: dict[str, int] = {}
        links: dict[str, str] = {}
        dirs: list[str] = []
        for cur, dnames, fnames in os.walk(p, followlinks=False, onerror=_walk_error):
            for d in list(dnames):
                full = os.path.join(cur, d)
                rel = os.path.relpath(full, p).replace(os.sep, '/')
                if os.path.islink(full):
                    links[rel] = os.readlink(full)
                    dnames.remove(d)
                else:
                    dirs.append(rel)
            for fn in fnames:
                full = os.path.join(cur, fn)
                rel = os.path.relpath(full, p).replace(os.sep, '/')
                if os.path.islink(full):
                    links[rel] = os.readlink(full)
                elif os.path.isfile(full):
                    files[rel] = _sha_file(full)
                    modes[rel] = os.stat(full).st_mode & 0o7777
                else:
                    raise BackupError(f'无法备份特殊文件：{full}')
        return {'kind': 'dir', 'mode': os.stat(p).st_mode & 0o7777, 'files': files, 'modes': modes,
                'links': links, 'dirs': sorted(dirs), 'sha256': _digest(files, links, dirs)}
    return {'kind': 'missing', 'mode': None, 'sha256': None}


# ---------- 路径与元数据 ----------

def _root(root=None) -> Path:
    return Path(root) if root else config.backup_root()


def _ensure_root(root: Path) -> None:
    os.makedirs(root, mode=0o700, exist_ok=True)


def _allowed_roots() -> list[str]:
    return config.allowed_roots()


def _zip_path(bid: str, root=None) -> Path:
    if not bid or bid.startswith('.') or not all(c.isalnum() or c in '._-' for c in bid):
        raise BackupError('非法的备份包 id')
    p = _root(root) / f'{bid}.zip'
    if not p.is_file():
        raise BackupError('找不到这个备份包')
    return p


def _meta_path(zip_path: Path) -> Path:
    return zip_path.with_suffix('.meta.json')


def _read_meta(zip_path: Path) -> dict[str, Any]:
    try:
        return json.loads(_meta_path(zip_path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _write_meta(zip_path: Path, meta: dict[str, Any]) -> None:
    mp = _meta_path(zip_path)
    tmp = mp.with_name('.' + mp.name + '.tmp')
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(tmp, 0o600)
    os.replace(tmp, mp)


# ---------- 校验 ----------

def _check_member(zf: zipfile.ZipFile, names: set, name: str, sha: str) -> None:
    if name not in names:
        raise BackupError(f'备份包缺少内容：{name}')
    h = hashlib.sha256()
    with zf.open(name) as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    if h.hexdigest() != sha:
        raise BackupError(f'哈希不一致：{name}')


def verify_backup(zip_path) -> dict[str, Any]:
    '''校验 zip 完整性和每个文件的哈希，通过则返回 manifest，否则抛 BackupError。'''
    try:
        with zipfile.ZipFile(zip_path) as zf:
            bad = zf.testzip()
            if bad:
                raise BackupError(f'压缩包损坏：{bad}')
            manifest = json.loads(zf.read(MANIFEST).decode('utf-8'))
            names = set(zf.namelist())
            for it in manifest['entries']:
                i = it['index']
                if it['kind'] == 'file':
                    _check_member(zf, names, f'payload/{i}/data', it['sha256'])
                elif it['kind'] == 'dir':
                    for rel, sha in it['files'].items():
                        _safe_rel(rel)
                        _check_member(zf, names, f'payload/{i}/{rel}', sha)
                    if _digest(it['files'], it['links'], it['dirs']) != it['sha256']:
                        raise BackupError(f'目录清单与摘要不符：{it["path"]}')
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as e:
        raise BackupError(f'备份包损坏：{e}')
    return manifest


# ---------- 创建 ----------

def create_backup(op: str, entries: list[dict[str, Any]], root=None, security: bool = False) -> Path:
    '''把 entries 里每个路径的当前内容打成一个包。

    entries: [{path, action?, skill_id?}]。包写完并校验通过后才返回；任何一步失败都抛 BackupError，
    调用方此时还没动原文件，必须中止。security=True 标记包里可能有可疑内容。
    '''
    if not entries:
        raise BackupError('没有要备份的内容')
    op = _clean(op)
    base = _root(root)
    _ensure_root(base)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    name = f'{stamp}-{op}'
    n = 1
    while (base / f'{name}.zip').exists():
        n += 1
        name = f'{stamp}-{op}-{n}'
    final = base / f'{name}.zip'
    # 临时文件用随机名：同一秒内两次同类操作不会写进同一个临时文件
    fd, tmp_s = tempfile.mkstemp(dir=str(base), prefix=f'.{name}.', suffix='.zip.tmp')
    os.close(fd)
    tmp = Path(tmp_s)

    items = []
    try:
        for i, e in enumerate(entries):
            path = str(e['path'])
            snap = snapshot(path)
            if snap['kind'] == 'missing':
                raise BackupError(f'要备份的路径不存在：{path}')
            item = {'index': i, 'action': e.get('action', op), 'skill_id': e.get('skill_id'), 'path': path}
            item.update(snap)
            items.append(item)
        manifest = {'format': FORMAT, 'op': op, 'created': time.time(), 'security': bool(security), 'entries': items}
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
            for it in items:
                i = it['index']
                if it['kind'] == 'file':
                    zf.write(it['path'], f'payload/{i}/data')
                elif it['kind'] == 'dir':
                    for rel in it['files']:
                        zf.write(os.path.join(it['path'], rel), f'payload/{i}/{rel}')
        verify_backup(tmp)
        os.chmod(tmp, 0o600)
        os.replace(tmp, final)
    except BackupError:
        _unlink_quiet(tmp)
        raise
    except OSError as e:
        _unlink_quiet(tmp)
        raise BackupError(f'写备份包失败：{e}')
    _write_meta(final, {'pinned': False, 'restored_at': None, 'after': {}})
    return final


def _unlink_quiet(p) -> None:
    try:
        os.unlink(p)
    except OSError:
        pass


def seal(zip_path) -> None:
    '''改动完成后调用：记录每项的「改动后」状态（被移走则为 missing），供恢复时判断冲突。'''
    zp = Path(zip_path)
    manifest = verify_backup(zp)
    after = {}
    for it in manifest['entries']:
        cur = snapshot(it['path'])
        after[str(it['index'])] = {'kind': cur['kind'], 'sha256': cur['sha256'], 'revision': _revision(cur)}
    meta = _read_meta(zp)
    meta['after'] = after
    meta['sealed_at'] = time.time()
    _write_meta(zp, meta)


# ---------- 恢复 ----------

def _revision(state: dict) -> str:
    data = json.dumps([state['kind'], state['sha256'], state.get('mode'), state.get('modes')], sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def plan_restore(bid: str, indexes: Optional[list[int]] = None, root=None, roots: Optional[list[str]] = None) -> list[dict[str, Any]]:
    '''逐项预览恢复：ready / unchanged / conflict / refused。不写盘。'''
    zp = _zip_path(bid, root)
    manifest = verify_backup(zp)
    meta = _read_meta(zp)
    after = meta.get('after', {})
    allowed = roots if roots is not None else _allowed_roots()
    plan = []
    for it in manifest['entries']:
        i = it['index']
        if indexes is not None and i not in indexes:
            continue
        path = it['path']
        row = {'index': i, 'skill_id': it.get('skill_id'), 'action': it.get('action'), 'path': path, 'kind': it['kind']}
        reason = config.protect_reason_for_path(path)
        if not any(config.is_under(path, r) for r in allowed):
            row.update(status='refused', detail='目标不在允许的根目录内')
        elif reason:
            row.update(status='refused', detail=reason)
        else:
            cur = snapshot(path)
            row['revision'] = _revision(cur)
            a = after.get(str(i))
            if row['revision'] == _revision(it):
                row.update(status='unchanged', detail='当前内容与备份一致，无需恢复')
            elif cur['kind'] == 'missing':
                row.update(status='ready', code='target-missing', detail='原位置已不存在，将写回')  # code 给界面判断用，不依赖文案
            elif (a and a.get('kind') == cur['kind'] and a.get('sha256') == cur['sha256']
                  and a.get('revision', row['revision']) == row['revision']):
                row.update(status='ready', detail='当前仍是改动后的状态，将还原')
            else:
                row.update(status='conflict', detail='备份之后这里又被改过（或备份未封存），需选择跳过或覆盖')
        plan.append(row)
    return plan


def _extract(zf: zipfile.ZipFile, member: str, dest: str, mode: Optional[int]) -> None:
    os.makedirs(os.path.dirname(dest) or '.', exist_ok=True)
    with zf.open(member) as src, open(dest, 'xb') as out:
        shutil.copyfileobj(src, out)
    if mode is not None:
        os.chmod(dest, mode)


def _unpack_entry(zf: zipfile.ZipFile, it: dict[str, Any], path: str) -> None:
    i = it['index']
    if it['kind'] == 'symlink':
        os.symlink(it['link_target'], path)
    elif it['kind'] == 'file':
        _extract(zf, f'payload/{i}/data', path, it.get('mode'))
    elif it['kind'] == 'dir':
        os.makedirs(path, exist_ok=True)
        for d in it['dirs']:
            os.makedirs(os.path.join(path, _safe_rel(d)), exist_ok=True)
        for rel in it['files']:
            dest = os.path.join(path, _safe_rel(rel))
            if not config.is_under(dest, path):
                raise BackupError(f'路径越界：{rel}')
            _extract(zf, f'payload/{i}/{rel}', dest, it.get('modes', {}).get(rel))
        for rel, target in it['links'].items():
            dest = os.path.join(path, _safe_rel(rel))
            if not config.is_under(dest, path):
                raise BackupError(f'路径越界：{rel}')
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            os.symlink(target, dest)
        if it.get('mode') is not None:
            os.chmod(path, it['mode'])
    got = snapshot(path)
    if _revision(got) != _revision(it):
        raise BackupError(f'恢复后校验不一致：{path}')


def _restore_entry(zf: zipfile.ZipFile, it: dict[str, Any], revision: str) -> None:
    path = it['path']
    parent = os.path.dirname(path) or '.'
    os.makedirs(parent, exist_ok=True)
    stage = tempfile.mkdtemp(prefix='.lynx-restore-', dir=parent)
    new = os.path.join(stage, 'new')
    old = os.path.join(stage, 'old')
    preserve = False
    try:
        _unpack_entry(zf, it, new)
        if _revision(snapshot(path)) != revision:
            raise BackupError('恢复过程中目标发生变化，请重新预览')
        if os.path.lexists(path):
            os.replace(path, old)
        try:
            os.replace(new, path)
        except BaseException:
            if os.path.lexists(old):
                preserve = True
                try:
                    os.replace(old, path)
                except OSError as error:
                    raise BackupError(f'无法撤回，原内容保留在 {old}') from error
                preserve = False
            raise
    finally:
        if not preserve:
            shutil.rmtree(stage, ignore_errors=True)


def restore(bid: str, indexes: Optional[list[int]] = None, dry_run: bool = True, on_conflict: str = 'skip',
            root=None, roots: Optional[list[str]] = None, approvals: Optional[dict[str, str]] = None) -> dict[str, Any]:
    '''恢复备份包。dry_run 默认 True；真正恢复前先把当前状态打成 pre-restore 包。'''
    if on_conflict not in ('skip', 'overwrite'):
        raise BackupError('on_conflict 只能是 skip 或 overwrite')
    plan = plan_restore(bid, indexes, root, roots)
    if dry_run:
        return {'dry_run': True, 'pre_restore_backup': None, 'results': plan}

    zp = _zip_path(bid, root)
    manifest = verify_backup(zp)
    by_index = {it['index']: it for it in manifest['entries']}
    todo = []
    for row in plan:
        if row['status'] not in ('ready', 'conflict'):
            continue
        if approvals is not None:
            approved = approvals.get(str(row['index']))
            if approved != row['revision']:
                if approved:
                    row.update(status='conflict', detail='预览后目标已变化，请重新确认')
                continue
        elif row['status'] == 'conflict' and on_conflict != 'overwrite':
            continue
        todo.append(row)
    existing = [{'path': p['path'], 'action': 'restore', 'skill_id': p['skill_id']}
                for p in todo if snapshot(p['path'])['kind'] != 'missing']
    pre = create_backup('pre-restore', existing, root) if existing else None

    with zipfile.ZipFile(zp) as zf:
        for p in plan:
            if p not in todo:
                p['applied'] = False
                continue
            try:
                _restore_entry(zf, by_index[p['index']], p['revision'])
                p['applied'] = True
                p['status'] = 'restored'
                p['detail'] = '已恢复'
            except (BackupError, OSError, zipfile.BadZipFile) as e:
                p['applied'] = False
                p['status'] = 'failed'
                p['detail'] = f'恢复失败：{e}'
    if pre is not None:
        seal(pre)
    meta = _read_meta(zp)
    if len(plan) == len(by_index) and all(p['status'] in ('restored', 'unchanged') for p in plan):
        meta['restored_at'] = time.time()
        _write_meta(zp, meta)
    elif meta.get('restored_at') and todo:
        meta['restored_at'] = None
        _write_meta(zp, meta)
    return {'dry_run': False, 'pre_restore_backup': pre.stem if pre else None, 'results': plan}


# ---------- 列表与保留策略 ----------

def list_backups(root=None, now: Optional[float] = None, verify: bool = True) -> dict[str, Any]:
    '''列出所有包。verify=False 只读清单，标记 pending，完整校验后再给出清理建议。'''
    base = _root(root)
    now = time.time() if now is None else now
    rows = []
    if base.is_dir():
        for zp in base.glob('*.zip'):
            meta = _read_meta(zp)
            try:
                stat = zp.stat()
            except FileNotFoundError:
                continue
            row = {'id': zp.stem, 'size': stat.st_size, 'pinned': bool(meta.get('pinned')), 'created': stat.st_mtime,
                   'op': None, 'entries': 0, 'skills': 0, 'security': False, 'error': None}
            try:
                if verify:
                    m = verify_backup(zp)
                else:
                    with zipfile.ZipFile(zp) as archive:
                        m = json.loads(archive.read(MANIFEST))
                row.update(op=m.get('op'), created=m.get('created', row['created']), entries=len(m['entries']),
                           skills=len({e.get('skill_id') for e in m['entries'] if e.get('skill_id')}),
                           security=bool(m.get('security')))
                row['status'] = 'restored' if meta.get('restored_at') else 'ok'
                if not verify:
                    row['status'] = 'pending'
            except (BackupError, zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError, OSError) as e:
                row.update(status='corrupt', error=str(e))
            row['restored_at'] = meta.get('restored_at')
            rows.append(row)
    rows.sort(key=lambda r: r['created'], reverse=True)
    for rank, r in enumerate(rows):
        r['suggest_cleanup'] = None
        if r['pinned'] or r['status'] == 'pending':
            continue
        if r['status'] == 'restored' and r['restored_at'] and now - r['restored_at'] > RESTORED_KEEP_DAYS * _DAY:
            r['suggest_cleanup'] = 'restored'
        elif now - r['created'] > KEEP_DAYS * _DAY and rank >= KEEP_RECENT:
            r['suggest_cleanup'] = 'expired'
    total = sum(r['size'] for r in rows)
    return {'backups': rows, 'total_bytes': total, 'size_warning': total > SIZE_WARN_BYTES}


# ---------- 管理 ----------

def pin_backup(bid: str, pinned: bool = True, root=None) -> None:
    zp = _zip_path(bid, root)
    meta = _read_meta(zp)
    meta['pinned'] = bool(pinned)
    _write_meta(zp, meta)


def delete_backup(bid: str, root=None) -> None:
    '''删除一个包。置顶的包拒绝删除；调用方必须是用户显式确认后才调用。'''
    zp = _zip_path(bid, root)
    if _read_meta(zp).get('pinned'):
        raise BackupError('这个包已置顶，先取消置顶再删除')
    _unlink_quiet(zp)
    _unlink_quiet(_meta_path(zp))


def export_backup(bid: str, dest_dir: str, root=None) -> str:
    '''把包复制到用户指定的已存在目录；不覆盖同名文件，本工具不管理外部副本。'''
    zp = _zip_path(bid, root)
    if not os.path.isdir(dest_dir):
        raise BackupError('导出目录不存在')
    dest = os.path.join(dest_dir, zp.name)
    if os.path.exists(dest):
        raise BackupError('目标目录已有同名文件')
    shutil.copy2(zp, dest)
    return dest


def clear_backups(root=None) -> dict[str, Any]:
    '''清空历史数据：删除全部备份包（含置顶的）和残留 meta。只在用户显式确认（点两次）后调用。'''
    r = _root(root)
    if not r.is_dir():
        return {'deleted': 0}
    deleted = 0
    for zp in sorted(r.glob('*.zip')):
        _unlink_quiet(zp)
        _unlink_quiet(_meta_path(zp))
        deleted += 1
    for mp in list(r.glob('*.meta.json')):
        _unlink_quiet(mp)
    return {'deleted': deleted}
