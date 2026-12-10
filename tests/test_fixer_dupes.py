"""停用重复 skill：用户指定停用哪一个，先备份再移走，保留的一份必须还在，备份包自动置顶且可恢复。"""
from __future__ import annotations

import os
import shutil

import pytest

from skillmanager import backup as bk
from skillmanager.fixer import APPLIED, PLANNED, SKIPPED, Fixer
from skillmanager.models import WARN, Issue
from skillmanager.scanner import scan_skill_dir

RULES = {"duplicate-description"}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path / "data"))
    return tmp_path


def _pair(tmp_path):
    d = tmp_path / "skills"
    d.mkdir()
    for n in ("alpha", "beta"):
        p = d / n
        p.mkdir()
        (p / "SKILL.md").write_text(f"---\nname: {n}\ndescription: does the same thing\n---\n", encoding="utf-8")
    skills = scan_skill_dir(d, "test")
    ids = {s.name: s.id for s in skills}
    issue = Issue(rule="duplicate-description", severity=WARN, message="dup",
                  skills=["alpha", "beta"], skill_ids=[ids["alpha"], ids["beta"]])
    return d, ids, Fixer(skills, [issue], backup_dir=tmp_path / "bk")


def _restore(tmp_path, fixer):
    return bk.restore(fixer.backup_dir.stem, dry_run=False, root=tmp_path / "bk", roots=[str(tmp_path)])


def test_disable_one_removes_it_pins_backup_and_is_restorable(home):
    d, ids, fixer = _pair(home)
    [r] = fixer.apply(skill_ids={ids["beta"]}, rules=RULES)
    assert r.status == APPLIED and r.action == "disable-skill"
    assert not (d / "beta").exists()
    assert (d / "alpha" / "SKILL.md").is_file()
    assert bk.verify_backup(fixer.backup_dir)["op"] == "disable-skill"
    assert bk.list_backups(root=home / "bk")["backups"][0]["pinned"] is True
    assert _restore(home, fixer)["results"][0]["status"] == "restored"
    assert (d / "beta" / "SKILL.md").is_file()


def test_dry_run_changes_nothing_and_makes_no_package(home):
    d, ids, fixer = _pair(home)
    [r] = fixer.apply(dry_run=True, skill_ids={ids["alpha"]}, rules=RULES)
    assert r.status == PLANNED
    assert (d / "alpha").is_dir() and (d / "beta").is_dir()
    assert not (home / "bk").exists()


def test_without_explicit_choice_nothing_is_disabled(home):
    d, _ids, fixer = _pair(home)
    results = fixer.apply(rules=RULES)
    assert results and all(r.status == SKIPPED for r in results)
    assert (d / "alpha").is_dir() and (d / "beta").is_dir()
    assert not (home / "bk").exists()


def test_cannot_disable_both_in_one_group(home):
    d, ids, fixer = _pair(home)
    results = fixer.apply(skill_ids={ids["alpha"], ids["beta"]}, rules=RULES)
    assert all(r.status == SKIPPED for r in results)
    assert (d / "alpha").is_dir() and (d / "beta").is_dir()


def test_keeper_gone_since_scan_means_no_action(home):
    d, ids, fixer = _pair(home)
    shutil.rmtree(d / "alpha")
    [r] = fixer.apply(skill_ids={ids["beta"]}, rules=RULES)
    assert r.status == SKIPPED
    assert (d / "beta" / "SKILL.md").is_file()


def test_disabling_a_symlink_only_removes_the_link(home):
    real = home / "lib" / "beta"
    real.mkdir(parents=True)
    (real / "SKILL.md").write_text("---\nname: beta\ndescription: does the same thing\n---\n", encoding="utf-8")
    d = home / "skills"
    d.mkdir()
    (d / "beta").symlink_to(real)
    alpha = d / "alpha"
    alpha.mkdir()
    (alpha / "SKILL.md").write_text("---\nname: alpha\ndescription: does the same thing\n---\n", encoding="utf-8")
    skills = scan_skill_dir(d, "test")
    ids = {s.name: s.id for s in skills}
    issue = Issue(rule="duplicate-description", severity=WARN, message="dup",
                  skills=["alpha", "beta"], skill_ids=[ids["alpha"], ids["beta"]])
    fixer = Fixer(skills, [issue], backup_dir=home / "bk")
    [r] = fixer.apply(skill_ids={ids["beta"]}, rules=RULES)
    assert r.status == APPLIED
    assert not os.path.lexists(d / "beta")
    assert (real / "SKILL.md").is_file()  # 真身没动


@pytest.mark.parametrize("rule", ["same-name", "version-conflict"])
def test_same_name_pair_disables_chosen_one_and_keeps_other(home, rule):
    """同名冲突 / 版本冲突和功能重复走同一套停用：指定停用哪一份，另一份保留，可恢复。"""
    d = home / "skills"
    d.mkdir()
    for sub, ver in (("a", "1.0.0"), ("b", "2.0.0")):
        p = d / sub / "tool"
        p.mkdir(parents=True)
        (p / "SKILL.md").write_text(f"---\nname: tool\ndescription: x {sub}\nversion: {ver}\n---\n", encoding="utf-8")
    skills = scan_skill_dir(d / "a", "a") + scan_skill_dir(d / "b", "b")
    ia, ib = (s.id for s in skills)
    issue = Issue(rule=rule, severity=WARN, message="same", skills=["tool", "tool"], skill_ids=[ia, ib])
    fixer = Fixer(skills, [issue], backup_dir=home / "bk")
    [r] = fixer.apply(skill_ids={ib}, rules={rule})
    assert r.status == APPLIED and r.action == "disable-skill"
    assert not (d / "b" / "tool").exists()
    assert (d / "a" / "tool" / "SKILL.md").is_file()
    assert _restore(home, fixer)["results"][0]["status"] == "restored"
    assert (d / "b" / "tool" / "SKILL.md").is_file()
