'''重复安装收拢（hub merge）：把同一 skill 的多份可写副本集中到统一目录，其余位置改成指向它的软链。

安全模型沿用 fixer / backup 的约定：
- plan_merge 只读，返回候选组；只读副本（plugin/builtin/runtime、.app 内）只展示、绝不动作
- apply_merge 先 create_backup 打包所有可写副本，校验通过才动手；每个副本改名 .lynx-bak → 建软链 → 复验；任何一步失败，整组已经改掉的副本按逆序撤回
- 目标 hub 必须是中立目录：拒绝 .app 内路径与引擎数据目录（~/.skill-manager）
- 只动 user / project 层；内容不同的同名 skill 不会进候选（交给 same-name 规则处理）

性能说明：候选发现要用 ALL_SCOPES 全量扫描（含只读来源，用于「展示不动它」），实测在几千个
skill 的机器上单次扫描要 10+ 秒——绝大部分耗时在 scan_sources() 逐个解析 SKILL.md，真正算
候选组（_groups）本身只要几十毫秒。短 TTL 缓存：同一引擎进程内，_DERIVE_TTL 秒内重复调用
plan_merge 不重新扫描，直接复用上次结果——打开向导/切换候选/再打开一次都不用再等一轮扫描。
执行收拢（apply_merge 成功写盘）之后立即失效缓存，保证下次拿到的是写盘后的最新状态。
'''
from __future__ import annotations

import hashlib
import os
import shutil
import time
from typing import Any, Optional

from . import backup as bk, config
from .engine import build_sources_from_discovery
from .installs import merge_installs
from .scanner import scan_sources

# 收拢要看到全部副本（含只读的那份，用于展示「不动它」），所以候选发现走全范围；
# 但只有 user/project 两层是可写的，其余一律跳过。
ALL_SCOPES = ('user', 'project', 'plugin', 'builtin', 'runtime')
WRITABLE_SCOPES = ('user', 'project')
DEFAULT_HUB = os.path.join(config.home(), '.agents', 'skills')
OP = 'merge-hub'

# 短 TTL 缓存：避免每次打开向导都重新做一次全量扫描（实测单次 10+ 秒）。
_DERIVE_TTL = 30.0
_derive_cache: dict[str, Any] = {'at': 0.0, 'skills': None}


class HubError(Exception):
    '''收拢相关的可预期错误（非法目标、找不到组、校验不一致等）。'''


# ---------- 候选发现 ----------

def _sha_skillmd(path: str) -> str:
    try:
        with open(os.path.join(path, 'SKILL.md'), 'rb') as f:
            return hashlib.sha1(f.read()).hexdigest()
    except OSError:
        return 'unreadable:' + path


def _writable(inst: dict[str, Any]) -> bool:
    return inst.get('scope') in WRITABLE_SCOPES and config.protect_reason_for_path(inst['path']) is None


def invalidate_derive_cache() -> None:
    '''收拢写盘后、或任何需要强制重新扫描时调用，让下次 plan_merge 拿到最新磁盘状态。'''
    _derive_cache['skills'] = None
    _derive_cache['at'] = 0.0


def _derive(force: bool = False) -> list:
    '''全范围发现 + 同内容归并，返回带 installs 的 skill 列表。_DERIVE_TTL 秒内命中缓存直接返回。'''
    now = time.time()
    if not force and _derive_cache['skills'] is not None and now - _derive_cache['at'] < _DERIVE_TTL:
        return _derive_cache['skills']
    sources, meta = build_sources_from_discovery(ALL_SCOPES)
    skills = scan_sources(sources, meta)
    skills = merge_installs(skills)
    _derive_cache['skills'] = skills
    _derive_cache['at'] = now
    return skills


def _safe_name(name: Any) -> bool:
    '''收拢目标 = hub/name，name 来自 frontmatter：只接受单段目录名，`../x`、绝对路径、带分隔符的一律不收拢。'''
    if not isinstance(name, str) or name.strip() in ('', '.', '..') or '\x00' in name:
        return False
    if os.sep in name or (os.altsep and os.altsep in name):
        return False
    return os.path.basename(name) == name


def _groups(skills, hub: str) -> list[dict[str, Any]]:
    '''从已归并的 skill 列表里挑出可收拢的候选组（>=2 处可写）。'''
    groups: list[dict[str, Any]] = []
    for s in skills:
        insts = s.installs or []
        if len(insts) < 2:
            continue
        writable = [i for i in insts if _writable(i)]
        if len(writable) < 2:                       # 至少要两处可写，才有「收拢到一处」的意义
            continue
        if not _safe_name(s.name):                  # name 能跳出 hub 的不进候选
            continue
        readonly = [i for i in insts if i not in writable]
        canonical = next((i for i in writable if config.is_under(i['path'], hub)), writable[0])
        groups.append({
            'name': s.name,
            'content_hash': _sha_skillmd(canonical['path']),
            'writable': writable,
            'readonly': readonly,
            'canonical': canonical['path'],
            'target': os.path.join(hub, s.name),
        })
    groups.sort(key=lambda g: (-len(g['writable']), g['name']))
    return groups


def plan_merge(hub: Optional[str] = None) -> dict[str, Any]:
    '''只读：列出可收拢的候选组。每组含可写副本与只读副本（后者仅展示）。'''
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
        if _sha_skillmd(tmp) != expected_sha:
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
            if kind == 'dir':
                os.replace(saved, path)
            else:
                os.symlink(saved, path)
        except OSError:
            left.append(path)
    if made_target and not left:
        shutil.rmtree(made_target, ignore_errors=True)
    return left


def apply_merge(names: list[str], hub: Optional[str] = None, dry_run: bool = True) -> dict[str, Any]:
    '''对选定组执行收拢。names 是组名（skill 名）列表；dry_run=True 只给计划。'''
    if not names:
        raise HubError('没有选择要收拢的组')
    hub = _validate_hub(hub)
    plan = plan_merge(hub)
    by_name = {g['name']: g for g in plan['groups']}
    unknown = [n for n in names if n not in by_name]
    if unknown:
        raise HubError('找不到这些组（可能已收拢或内容变了）：' + '、'.join(unknown))

    results: list[dict[str, Any]] = []
    backup_stems: list[str] = []
    for n in names:
        g = by_name[n]
        results.append(_apply_group(g, hub, dry_run))
        if dry_run is False and results[-1].get('backup'):
            backup_stems.append(results[-1]['backup'])
    if dry_run is False:
        invalidate_derive_cache()                   # 写盘后强制下次重新扫描，拿到最新磁盘状态
    return {'dry_run': dry_run, 'hub': hub, 'results': results, 'backups': backup_stems}


def _apply_group(g: dict[str, Any], hub: str, dry_run: bool) -> dict[str, Any]:
    name = g['name']
    target = g['target']
    target_real = os.path.realpath(target)

    # 去重（多个路径可能指向同一真实目录），保持代表优先的排序
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for c in g['writable']:
        r = os.path.realpath(c['path'])
        if r in seen:
            continue
        seen.add(r)
        uniq.append(c)

    at_target = [c for c in uniq if os.path.realpath(c['path']) == target_real]
    source = at_target[0]['path'] if at_target else uniq[0]['path']
    to_link = [c for c in uniq if c not in at_target]

    skip_reason = None
    # 写盘前再核对一次：目标必须正好是 hub 下的一层目录，不能借 name 或软链跳到别处
    if not _safe_name(name) or os.path.realpath(os.path.dirname(target)) != os.path.realpath(hub):
        skip_reason = f'目标位置不在收拢目录里，已拒绝：{target}'
    elif not at_target and os.path.lexists(target):
        skip_reason = f'目标位置已有内容（不是本组副本）：{target}'

    if dry_run:
        status = 'skipped' if skip_reason else 'planned'
        detail = skip_reason or f'将保留 {source} 为唯一真身（{target}），其余 {len(to_link)} 处改为软链'
        return {'name': name, 'status': status, 'detail': detail, 'links': 0 if skip_reason else len(to_link)}

    if skip_reason:
        return {'name': name, 'status': 'skipped', 'detail': skip_reason, 'links': 0}

    # 先打包所有可写副本（目录和软链都能快照），校验通过才动手
    entries = [{'path': c['path'], 'action': OP, 'skill_id': c['id']} for c in uniq]
    try:
        backup = bk.create_backup(OP, entries)
    except bk.BackupError as e:
        return {'name': name, 'status': 'failed', 'detail': f'备份失败，已放弃：{e}', 'links': 0}
    # 动手前就置顶：之后不管成功、失败还是进程被杀，原内容所在的这个包都不会被列进「建议清理」
    try:
        bk.pin_backup(backup.stem, True)
    except (bk.BackupError, OSError):
        pass

    swapped: list[tuple[str, str, str]] = []
    made_target: Optional[str] = None
    try:
        if not at_target:
            _copy_verify(source, target, g['content_hash'])
            made_target = target
        for c in to_link:
            kind, saved = _replace_with_symlink(c['path'], target_real)
            swapped.append((c['path'], kind, saved))
    except (HubError, OSError) as e:
        left = _undo(swapped, made_target)
        if left:
            detail = f'收拢失败：{e}。有 {len(left)} 处没能撤回（' + '、'.join(left) + '），原内容在备份里，可以恢复'
        else:
            detail = f'收拢失败，这一组的改动已全部撤回，原样未动：{e}'
        return {'name': name, 'status': 'failed', 'detail': detail, 'backup': backup.stem, 'links': 0}

    # 整组都成功才清掉改名留下的 .bak（内容已在备份包里）
    for _path, kind, saved in swapped:
        if kind == 'dir':
            shutil.rmtree(saved, ignore_errors=True)
    try:
        bk.seal(backup)
    except (bk.BackupError, OSError):
        pass  # 封存只记录改动后的状态，失败不影响已经完成的收拢
    return {'name': name, 'status': 'done', 'detail': f'已收拢到 {target}，建立 {len(to_link)} 条软链',
            'backup': backup.stem, 'links': len(to_link)}
