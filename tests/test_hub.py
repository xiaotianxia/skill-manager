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


def test_plan_finds_writable_groups_and_classifies_readonly(tmp_path):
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
    assert len(g["readonly"]) == 1
    assert g["readonly"][0]["scope"] == "plugin"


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
