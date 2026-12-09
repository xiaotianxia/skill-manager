"""待处理里点命中行：解析 skill 目录里的文件（不许跳出目录），用编辑器打开并定位到行。"""
from __future__ import annotations

import os

import pytest

from skillmanager import api
from skillmanager.api import ApiError, editor_command, resolve_skill_file
from skillmanager.models import Skill


@pytest.fixture
def skill_dir(tmp_path):
    d = tmp_path / "pkg"
    (d / "scripts").mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: pkg\n---\n", encoding="utf-8")
    (d / "scripts" / "run.sh").write_text("echo hi\n", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    return d


def test_resolve_inside_skill(skill_dir):
    assert resolve_skill_file(str(skill_dir), "scripts/run.sh") == os.path.realpath(skill_dir / "scripts" / "run.sh")


@pytest.mark.parametrize("rel", ["../secret.txt", "/etc/hosts", "", None, "scripts/../../secret.txt"])
def test_resolve_rejects_escape(skill_dir, rel):
    with pytest.raises(ApiError):
        resolve_skill_file(str(skill_dir), rel)


def test_resolve_rejects_symlink_out(skill_dir):
    os.symlink(skill_dir.parent / "secret.txt", skill_dir / "link.txt")
    with pytest.raises(ApiError):
        resolve_skill_file(str(skill_dir), "link.txt")


def test_editor_command_styles():
    assert editor_command("/a/b.md", 7, ("code", "/bin/code", "goto")) == ["/bin/code", "-g", "/a/b.md:7"]
    assert editor_command("/a/b.md", 7, ("subl", "/bin/subl", "colon")) == ["/bin/subl", "/a/b.md:7"]


def test_run_open_file_launches_editor(skill_dir, monkeypatch):
    s = Skill(name="pkg", path=str(skill_dir), source="t")
    monkeypatch.setattr(api, "_analyze", lambda payload: ([s], []))
    monkeypatch.setattr(api, "_find_editor", lambda: ("code", "/bin/code", "goto"))
    calls = []
    monkeypatch.setattr(api.subprocess, "Popen", lambda cmd, **kw: calls.append(cmd))
    r = api.run_open_file({"skill_id": s.id, "file": "SKILL.md", "line": 3})
    assert r["located"] and calls == [["/bin/code", "-g", os.path.realpath(skill_dir / "SKILL.md") + ":3"]]
    with pytest.raises(ApiError):
        api.run_open_file({"skill_id": s.id, "file": "SKILL.md", "line": 0})
