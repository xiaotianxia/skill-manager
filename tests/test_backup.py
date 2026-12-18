"""备份包测试：创建/校验、恢复、冲突、拒绝、损坏、保留策略、管理操作。"""
from __future__ import annotations

import json
import os
import shutil
import time
import zipfile

import pytest

from skillmanager import backup as bk
from skillmanager.backup import BackupError


@pytest.fixture
def env(tmp_path):
    skills = tmp_path / 'skills'
    skills.mkdir()
    root = tmp_path / 'backups'
    return {'skills': skills, 'root': root, 'roots': [str(tmp_path)], 'tmp': tmp_path}


def _file(env, name='a.md', text='hello'):
    p = env['skills'] / name
    p.write_text(text, encoding='utf-8')
    return p


def _skill_dir(env, name='foo'):
    d = env['skills'] / name
    (d / 'sub').mkdir(parents=True)
    (d / 'SKILL.md').write_text('---\nname: foo\n---\n', encoding='utf-8')
    (d / 'sub' / 'x.txt').write_text('x', encoding='utf-8')
    script = d / 'run.sh'
    script.write_text('echo hi', encoding='utf-8')
    os.chmod(script, 0o755)
    os.symlink('SKILL.md', d / 'link.md')
    return d


# ---------- 创建 ----------

def test_create_file_backup_verifies(env):
    f = _file(env)
    zp = bk.create_backup('fix-version', [{'path': str(f), 'skill_id': 't:foo'}], root=env['root'])
    m = bk.verify_backup(zp)
    assert m['entries'][0]['kind'] == 'file' and m['entries'][0]['skill_id'] == 't:foo'
    assert oct(zp.stat().st_mode & 0o777) == '0o600'
    assert not list(env['root'].glob('.*.tmp'))


def test_create_missing_path_raises_and_leaves_nothing(env):
    with pytest.raises(BackupError):
        bk.create_backup('x', [{'path': str(env['skills'] / 'nope')}], root=env['root'])
    assert not list(env['root'].glob('*'))


def test_create_empty_entries_raises(env):
    with pytest.raises(BackupError):
        bk.create_backup('x', [], root=env['root'])


@pytest.mark.parametrize('failure', ['unpack', 'switch'])
def test_failed_restore_preserves_live_directory(env, monkeypatch, failure):
    directory = _skill_dir(env)
    package = bk.create_backup('fix', [{'path': str(directory)}], root=env['root'])
    (directory / 'SKILL.md').write_text('keep this version')
    bk.seal(package)
    before = bk.snapshot(str(directory))
    extract = bk._extract
    replace = os.replace
    extracted = []

    def fail_second_file(archive, member, dest, mode):
        if extracted:
            raise OSError('disk full')
        extract(archive, member, dest, mode)
        extracted.append(member)

    def fail_switch(source, dest):
        if os.path.basename(source) == 'new' and dest == str(directory):
            raise OSError('cannot switch')
        return replace(source, dest)

    if failure == 'unpack':
        monkeypatch.setattr(bk, '_extract', fail_second_file)
    else:
        monkeypatch.setattr(os, 'replace', fail_switch)
    response = bk.restore(package.stem, dry_run=False, root=env['root'])
    assert response['results'][0]['status'] == 'failed'
    assert bk.snapshot(str(directory)) == before
    assert not list(directory.parent.glob('.lynx-*'))


def test_conflict_approval_is_per_file(env):
    files = [_file(env, name) for name in ('a', 'b')]
    package = bk.create_backup('fix', [{'path': str(path)} for path in files], root=env['root'])
    for path in files:
        path.write_text('edit')
    plan = bk.plan_restore(package.stem, root=env['root'])
    response = bk.restore(package.stem, dry_run=False, root=env['root'], approvals={'0': plan[0]['revision']})
    assert [row['status'] for row in response['results']] == ['restored', 'conflict']
    assert [path.read_text() for path in files] == ['hello', 'edit']
    assert bk._read_meta(package)['restored_at'] is None


def test_lightweight_list_defers_payload_check(env, monkeypatch):
    package = bk.create_backup('fix', [{'path': str(_file(env))}], root=env['root'])
    monkeypatch.setattr(bk, '_check_member', lambda *args: pytest.fail('read payload'))
    row = bk.list_backups(root=env['root'], verify=False)['backups'][0]
    assert row['id'] == package.stem and row['status'] == 'pending'


def test_permissions_edited_after_seal_require_confirmation(env):
    directory = _skill_dir(env)
    package = bk.create_backup('fix', [{'path': str(directory)}], root=env['root'])
    (directory / 'SKILL.md').write_text('updated')
    bk.seal(package)
    (directory / 'run.sh').chmod(0o644)
    row = bk.restore(package.stem, dry_run=False, root=env['root'])['results'][0]
    assert row['status'] == 'conflict'
    assert (directory / 'run.sh').stat().st_mode & 0o777 == 0o644


def test_same_second_names_do_not_collide(env):
    f = _file(env)
    a = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    b = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    assert a != b and a.exists() and b.exists()


def test_snapshot_symlink_records_target_only(env):
    d = _skill_dir(env)
    snap = bk.snapshot(str(d / 'link.md'))
    assert snap['kind'] == 'symlink' and snap['link_target'] == 'SKILL.md'
    dsnap = bk.snapshot(str(d))
    assert dsnap['links'] == {'link.md': 'SKILL.md'} and 'link.md' not in dsnap['files']


# ---------- 恢复 ----------

def test_isolate_dir_then_restore_roundtrip(env):
    d = _skill_dir(env)
    before = bk.snapshot(str(d))
    zp = bk.create_backup('isolate', [{'path': str(d), 'action': 'isolate', 'skill_id': 't:foo'}], root=env['root'], security=True)
    shutil.rmtree(d)
    bk.seal(zp)
    plan = bk.plan_restore(zp.stem, root=env['root'], roots=env['roots'])
    assert plan[0]['status'] == 'ready'
    res = bk.restore(zp.stem, dry_run=False, root=env['root'], roots=env['roots'])
    assert res['results'][0]['status'] == 'restored'
    assert res['pre_restore_backup'] is None  # 原位置已不存在，无需打 pre-restore 包
    assert bk.snapshot(str(d))['sha256'] == before['sha256']
    assert os.readlink(d / 'link.md') == 'SKILL.md'
    assert (os.stat(d / 'run.sh').st_mode & 0o777) == 0o755


def test_restore_dry_run_does_not_write(env):
    f = _file(env, text='old')
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    f.write_text('new', encoding='utf-8')
    bk.seal(zp)
    res = bk.restore(zp.stem, root=env['root'], roots=env['roots'])
    assert res['dry_run'] is True and res['results'][0]['status'] == 'ready'
    assert f.read_text(encoding='utf-8') == 'new'


def test_restore_symlink_entry(env):
    d = _skill_dir(env)
    link = d / 'link.md'
    zp = bk.create_backup('relink', [{'path': str(link)}], root=env['root'])
    link.unlink()
    os.symlink('sub/x.txt', link)
    bk.seal(zp)
    bk.restore(zp.stem, dry_run=False, root=env['root'], roots=env['roots'])
    assert os.readlink(link) == 'SKILL.md'


def test_unchanged_is_not_restored(env):
    f = _file(env)
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    bk.seal(zp)
    plan = bk.plan_restore(zp.stem, root=env['root'], roots=env['roots'])
    assert plan[0]['status'] == 'unchanged'


def test_conflict_skip_and_overwrite_and_undo(env):
    f = _file(env, text='a')
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    f.write_text('b', encoding='utf-8')
    bk.seal(zp)
    f.write_text('c', encoding='utf-8')  # 备份之后又被人改过
    assert bk.plan_restore(zp.stem, root=env['root'], roots=env['roots'])[0]['status'] == 'conflict'

    skipped = bk.restore(zp.stem, dry_run=False, on_conflict='skip', root=env['root'], roots=env['roots'])
    assert skipped['results'][0]['applied'] is False and f.read_text(encoding='utf-8') == 'c'

    done = bk.restore(zp.stem, dry_run=False, on_conflict='overwrite', root=env['root'], roots=env['roots'])
    assert done['results'][0]['status'] == 'restored' and f.read_text(encoding='utf-8') == 'a'
    assert done['pre_restore_backup']

    # 恢复本身可撤销：还原 pre-restore 包，回到 'c'
    bk.restore(done['pre_restore_backup'], dry_run=False, root=env['root'], roots=env['roots'])
    assert f.read_text(encoding='utf-8') == 'c'


def test_unsealed_backup_with_changed_file_is_conflict(env):
    f = _file(env, text='a')
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    f.write_text('b', encoding='utf-8')
    assert bk.plan_restore(zp.stem, root=env['root'], roots=env['roots'])[0]['status'] == 'conflict'


def test_partial_restore_by_index(env):
    a = _file(env, 'a.md', 'a1')
    b = _file(env, 'b.md', 'b1')
    zp = bk.create_backup('x', [{'path': str(a)}, {'path': str(b)}], root=env['root'])
    a.write_text('a2', encoding='utf-8')
    b.write_text('b2', encoding='utf-8')
    bk.seal(zp)
    bk.restore(zp.stem, indexes=[1], dry_run=False, root=env['root'], roots=env['roots'])
    assert a.read_text(encoding='utf-8') == 'a2' and b.read_text(encoding='utf-8') == 'b1'


# ---------- 拒绝 ----------

def test_refuse_outside_allowed_roots(env):
    f = _file(env)
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    f.write_text('changed', encoding='utf-8')
    bk.seal(zp)
    plan = bk.plan_restore(zp.stem, root=env['root'], roots=[str(env['tmp'] / 'elsewhere')])
    assert plan[0]['status'] == 'refused'
    res = bk.restore(zp.stem, dry_run=False, root=env['root'], roots=[str(env['tmp'] / 'elsewhere')])
    assert res['results'][0]['applied'] is False and f.read_text(encoding='utf-8') == 'changed'


def test_refuse_app_bundle_path(env):
    d = env['tmp'] / 'Fake.app' / 'skills'
    d.mkdir(parents=True)
    f = d / 'a.md'
    f.write_text('x', encoding='utf-8')
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    f.write_text('y', encoding='utf-8')
    bk.seal(zp)
    plan = bk.plan_restore(zp.stem, root=env['root'], roots=env['roots'])
    assert plan[0]['status'] == 'refused' and '.app' in plan[0]['detail']


def test_illegal_backup_id(env):
    for bad in ('../x', 'a/b', '.hidden', ''):
        with pytest.raises(BackupError):
            bk.plan_restore(bad, root=env['root'], roots=env['roots'])


def test_bad_on_conflict_value(env):
    f = _file(env)
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    with pytest.raises(BackupError):
        bk.restore(zp.stem, on_conflict='force', root=env['root'], roots=env['roots'])


# ---------- 损坏与篡改 ----------

def test_corrupt_zip_marked_and_cannot_restore(env):
    f = _file(env)
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    data = bytearray(zp.read_bytes())
    data[len(data) // 2] ^= 0xFF
    zp.write_bytes(bytes(data))
    rows = bk.list_backups(root=env['root'])['backups']
    assert rows[0]['status'] == 'corrupt' and rows[0]['error']
    with pytest.raises(BackupError):
        bk.restore(zp.stem, dry_run=False, root=env['root'], roots=env['roots'])


def test_tampered_hash_detected(env):
    f = _file(env, text='orig')
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    out = zp.with_name('t.zip')
    with zipfile.ZipFile(zp) as zin, zipfile.ZipFile(out, 'w') as zout:
        for n in zin.namelist():
            zout.writestr(n, b'tampered' if n.endswith('/data') else zin.read(n))
    with pytest.raises(BackupError):
        bk.verify_backup(out)


def test_path_traversal_in_manifest_rejected(env):
    d = _skill_dir(env)
    zp = bk.create_backup('x', [{'path': str(d)}], root=env['root'])
    with zipfile.ZipFile(zp) as zf:
        manifest = json.loads(zf.read('manifest.json'))
        members = {n: zf.read(n) for n in zf.namelist()}
    entry = manifest['entries'][0]
    entry['files']['../evil.txt'] = entry['files']['sub/x.txt']
    members['manifest.json'] = json.dumps(manifest).encode('utf-8')
    members['payload/0/../evil.txt'] = b'x'
    evil = zp.with_name('evil.zip')
    with zipfile.ZipFile(evil, 'w') as zf:
        for n, b in members.items():
            zf.writestr(n, b)
    with pytest.raises(BackupError):
        bk.verify_backup(evil)


# ---------- 列表与保留策略 ----------

def test_list_reports_status_and_counts(env):
    d = _skill_dir(env)
    f = _file(env)
    bk.create_backup('x', [{'path': str(d), 'skill_id': 't:foo'}, {'path': str(f), 'skill_id': 't:foo'}], root=env['root'], security=True)
    out = bk.list_backups(root=env['root'])
    row = out['backups'][0]
    assert row['status'] == 'ok' and row['entries'] == 2 and row['skills'] == 1 and row['security'] is True
    assert out['size_warning'] is False


def test_retention_expired_keeps_recent_ten_and_pinned(env):
    f = _file(env)
    ids = [bk.create_backup('x', [{'path': str(f)}], root=env['root']).stem for _ in range(12)]
    bk.pin_backup(ids[0], True, root=env['root'])  # 最旧的一个置顶
    future = time.time() + 40 * 86400
    rows = {r['id']: r for r in bk.list_backups(root=env['root'], now=future)['backups']}
    flagged = [i for i, r in rows.items() if r['suggest_cleanup'] == 'expired']
    assert len(flagged) == 1 and flagged[0] == ids[1]  # 12 个里最新 10 个保留，置顶的不算，剩下 ids[1]
    assert rows[ids[0]]['suggest_cleanup'] is None
    # 30 天内一个都不建议清理
    now_rows = bk.list_backups(root=env['root'])['backups']
    assert all(r['suggest_cleanup'] is None for r in now_rows)


def test_restored_backup_suggested_after_seven_days(env):
    f = _file(env, text='a')
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    f.write_text('b', encoding='utf-8')
    bk.seal(zp)
    bk.restore(zp.stem, dry_run=False, root=env['root'], roots=env['roots'])
    row = [r for r in bk.list_backups(root=env['root'])['backups'] if r['id'] == zp.stem][0]
    assert row['status'] == 'restored' and row['suggest_cleanup'] is None
    later = [r for r in bk.list_backups(root=env['root'], now=time.time() + 8 * 86400)['backups'] if r['id'] == zp.stem][0]
    assert later['suggest_cleanup'] == 'restored'


def test_size_warning(env, monkeypatch):
    f = _file(env)
    bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    monkeypatch.setattr(bk, 'SIZE_WARN_BYTES', 1)
    assert bk.list_backups(root=env['root'])['size_warning'] is True


# ---------- 管理 ----------

def test_pinned_cannot_be_deleted_then_can(env):
    f = _file(env)
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    bk.pin_backup(zp.stem, True, root=env['root'])
    with pytest.raises(BackupError):
        bk.delete_backup(zp.stem, root=env['root'])
    bk.pin_backup(zp.stem, False, root=env['root'])
    bk.delete_backup(zp.stem, root=env['root'])
    assert not zp.exists() and not zp.with_suffix('.meta.json').exists()


def test_export_copies_and_refuses_overwrite(env):
    f = _file(env)
    zp = bk.create_backup('x', [{'path': str(f)}], root=env['root'])
    dest = env['tmp'] / 'out'
    dest.mkdir()
    path = bk.export_backup(zp.stem, str(dest), root=env['root'])
    assert os.path.isfile(path)
    with pytest.raises(BackupError):
        bk.export_backup(zp.stem, str(dest), root=env['root'])
    with pytest.raises(BackupError):
        bk.export_backup(zp.stem, str(env['tmp'] / 'missing'), root=env['root'])
