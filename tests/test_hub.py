"""收拢（hub merge）测试：候选发现、只读跳过、执行与回滚、目标目录校验。"""
from __future__ import annotations

import os

import pytest

from skillmanager import hub
from skillmanager.models import Skill

SAME = "---\nname: foo\ndescription: same everywhere\n---\nbody\n"


def _mk(root, rel, content=SAME):
    d = root / rel
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(content, encoding="utf-8")
    return str(d)


def _skill(name, installs):
    s = Skill(name=name, path=installs[0]["path"], source="t")
    s.installs = installs
    return s


def _inst(path, scope="user", agent="a"):
    return {"id": f"t:{os.path.basename(path)}", "path": path, "source": "t", "agent": agent, "scope": scope}


def test_plan_finds_writable_groups_and_drops_readonly_sources(tmp_path):
    hub_path = str(tmp_path / "hub")
    user_a = _mk(tmp_path, "a/skills/foo")
    user_b = _mk(tmp_path, "b/skills/foo")
    plugin = _mk(tmp_path, "c/skills/foo")
    skills = [_skill("foo", [_inst(user_a, "user"), _inst(user_b, "project"), _inst(plugin, "plugin")])]
    groups = hub._groups(skills, hub_path)
    assert len(groups) == 1
    g = groups[0]
    assert g["name"] == "foo"
    assert len(g["writable"]) == 2
    # 只读来源（plugin）不进候选组，也没有 readonly 字段
    assert "readonly" not in g
    assert all(w["scope"] in hub.WRITABLE_SCOPES for w in g["writable"])


def test_plan_ignores_single_writable_and_all_readonly(tmp_path):
    hub_path = str(tmp_path / "hub")
    one = _skill("one", [_inst(_mk(tmp_path, "a/skills/one"), "user"),
                          _inst(_mk(tmp_path, "b/skills/one"), "plugin")])
    ro = _skill("ro", [_inst(_mk(tmp_path, "c/skills/ro"), "plugin"),
                        _inst(_mk(tmp_path, "d/skills/ro"), "builtin")])
    assert hub._groups([one, ro], hub_path) == []


def test_apply_dry_run_plans(tmp_path):
    hub_path = str(tmp_path / "hub")
    a = _mk(tmp_path, "a/skills/foo")
    b = _mk(tmp_path, "b/skills/foo")
    g = hub._groups([_skill("foo", [_inst(a), _inst(b, "project")])], hub_path)[0]
    r = hub._apply_group(g, hub_path, dry_run=True)
    assert r["status"] == "planned"
    assert r["links"] == 2
    # 只读，什么都没动
    assert os.path.isdir(a) and os.path.isdir(b)


def test_apply_collapses_copies_to_symlinks(tmp_path):
    hub_path = str(tmp_path / "hub")
    a = _mk(tmp_path, "a/skills/foo")
    b = _mk(tmp_path, "b/skills/foo")
    g = hub._groups([_skill("foo", [_inst(a), _inst(b, "project")])], hub_path)[0]
    r = hub._apply_group(g, hub_path, dry_run=False)
    assert r["status"] == "done"
    assert r["links"] == 2
    target = os.path.join(hub_path, "foo")
    assert os.path.isfile(os.path.join(target, "SKILL.md"))
    # 两处原副本都变成了软链，指向 hub 里的真身
    for p in (a, b):
        assert os.path.islink(p)
        assert os.path.realpath(p) == os.path.realpath(target)
    # 备份包存在且置顶
    rows = __import__("skillmanager.backup", fromlist=["list_backups"]).list_backups()
    assert rows["backups"] and rows["backups"][0]["op"] == "merge-hub"
    assert rows["backups"][0]["pinned"] is True


def test_apply_skips_readonly_copies(tmp_path):
    hub_path = str(tmp_path / "hub")
    a = _mk(tmp_path, "a/skills/foo")
    b = _mk(tmp_path, "b/skills/foo")
    plugin = _mk(tmp_path, "c/skills/foo")
    g = hub._groups([_skill("foo", [_inst(a), _inst(b, "project"), _inst(plugin, "plugin")])], hub_path)[0]
    r = hub._apply_group(g, hub_path, dry_run=False)
    assert r["status"] == "done"
    assert os.path.islink(a) and os.path.islink(b)
    # 只读副本原样保留（还是真目录，不是软链）
    assert os.path.isdir(plugin) and not os.path.islink(plugin)


def test_apply_rejects_hub_inside_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path / "sm"))
    with pytest.raises(hub.HubError):
        hub._validate_hub(str(tmp_path / "sm" / "skills"))
    with pytest.raises(hub.HubError):
        hub._validate_hub(str(tmp_path / "sm"))


def test_apply_rejects_hub_inside_app_bundle(tmp_path):
    app = tmp_path / "Foo.app" / "Contents"
    app.mkdir(parents=True)
    with pytest.raises(hub.HubError):
        hub._validate_hub(str(app))


def test_apply_skips_collision_at_target(tmp_path):
    hub_path = str(tmp_path / "hub")
    a = _mk(tmp_path, "a/skills/foo")
    b = _mk(tmp_path, "b/skills/foo")
    # 目标位置已经有不相干内容
    target = os.path.join(hub_path, "foo")
    os.makedirs(target)
    with open(os.path.join(target, "SKILL.md"), "w", encoding="utf-8") as f:
        f.write("---\nname: foo\n---\nother\n")
    g = hub._groups([_skill("foo", [_inst(a), _inst(b, "project")])], hub_path)[0]
    r = hub._apply_group(g, hub_path, dry_run=False)
    assert r["status"] == "skipped"
    assert "已有内容" in r["detail"]
    # 两个副本都没动
    assert os.path.isdir(a) and os.path.isdir(b)


def test_apply_unknown_names_raise(tmp_path):
    with pytest.raises(hub.HubError):
        hub.apply_merge(["nope"], hub=str(tmp_path / "hub"))


def test_same_name_different_content_is_conflict(tmp_path):
    hub_path = str(tmp_path / 'hub')
    a1 = _mk(tmp_path, 'a/skills/foo')
    a2 = _mk(tmp_path, 'b/skills/foo')
    b1 = _mk(tmp_path, 'c/skills/foo', SAME + 'more\n')
    b2 = _mk(tmp_path, 'd/skills/foo', SAME + 'more\n')
    skills = [_skill('foo', [_inst(a1), _inst(a2, 'project')]),
              _skill('foo', [_inst(b1), _inst(b2, 'project')])]
    groups = hub._groups(skills, hub_path)
    assert len(groups) == 2
    assert all(g['conflict'] for g in groups)
    assert len({g['id'] for g in groups}) == 2          # id 区分同名分组
    assert all(g['mtime'] >= 0 for g in groups)
    for g in groups:
        assert hub._apply_group(g, hub_path, dry_run=True)['status'] == 'skipped'
        assert hub._apply_group(g, hub_path, dry_run=False)['status'] == 'skipped'
    # 什么都没动
    assert all(os.path.isdir(p) and not os.path.islink(p) for p in (a1, a2, b1, b2))


def test_unique_name_group_id_is_name(tmp_path):
    hub_path = str(tmp_path / 'hub')
    a = _mk(tmp_path, 'a/skills/foo')
    b = _mk(tmp_path, 'b/skills/foo')
    g = hub._groups([_skill('foo', [_inst(a), _inst(b, 'project')])], hub_path)[0]
    assert g['id'] == 'foo' and g['conflict'] is False
    assert g['target'] == os.path.join(hub_path, 'foo')


@pytest.mark.parametrize('difference', ['script', 'executable', 'link', 'extra'])
def test_same_markdown_different_directories_require_choice(tmp_path, difference):
    paths = [_mk(tmp_path, f'{agent}/foo') for agent in ('a', 'b')]
    for agent in ('a', 'b'):
        script = tmp_path / agent / 'foo' / 'run'
        if difference == 'link':
            script.symlink_to(agent)
        elif difference != 'extra' or agent == 'a':
            script.write_text(agent if difference == 'script' else 'same')
            script.chmod(0o755 if difference == 'executable' and agent == 'b' else 0o644)
    groups = hub._groups([_skill('foo', [_inst(path) for path in paths])], str(tmp_path / 'hub'))
    assert len(groups) == 2
    assert all(group['conflict'] and group['differences'] == ['run'] for group in groups)
    assert not any(group['recommended'] for group in groups)


def test_custom_preview_rejects_later_edit(tmp_path, monkeypatch):
    paths = [_mk(tmp_path, f'{agent}/foo') for agent in ('a', 'b')]
    skills = [_skill('foo', [_inst(path) for path in paths])]
    monkeypatch.setattr(hub.config, 'home', lambda: str(tmp_path))
    monkeypatch.setattr(hub, '_derive', lambda: skills)
    target = str(tmp_path / 'custom')
    preview = hub.apply_merge(['foo'], target)
    assert preview['results'][0]['target'] == os.path.join(target, 'foo')
    assert preview['results'][0]['link_paths'] == paths
    for agent in ('a', 'b'):
        (tmp_path / agent / 'foo' / 'run').write_text('new')
    with pytest.raises(hub.HubError, match='重新预检'):
        hub.apply_merge(['foo'], target, dry_run=False, revision=preview['revision'])
    assert all(not os.path.islink(path) for path in paths)
    revision = hub.apply_merge(['foo'], target)['revision']
    assert hub.apply_merge(['foo'], target, dry_run=False, revision=revision)['results'][0]['status'] == 'done'


def _conflict_groups(tmp_path, hub_path):
    a1 = _mk(tmp_path, 'a/skills/foo')
    a2 = _mk(tmp_path, 'b/skills/foo')
    b1 = _mk(tmp_path, 'c/skills/foo', SAME + 'more\n')
    b2 = _mk(tmp_path, 'd/skills/foo', SAME + 'more\n')
    skills = [_skill('foo', [_inst(a1), _inst(a2, 'project')]),
              _skill('foo', [_inst(b1), _inst(b2, 'project')])]
    return hub._groups(skills, hub_path), (a1, a2, b1, b2)


def test_resolve_conflict_merges_other_versions_into_choice(tmp_path):
    hub_path = str(tmp_path / 'hub')
    groups, (a1, a2, b1, b2) = _conflict_groups(tmp_path, hub_path)
    chosen = next(g for g in groups if {w['path'] for w in g['writable']} == {a1, a2})
    merged = hub._resolve_conflict(chosen, groups)
    assert merged['conflict'] is False
    assert [w['path'] for w in merged['writable']][:2] == [a1, a2]       # 选定版本排在最前
    assert set(merged['overwrite']) == {b1, b2}
    r = hub._apply_group(merged, hub_path, dry_run=True)
    assert r['status'] == 'planned' and r['links'] == 4
    assert '覆盖其他版本 2 处' in r['detail']
    assert all(os.path.isdir(p) and not os.path.islink(p) for p in (a1, a2, b1, b2))


def test_resolve_conflict_refuses_when_target_holds_overwritten_version(tmp_path):
    hub_path = str(tmp_path / 'hub')
    a1 = _mk(tmp_path, 'a/skills/foo')
    a2 = _mk(tmp_path, 'b/skills/foo')
    h = _mk(tmp_path, 'hub/foo', SAME + 'more\n')       # hub 里现在放的是另一个版本
    b2 = _mk(tmp_path, 'd/skills/foo', SAME + 'more\n')
    skills = [_skill('foo', [_inst(a1), _inst(a2, 'project')]),
              _skill('foo', [_inst(h), _inst(b2, 'project')])]
    groups = hub._groups(skills, hub_path)
    chosen = next(g for g in groups if a1 in {w['path'] for w in g['writable']})
    r = hub._apply_group(hub._resolve_conflict(chosen, groups), hub_path, dry_run=True)
    assert r['status'] == 'skipped' and '另一个版本' in r['detail']


def _ver(v):
    return f"---\nname: foo\nversion: {v}\ndescription: d\n---\nbody {v}\n"


def test_plan_includes_lone_variant_and_shared_aliases(tmp_path):
    a, b, c = [_mk(tmp_path, f'{agent}/foo', _ver(version))
               for agent, version in [('a', '1'), ('b', '1'), ('c', '2')]]
    groups = hub._groups([_skill('foo', [_inst(a), _inst(b, agent='b')]),
                          _skill('foo', [_inst(c, agent='c')])], str(tmp_path / 'hub'))
    assert [(g['version'], len(g['writable'])) for g in groups] == [('1', 2), ('2', 1)]
    assert all(g['conflict'] and not g['call_conflict'] for g in groups)
    assert groups[0]['files']['SKILL.md'] != groups[1]['files']['SKILL.md']
    alias = str(tmp_path / 'alias')
    os.symlink(a, alias)
    entry = dict(_inst(a), aliases=[_inst(alias, agent='b')])
    shared, = hub._groups([_skill('foo', [entry])], str(tmp_path / 'hub'))
    assert shared['shared'] and len(shared['writable']) == 2


def test_disable_requires_preview_and_restores_other_installs(tmp_path, monkeypatch):
    monkeypatch.setattr(hub.config, 'home', lambda: str(tmp_path))
    a, b, c = [_mk(tmp_path, f'{agent}/foo', _ver('2' if agent == 'c' else '1')) for agent in 'abc']
    monkeypatch.setattr(hub, '_derive', lambda: [_skill('foo', [_inst(a), _inst(b)]), _skill('foo', [_inst(c)])])
    target = str(tmp_path / 'hub')
    key = hub.plan_merge(target)['groups'][0]['id']
    keep = {key: b}
    with pytest.raises(hub.HubError, match='选中的版本'):
        hub.apply_merge([key], target, disable_others={key: c})
    with pytest.raises(hub.HubError, match='预检'):
        hub.apply_merge([key], target, dry_run=False, disable_others=keep)
    preview = hub.apply_merge([key], target, disable_others=keep)
    assert preview['results'][0]['disable_paths'] == [a, c]
    with pytest.raises(hub.HubError, match='重新预检'):
        hub.apply_merge([key], target, False, preview['revision'], {key: a})
    assert all(os.path.isdir(p) for p in (a, b, c))
    result = hub.apply_merge([key], target, False, preview['revision'], keep)
    assert result['results'][0]['disabled'] == 2 and os.path.isdir(b)
    assert not any(os.path.lexists(p) for p in (a, c, target))
    restored = hub.bk.restore(result['backups'][0], dry_run=False, roots=[str(tmp_path)])
    assert [item['status'] for item in restored['results']] == ['restored', 'restored']
    assert (tmp_path / 'c/foo/SKILL.md').read_text() == _ver('2')


def test_disable_reverts_if_second_move_fails(tmp_path, monkeypatch):
    a, b, c = [_mk(tmp_path, f'{agent}/foo') for agent in 'abc']
    target = str(tmp_path / 'hub')
    group, = hub._groups([_skill('foo', [_inst(a), _inst(b), _inst(c)])], target)
    replace = os.replace

    def fail_second_move(src, dest):
        if src == c:
            raise OSError('blocked')
        return replace(src, dest)

    monkeypatch.setattr(os, 'replace', fail_second_move)
    result = hub._apply_group(dict(group, keep_only=a), target, dry_run=False)
    assert result['status'] == 'failed' and 'blocked' in result['detail']
    assert all(os.path.isfile(os.path.join(path, 'SKILL.md')) for path in (a, b, c))


def _two_versions(tmp_path, v1, v2, tag=''):
    a = [_mk(tmp_path, f'a{tag}/skills/foo', _ver(v1)), _mk(tmp_path, f'b{tag}/skills/foo', _ver(v1))]
    b = [_mk(tmp_path, f'c{tag}/skills/foo', _ver(v2)), _mk(tmp_path, f'd{tag}/skills/foo', _ver(v2))]
    skills = [_skill('foo', [_inst(a[0]), _inst(a[1], 'project')]), _skill('foo', [_inst(b[0]), _inst(b[1], 'project')])]
    return hub._groups(skills, str(tmp_path / 'hub'))


def test_recommend_prefers_higher_version_over_mtime(tmp_path):
    groups = _two_versions(tmp_path, '1.4.0', '1.0.5')
    rec = [g for g in groups if g['recommended']]
    assert len(rec) == 1 and rec[0]['version'] == '1.4.0' and rec[0]['reason'] == 'version'
    # 1.10 比 1.9 高（按数字比，不是按字符串）
    rec = [g for g in _two_versions(tmp_path, '1.9', '1.10', 'x') if g['recommended']]
    assert rec[0]['version'] == '1.10'


def test_recommend_falls_back_to_mtime_when_versions_tie_or_missing(tmp_path):
    groups = _two_versions(tmp_path, '1.0', '1.0.0')   # 数值相等：分不出版本高低
    paths = {g['id']: g['writable'][0]['path'] for g in groups}
    old, new = sorted(paths.values())[0], sorted(paths.values())[1]
    os.utime(os.path.join(old, 'SKILL.md'), (1000, 1000))
    os.utime(os.path.join(new, 'SKILL.md'), (2000, 2000))
    skills = [_skill('foo', [_inst(old), _inst(old + '2' if False else old, 'project')])]
    groups = _two_versions(tmp_path, '1.0', '1.0.0', 'm')
    for g in groups:
        os.utime(os.path.join(g['writable'][0]['path'], 'SKILL.md'), (1000 if g['version'] == '1.0' else 2000,) * 2)
    groups = hub._groups([_skill('foo', [_inst(g['writable'][0]['path']), _inst(g['writable'][1]['path'], 'project')]) for g in groups], str(tmp_path / 'hub'))
    rec = [g for g in groups if g['recommended']]
    assert len(rec) == 1 and rec[0]['reason'] == 'mtime' and rec[0]['version'] == '1.0.0'
