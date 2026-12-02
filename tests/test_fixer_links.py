"""软链修复：双跳改指真身、断链移除；都走备份包可恢复，扫描之后状态变了就跳过。"""
from __future__ import annotations

import os

import pytest

from skillmanager import backup as bk
from skillmanager.api import ApiError, run_fix
from skillmanager.checks import check_symlinks
from skillmanager.fixer import APPLIED, FAILED, PLANNED, SKIPPED, Fixer
from skillmanager.scanner import scan_skill_dir

BOTH = {"broken-symlink", "double-hop-symlink"}
BASIC = "---\nname: foo\ndescription: x\n---\n"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path / "data"))
    return tmp_path


def _double_hop(tmp_path):
    real = tmp_path / "lib" / "foo"
    real.mkdir(parents=True)
    (real / "SKILL.md").write_text(BASIC, encoding="utf-8")
    mid = tmp_path / "mid"
    mid.mkdir()
    (mid / "foo").symlink_to(real)
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir(exist_ok=True)
    (skills_dir / "foo").symlink_to(mid / "foo")
    return real, skills_dir / "foo", skills_dir


def _ghost(tmp_path):
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir(exist_ok=True)
    link = skills_dir / "ghost"
    link.symlink_to(tmp_path / "nowhere")
    return link, skills_dir


def _fixer(tmp_path, skills_dir):
    skills = scan_skill_dir(skills_dir, "test")
    return skills, Fixer(skills, check_symlinks(skills), backup_dir=tmp_path / "bk")


def _restore(tmp_path, fixer):
    return bk.restore(fixer.backup_dir.stem, dry_run=False, root=tmp_path / "bk", roots=[str(tmp_path)])


def test_double_hop_is_relinked_to_real_dir_and_restorable(home):
    real, link, d = _double_hop(home)
    original = os.readlink(link)
    skills, fixer = _fixer(home, d)
    assert len(skills[0].link_chain) == 2
    [r] = fixer.apply(rules={"double-hop-symlink"})
    assert r.status == APPLIED and r.action == "relink"
    assert os.readlink(link) == os.path.realpath(real)
    assert (link / "SKILL.md").is_file()
    manifest = bk.verify_backup(fixer.backup_dir)
    assert manifest["op"] == "fix-symlinks" and manifest["entries"][0]["kind"] == "symlink"
    assert _restore(home, fixer)["results"][0]["status"] == "restored"
    assert os.readlink(link) == original


def test_dry_run_changes_nothing_and_makes_no_package(home):
    real, link, d = _double_hop(home)
    ghost, _ = _ghost(home)
    original = (os.readlink(link), os.readlink(ghost))
    _skills, fixer = _fixer(home, d)
    results = fixer.apply(dry_run=True, rules=BOTH)
    assert sorted(r.status for r in results) == [PLANNED, PLANNED]
    assert (os.readlink(link), os.readlink(ghost)) == original
    assert not (home / "bk").exists()


def test_broken_link_is_removed_and_restorable(home):
    ghost, d = _ghost(home)
    original = os.readlink(ghost)
    _skills, fixer = _fixer(home, d)
    [r] = fixer.apply(rules={"broken-symlink"})
    assert r.status == APPLIED and r.action == "remove-link"
    assert not os.path.lexists(ghost)
    assert _restore(home, fixer)["results"][0]["status"] == "restored"
    assert os.path.islink(ghost) and os.readlink(ghost) == original


def test_both_kinds_in_one_apply_make_one_package(home):
    _real, _link, d = _double_hop(home)
    ghost, _ = _ghost(home)
    _skills, fixer = _fixer(home, d)
    results = fixer.apply(rules=BOTH)
    assert sorted(r.status for r in results) == [APPLIED, APPLIED]
    assert len(list((home / "bk").glob("*.zip"))) == 1
    assert len(bk.verify_backup(fixer.backup_dir)["entries"]) == 2
    assert not os.path.lexists(ghost)


def test_default_rules_do_not_touch_links(home):
    real, link, d = _double_hop(home)
    ghost, _ = _ghost(home)
    original = (os.readlink(link), os.readlink(ghost))
    _skills, fixer = _fixer(home, d)
    assert fixer.apply() == []
    assert (os.readlink(link), os.readlink(ghost)) == original


def test_link_already_single_hop_is_skipped(home):
    real, link, d = _double_hop(home)
    _skills, fixer = _fixer(home, d)
    link.unlink()
    link.symlink_to(real)  # 扫描之后被人改成了单跳
    [r] = fixer.apply(rules={"double-hop-symlink"})
    assert r.status == SKIPPED
    assert not (home / "bk").exists()


def test_broken_link_that_came_back_is_skipped(home):
    ghost, d = _ghost(home)
    _skills, fixer = _fixer(home, d)
    (home / "nowhere").mkdir()  # 目标又出现了
    [r] = fixer.apply(rules={"broken-symlink"})
    assert r.status == SKIPPED
    assert os.path.islink(ghost)


def test_protected_scope_is_skipped(home):
    ghost, d = _ghost(home)
    skills, fixer = _fixer(home, d)
    skills[0].scope = "plugin"
    [r] = fixer.apply(rules={"broken-symlink"})
    assert r.status == SKIPPED and "受保护" in r.detail
    assert os.path.islink(ghost)


def test_backup_failure_leaves_links_untouched(home, monkeypatch):
    real, link, d = _double_hop(home)
    ghost, _ = _ghost(home)
    original = (os.readlink(link), os.readlink(ghost))

    def boom(*args, **kwargs):
        raise bk.BackupError("磁盘已满")

    monkeypatch.setattr(bk, "create_backup", boom)
    _skills, fixer = _fixer(home, d)
    results = fixer.apply(rules=BOTH)
    assert [r.status for r in results] == [FAILED, FAILED]
    assert (os.readlink(link), os.readlink(ghost)) == original


def test_unknown_rule_is_rejected(home):
    ghost, d = _ghost(home)
    _skills, fixer = _fixer(home, d)
    with pytest.raises(ValueError):
        fixer.apply(rules={"nope"})


@pytest.mark.parametrize("bad", ["broken-symlink", [], [1], ["nope"]])
def test_api_rejects_bad_rules(bad):
    with pytest.raises(ApiError) as e:
        run_fix({"rules": bad})
    assert e.value.status == 400


def test_api_removes_broken_link_only_when_asked(home):
    ghost, d = _ghost(home)
    payload = {"sources": {"test": str(d)}, "use_defaults": False, "dry_run": False}
    run_fix(payload)
    assert os.path.islink(ghost)
    res = run_fix({**payload, "rules": ["broken-symlink"]})
    assert res["results"][0]["action"] == "remove-link" and res["results"][0]["applied"]
    assert res["backup_dir"].endswith(".zip")
    assert not os.path.lexists(ghost)


def test_real_dir_inside_app_bundle_is_not_relinked(home):
    """真身在 .app 包内（带版本号）时不改指向，避免应用升级后断链。"""
    real = home / "Foo.app" / "Contents" / "Resources" / "foo"
    real.mkdir(parents=True)
    (real / "SKILL.md").write_text(BASIC, encoding="utf-8")
    stable = home / "stable"
    stable.symlink_to(real)
    d = home / "skills"
    d.mkdir()
    (d / "foo").symlink_to(stable)
    original = os.readlink(d / "foo")
    _skills, fixer = _fixer(home, d)
    [r] = fixer.apply(rules={"double-hop-symlink"})
    assert r.status == SKIPPED and "应用包内" in r.detail
    assert os.readlink(d / "foo") == original
    assert not (home / "bk").exists()
