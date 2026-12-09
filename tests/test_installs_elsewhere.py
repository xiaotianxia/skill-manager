"""全部技能「另有 N 个在其他分组」：软链和同内容副本都要记下所在来源。"""
from __future__ import annotations

import os

from skillmanager.installs import elsewhere, merge_installs
from skillmanager.scanner import scan_skill_dir

MD = "---\nname: x\ndescription: test skill for elsewhere\n---\nbody\n"


def _mk(d, name="x"):
    p = d / name
    p.mkdir(parents=True)
    (p / "SKILL.md").write_text(MD, encoding="utf-8")
    return p


def test_symlink_alias_keeps_its_source(tmp_path):
    real = _mk(tmp_path / "a" / "skills")
    (tmp_path / "b" / "skills").mkdir(parents=True)
    os.symlink(real, tmp_path / "b" / "skills" / "x")
    seen: dict = {}
    [s] = scan_skill_dir(tmp_path / "a" / "skills", "A", seen)
    assert scan_skill_dir(tmp_path / "b" / "skills", "B", seen) == []
    assert elsewhere(s) == [{"path": str(tmp_path / "b" / "skills" / "x"), "source": "B", "link": True}]


def test_merged_copies_and_their_links_are_listed(tmp_path):
    _mk(tmp_path / "a" / "skills")
    cb = _mk(tmp_path / "b" / "skills")
    (tmp_path / "c" / "skills").mkdir(parents=True)
    os.symlink(cb, tmp_path / "c" / "skills" / "x")
    seen: dict = {}
    skills = []
    for src in ("a", "b", "c"):
        skills += scan_skill_dir(tmp_path / src / "skills", src.upper(), seen, agent=src, scope="user")
    [rep] = merge_installs(skills)
    assert rep.source == "A"
    assert [(x["source"], x["link"]) for x in elsewhere(rep)] == [("B", False), ("C", True)]


def test_single_location_has_nothing_elsewhere(tmp_path):
    [s] = scan_skill_dir(_mk(tmp_path / "a" / "skills").parent, "A")
    assert elsewhere(s) == []
