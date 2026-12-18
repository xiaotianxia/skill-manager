'''重复安装收拢（hub merge）：把同一 skill 的多份可写副本集中到统一目录，其余位置改成指向它的软链。

安全模型沿用 fixer / backup 的约定：
- plan_merge 只读，返回候选组；只扫 user/project 两层，plugin/builtin/runtime 不在扫描范围内
- apply_merge 先 create_backup 打包所有可写副本，校验通过才动手；每个副本改名 .lynx-bak → 建软链 → 复验；任何一步失败，整组已经改掉的副本按逆序撤回
- 目标 hub 必须是中立目录：拒绝 .app 内路径与引擎数据目录（~/.skill-manager）
- 只动 user / project 层；候选按完整目录分组，存在差异时由用户选择保留版本

性能说明：候选发现只扫 WRITABLE_SCOPES（不扫只读来源；之前的全量扫描在几千个
skill 的机器上单次扫描要 10+ 秒——绝大部分耗时在 scan_sources() 逐个解析 SKILL.md，真正算
候选组（_groups）本身只要几十毫秒。短 TTL 缓存：同一引擎进程内，_DERIVE_TTL 秒内重复调用
plan_merge 不重新扫描，直接复用上次结果——打开向导/切换候选/再打开一次都不用再等一轮扫描。
执行收拢（apply_merge 成功写盘）之后立即失效缓存，保证下次拿到的是写盘后的最新状态。
'''
from __future__ import annotations

import os
import re
import shutil
import time
from typing import Any, Optional

from . import backup as bk, config
from .engine import build_sources_from_discovery
from .installs import conflicting_variants, digest as _digest, directory_tree as _tree, locations
from .scanner import scan_sources

# 只扫 user/project 两层：其余（plugin/builtin/runtime）是只读的，不进收拢范围。
WRITABLE_SCOPES = ('user', 'project')
DEFAULT_HUB = os.path.join(config.home(), '.agents', 'skills')
OP = 'merge-hub'

# 短 TTL 缓存：避免每次打开向导都重新做一次全量扫描（实测单次 10+ 秒）。
_DERIVE_TTL = 30.0
_derive_cache: dict[str, Any] = {'at': 0.0, 'skills': None}


class HubError(Exception):
    '''收拢相关的可预期错误（非法目标、找不到组、校验不一致等）。'''


# ---------- 候选发现 ----------

def _version(path: str) -> str:
    '''SKILL.md frontmatter 里声明的 version（原样字符串）；没写或读不到就是空串。'''
    try:
        with open(os.path.join(path, 'SKILL.md'), encoding='utf-8', errors='ignore') as f:
            head = f.read(4000)
    except OSError:
        return ''
    m = re.match(r'---\s*\n(.*?)\n---', head, re.S)
    if not m:
        return ''
    v = re.search(r'^version\s*:\s*(.+?)\s*$', m.group(1), re.M | re.I)
    return v.group(1).strip('"\' ') if v else ''


def _vkey(v: str) -> Optional[tuple]:
    '''版本号 → 可比较的数字元组（1.4.0 > 1.0.5，1.0 == 1.0.0）；没有数字就是 None。预发布 / 构建后缀忽略。'''
    nums = [int(n) for n in re.findall(r'\d+', re.split(r'[-+]', v, maxsplit=1)[0])] if v else []
    while nums and nums[-1] == 0:
        nums.pop()
    return tuple(nums) if v and re.search(r'\d', v) else None


def _mark_recommended(groups: list[dict[str, Any]]) -> None:
    '''同名冲突的几个版本里给出「建议保留」：先比版本号（所有版本都写了版本号、且最高的唯一），
    不满足就退回到 SKILL.md 修改时间（最新的唯一）；都分不出来就不建议。只是提示，不会自动选中。'''
    by: dict[str, list[dict[str, Any]]] = {}
    for g in groups:
        g['recommended'] = False
        g['reason'] = ''
        if g['conflict'] and 'SKILL.md' in g['differences']:
            by.setdefault(g['name'], []).append(g)
    for vs in by.values():
        keys = [_vkey(g['version']) for g in vs]
        if all(k is not None for k in keys) and keys.count(max(keys)) == 1:
            vs[keys.index(max(keys))].update(recommended=True, reason='version')
            continue
        ts = [g['mtime'] for g in vs]
        if max(ts) > 0 and ts.count(max(ts)) == 1:
            vs[ts.index(max(ts))].update(recommended=True, reason='mtime')


def _mtime(path: str) -> int:
    '''SKILL.md 的最后修改时间（秒），给向导提示「哪个版本更新」；读不到就是 0。'''
    try:
        return int(os.path.getmtime(os.path.join(path, 'SKILL.md')))
    except OSError:
        return 0


def _writable(inst: dict[str, Any]) -> bool:
    return inst.get('scope') in WRITABLE_SCOPES and config.protect_reason_for_path(inst['path']) is None


def invalidate_derive_cache() -> None:
    '''收拢写盘后、或任何需要强制重新扫描时调用，让下次 plan_merge 拿到最新磁盘状态。'''
    _derive_cache['skills'] = None
    _derive_cache['at'] = 0.0


def _derive(force: bool = False) -> list:
    '''保留原始安装位置，按名称分组后再比较目录。'''
    now = time.time()
    if not force and _derive_cache['skills'] is not None and now - _derive_cache['at'] < _DERIVE_TTL:
        return _derive_cache['skills']
    sources, meta = build_sources_from_discovery(WRITABLE_SCOPES)
    skills = scan_sources(sources, meta)
    _derive_cache['skills'] = skills
    _derive_cache['at'] = now
    return skills


def install_paths() -> set[str]:
    '''候选发现看到过的所有安装位置，给「打开安装位置」当白名单。
    有缓存就直接用，过期了也用：用户点的是界面上已经列出来的位置，不值得为此再全量扫一遍（10+ 秒）。'''
    skills = _derive_cache['skills'] if _derive_cache['skills'] is not None else _derive()
    return {entry['path'] for entries in _by_name(skills).values() for entry in entries}


def _safe_name(name: Any) -> bool:
    '''收拢目标 = hub/name，name 来自 frontmatter：只接受单段目录名，`../x`、绝对路径、带分隔符的一律不收拢。'''
    if not isinstance(name, str) or name.strip() in ('', '.', '..') or '\x00' in name:
        return False
    if os.sep in name or (os.altsep and os.altsep in name):
        return False
    return os.path.basename(name) == name


def _by_name(skills) -> dict[str, list]:
    by_name: dict[str, dict] = {}
    for skill in skills:
        if skill.link_broken or not _safe_name(skill.name):
            continue
        for entry in locations(skill):
            if _writable(entry):
                by_name.setdefault(skill.name, {})[entry['path']] = entry
    return {name: list(entries.values()) for name, entries in by_name.items() if len(entries) > 1}


def _groups(skills, hub: str) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for name, entries in _by_name(skills).items():
        versions: dict[str, list] = {}
        trees: dict[str, dict] = {}
        hashes: dict[str, str] = {}
        try:
            for entry in entries:
                real = os.path.realpath(entry['path'])
                if real not in hashes:
                    tree = _tree(real)
                    hashes[real] = _digest(tree)
                    trees[hashes[real]] = tree
                digest = hashes[real]
                versions.setdefault(digest, []).append({**entry, 'real': real, 'digest': digest})
        except (bk.BackupError, OSError):
            continue
        conflicts = conflicting_variants(versions)
        paths = {path for digest in versions for path in trees[digest]}
        differences = sorted(path for path in paths if len({trees[key].get(path) for key in versions}) > 1)
        target = os.path.join(hub, name)
        for digest, members in versions.items():
            canonical = next((entry['path'] for entry in members if entry['path'] == target), members[0]['path'])
            groups.append({
                'name': name, 'content_hash': digest, 'differences': differences,
                'files': {path: trees[digest].get(path) for path in differences},
                'shared': len(hashes) == 1, 'call_conflict': digest in conflicts,
                'conflict': len(versions) > 1,
                'id': name + '@' + digest[:8] if len(versions) > 1 else name,
                'mtime': _mtime(canonical), 'version': _version(canonical),
                'writable': members, 'canonical': canonical, 'target': target,
            })
    _mark_recommended(groups)
    groups.sort(key=lambda g: (-len(g['writable']), g['name'], g['content_hash']))
    return groups


def plan_merge(hub: Optional[str] = None) -> dict[str, Any]:
    '''只读：列出可收拢的候选组。每组只含可写副本（user/project）。'''
    hub = hub or DEFAULT_HUB
    groups = _groups(_derive(), hub)
    return {'hub_default': DEFAULT_HUB, 'hub': hub, 'groups': groups}


def _validate_hub(hub: str) -> str:
    hub = os.path.abspath(os.path.expanduser(hub or DEFAULT_HUB))
    if config.protect_reason_for_path(hub):
        raise HubError('目标目录不能在 .app 应用包内（改动会破坏签名，升级时会被覆盖）')
    if config.is_under(hub, str(config.data_dir())) or config.is_under(str(config.data_dir()), hub):
        raise HubError('目标目录不能是引擎自己的数据目录（清缓存/卸载会连带删除）')
    if not config.is_under(hub, config.home()) or not config.is_under(os.path.realpath(hub), os.path.realpath(config.home())):
        raise HubError('目标目录必须在主目录下')   # 第二个判断防中间软链指到主目录外
    return hub


# ---------- 执行 ----------

def _copy_verify(src: str, dst: str, expected_sha: str) -> None:
    '''把 src 复制到 dst。先复制到同目录下的 .lynx-copy-* 临时目录，校验通过再改名到位：复制到一半出错或进程被杀，
    dst 不会留下半截目录（半截目录会让这一组以后一直被判成「目标位置已有内容」）。'''
    if os.path.lexists(dst):
        raise HubError(f'目标位置已有内容：{dst}')
    tmp = config.lynx_temp_path(dst, 'copy')
    try:
        shutil.copytree(src, tmp, symlinks=True)
        if _digest(_tree(tmp)) != expected_sha:
            raise HubError(f'复制后内容校验不一致：{dst}')
        os.rename(tmp, dst)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _replace_with_symlink(path: str, target_real: str) -> tuple[str, str]:
    '''把一个副本替换成指向 target_real 的软链，这一步失败时这一份原样恢复。返回撤回时要用的信息：
    ('link', 原来的软链目标) 或 ('dir', 改名后的 .lynx-bak 目录)。.bak 由调用方在整组成功后再删，
    这样后面某一份失败时，前面已经换掉的也能改回去。'''
    if os.path.islink(path):
        old = os.readlink(path)
        os.unlink(path)
        try:
            os.symlink(target_real, path)
            if os.path.realpath(path) != target_real:
                raise HubError(f'软链校验未通过：{path}')
        except BaseException:
            if os.path.lexists(path):
                os.unlink(path)
            os.symlink(old, path)
            raise
        return 'link', old
    bak = config.lynx_temp_path(path, 'bak')
    os.replace(path, bak)                          # 原子改名：目录瞬间消失，不留在半截状态
    try:
        os.symlink(target_real, path)
        if os.path.realpath(path) != target_real:
            raise HubError(f'软链校验未通过：{path}')
    except BaseException:
        if os.path.lexists(path):
            os.unlink(path)
        os.replace(bak, path)                      # 回退：把 .bak 改回原位置
        raise
    return 'dir', bak


def _undo(swapped: list[tuple[str, str, str]], made_target: Optional[str]) -> list[str]:
    '''按逆序把已经换成软链的副本恢复原样，返回没能恢复的路径。全部恢复了才删掉这次复制出来的目标目录。'''
    left: list[str] = []
    for path, kind, saved in reversed(swapped):
        try:
            if os.path.islink(path):
                os.unlink(path)
            if kind in ('dir', 'moved'):
                os.replace(saved, path)
            else:
                os.symlink(saved, path)
        except OSError:
            left.append(path)
    if made_target and not left:
        shutil.rmtree(made_target, ignore_errors=True)
    return left


def _resolve_conflict(g: dict[str, Any], groups: list[dict[str, Any]]) -> dict[str, Any]:
    '''用户选定 g 这个版本保留：同名其他版本的可写副本并入这一组，收拢时和其余副本一样被换成指向保留副本的软链
    （原内容先进备份包）。选定版本的副本排在最前，保留的那份从它们里取。overwrite 记下被覆盖的路径。'''
    others = [x for x in groups if x['name'] == g['name'] and x['id'] != g['id']]
    merged = dict(g)
    merged['conflict'] = False
    merged['writable'] = g['writable'] + [w for x in others for w in x['writable']]
    merged['overwrite'] = [w['path'] for x in others for w in x['writable']]
    return merged


def apply_merge(names: list[str], hub: Optional[str] = None, dry_run: bool = True,
                revision: Optional[str] = None, disable_others: Optional[dict[str, str]] = None) -> dict[str, Any]:
    '''预检与执行共用同一份计划，执行时核对预检版本。'''
    if not names:
        raise HubError('没有选择要收拢的组')
    hub = _validate_hub(hub)
    if not dry_run:
        invalidate_derive_cache()
    plan = plan_merge(hub)
    keepers = disable_others or {}
    if keepers and not dry_run and not revision:
        raise HubError('停用副本需要先预检')
    if not set(keepers).issubset(names):
        raise HubError('停用范围与选中组不一致')
    if len(set(names)) != len(names):
        raise HubError('收拢组重复，请重新选择')
    by_id = {g['id']: g for g in plan['groups']}
    if len(by_id) != len(plan['groups']):
        raise HubError('安装组标识重复，请检查技能名称')
    unknown = [n for n in names if n not in by_id]
    if unknown:
        raise HubError('找不到这些组（可能已收拢或内容变了）：' + '、'.join(unknown))
    picked: set[str] = set()
    for n in names:
        if by_id[n]['shared']:
            raise HubError('这些入口已经共享同一份技能：' + by_id[n]['name'])
        if n in keepers and keepers[n] not in {item['path'] for item in by_id[n]['writable']}:
            raise HubError('请在选中的版本内指定要保留的安装位置')
        if by_id[n]['conflict']:
            if by_id[n]['name'] in picked:
                raise HubError('同名技能只能选一个版本保留：' + by_id[n]['name'])
            picked.add(by_id[n]['name'])

    chosen = [_resolve_conflict(by_id[key], plan['groups']) if by_id[key]['conflict'] else by_id[key] for key in names]
    for group in chosen:
        if group['id'] in keepers:
            group['keep_only'] = keepers[group['id']]
    preview = [_apply_group(group, hub, True) for group in chosen]
    current = _digest([os.path.realpath(hub), chosen, preview])
    if dry_run:
        return {'dry_run': True, 'hub': hub, 'results': preview, 'revision': current, 'backups': []}
    if revision is not None and revision != current:
        raise HubError('预检后安装内容或目标位置已变化，请重新预检')
    results: list[dict[str, Any]] = []
    backup_stems: list[str] = []
    for group, row in zip(chosen, preview):
        results.append(_apply_group(group, hub, False) if row['status'] == 'planned' else row)
        if results[-1].get('backup'):
            backup_stems.append(results[-1]['backup'])
    invalidate_derive_cache()
    return {'dry_run': dry_run, 'hub': hub, 'results': results, 'backups': backup_stems}


def _apply_group(g: dict[str, Any], hub: str, dry_run: bool) -> dict[str, Any]:
    name = g['name']
    if g.get('conflict'):
        return {'name': name, 'status': 'skipped', 'links': 0,
                'detail': '同名但内容不同的技能（' + g['id'] + '），收拢到同一位置会互相覆盖，已跳过'}
    target = g['target']
    target_real = os.path.realpath(target)

    # 父目录别名只动一次，末级软链则是独立入口。
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for c in g['writable']:
        r = os.path.join(os.path.realpath(os.path.dirname(c['path'])), os.path.basename(c['path']))
        if r in seen:
            continue
        seen.add(r)
        uniq.append(c)

    keeper = g.get('keep_only')
    if keeper:
        at_target = [entry for entry in uniq if entry['path'] == keeper]
    else:
        at_target = [entry for entry in uniq if entry['real'] == target_real]
    source = at_target[0]['path'] if at_target else uniq[0]['path']
    to_link = [c for c in uniq if c not in at_target]

    skip_reason = None
    # 写盘前再核对一次：目标必须正好是 hub 下的一层目录，不能借 name 或软链跳到别处
    if keeper:
        if not at_target or not to_link or any(config.is_under(os.path.realpath(keeper), entry['path']) for entry in to_link):
            skip_reason = '所选位置依赖将停用的副本，请保留真实目录'
    elif not _safe_name(name) or os.path.realpath(os.path.dirname(target)) != os.path.realpath(hub):
        skip_reason = f'目标位置不在收拢目录里，已拒绝：{target}'
    elif target_real in {os.path.realpath(p) for p in g.get('overwrite', [])}:
        skip_reason = f'目标位置现在放的是要被覆盖的另一个版本：{target}。请改选该版本保留，或换一个收拢目录'
    elif not at_target and os.path.lexists(target):
        skip_reason = f'目标位置已有内容（不是本组副本）：{target}'
    elif any(config.is_under(target_real, os.path.realpath(entry['path'])) for entry in to_link):
        skip_reason = '目标目录不能位于即将被替换的副本内'
    if any(config.allowed_reason(os.path.dirname(entry['path'])) or
           config.protect_reason_for_path(os.path.realpath(os.path.dirname(entry['path']))) for entry in to_link):
        skip_reason = '安装位置位于受保护范围内'
    if any(config.is_under(other['path'], entry['path']) for entry in to_link for other in uniq if other != entry):
        skip_reason = '安装位置相互嵌套，无法单独处理'

    if dry_run:
        status = 'skipped' if skip_reason else 'planned'
        if keeper:
            return {'name': name, 'status': status, 'source': keeper, 'links': 0, 'action': 'disable',
                    'disable_paths': [entry['path'] for entry in to_link], 'differences': g['differences'],
                    'detail': skip_reason or f'保留 {keeper}，备份并停用其他 {len(to_link)} 处入口'}
        ow = len(g.get('overwrite', []))
        detail = skip_reason or (f'将保留 {source} 并收拢到 {target}，其余 {len(to_link)} 处改为软链'
                                 + (f'，其中覆盖其他版本 {ow} 处' if ow else ''))
        return {'name': name, 'status': status, 'detail': detail, 'links': 0 if skip_reason else len(to_link),
                'source': source, 'target': target, 'link_paths': [entry['path'] for entry in to_link], 'action': 'share',
                'overwrite': g.get('overwrite', []), 'differences': g['differences']}

    if skip_reason:
        return {'name': name, 'status': 'skipped', 'detail': skip_reason, 'links': 0}

    # 先打包所有可写副本（目录和软链都能快照），校验通过才动手
    operation = 'disable-skill' if keeper else OP
    entries = [{'path': entry['path'], 'action': operation, 'skill_id': entry['id']} for entry in to_link]
    try:
        backup = bk.create_backup(operation, entries)
    except (bk.BackupError, OSError) as e:
        return {'name': name, 'status': 'failed', 'detail': f'备份失败，已放弃：{e}', 'links': 0}
    # 动手前就置顶：之后不管成功、失败还是进程被杀，原内容所在的这个包都不会被列进「建议清理」
    try:
        bk.pin_backup(backup.stem, True)
    except (bk.BackupError, OSError):
        pass

    swapped: list[tuple[str, str, str]] = []
    made_target: Optional[str] = None
    try:
        for entry in uniq:
            path = entry['path']
            if os.path.realpath(path) != entry['real'] or _digest(_tree(path)) != entry['digest']:
                raise HubError(f'副本已变化，请重新预检：{path}')
        if not at_target:
            _copy_verify(source, target, g['content_hash'])
            made_target = target
        for c in to_link:
            if keeper:
                kind, saved = 'moved', config.lynx_temp_path(c['path'], 'bak')
                os.replace(c['path'], saved)
            else:
                kind, saved = _replace_with_symlink(c['path'], target_real)
            swapped.append((c['path'], kind, saved))
        if keeper and _digest(_tree(keeper)) != g['content_hash']:
            raise HubError('保留版本已变化')
    except (HubError, bk.BackupError, OSError) as e:
        left = _undo(swapped, made_target)
        if left:
            detail = f'收拢失败：{e}。有 {len(left)} 处没能撤回（' + '、'.join(left) + '），原内容在备份里，可以恢复'
        else:
            detail = f'收拢失败，这一组的改动已全部撤回，原样未动：{e}'
        return {'name': name, 'status': 'failed', 'detail': detail, 'backup': backup.stem, 'links': 0}

    # 整组都成功才清掉改名留下的 .bak（内容已在备份包里）
    for _path, kind, saved in swapped:
        if kind == 'moved' and os.path.islink(saved):
            bk._unlink_quiet(saved)
        elif kind in ('dir', 'moved'):
            shutil.rmtree(saved, ignore_errors=True)
    try:
        bk.seal(backup)
    except (bk.BackupError, OSError):
        pass  # 封存只记录改动后的状态，失败不影响已经完成的收拢
    if keeper:
        return {'name': name, 'status': 'done', 'action': 'disable', 'links': 0, 'disabled': len(to_link),
                'detail': f'已保留 {keeper}，停用 {len(to_link)} 处入口', 'backup': backup.stem}
    ow = len(g.get('overwrite', []))
    return {'name': name, 'status': 'done',
            'detail': f'已收拢到 {target}，建立 {len(to_link)} 条软链' + (f'，其中覆盖其他版本 {ow} 处（原内容在备份里）' if ow else ''),
            'backup': backup.stem, 'links': len(to_link)}
