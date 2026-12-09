"""待处理里点代码位置：解析 skill 目录里的文件（不许跳出目录），用编辑器打开并定位到行。"""
from __future__ import annotations

import os

import pytest

from skillmanager import api
from skillmanager.api import ApiError, anchor_line, editor_command, resolve_main_file, resolve_skill_file
from skillmanager.models import Skill


@pytest.fixture
def skill_dir(tmp_path):
    d = tmp_path / "pkg"
    (d / "scripts").mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: pkg\ndescription: d\n---\nbody\n", encoding="utf-8")
    (d / "scripts" / "run.sh").write_text("echo hi\n", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    return d


@pytest.fixture
def launched(skill_dir, monkeypatch):
    s = Skill(name="pkg", path=str(skill_dir), source="t")
    # 打开文件不再跑完整扫描：查表没命中时走轻量扫描 _scan_only
    monkeypatch.setattr(api, "_scan_only", lambda payload: [s])
    monkeypatch.setattr(api, "_find_editor", lambda: ("code", "/bin/code", "goto"))
    calls: list[list[str]] = []
    monkeypatch.setattr(api.subprocess, "Popen", lambda cmd, **kw: calls.append(cmd))
    return s, calls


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


def test_main_file(skill_dir, tmp_path):
    assert resolve_main_file(str(skill_dir)) == os.path.realpath(skill_dir / "SKILL.md")
    single = tmp_path / "one.md"
    single.write_text("x", encoding="utf-8")
    assert resolve_main_file(str(single)) == os.path.realpath(single)
    with pytest.raises(ApiError):
        resolve_main_file(str(skill_dir / "scripts"))


def test_anchor_line(skill_dir, tmp_path):
    f = str(skill_dir / "SKILL.md")
    assert anchor_line(f, "description") == 3
    assert anchor_line(f, "version") == 4  # 没有 version：停在 frontmatter 结束行
    plain = tmp_path / "plain.md"
    plain.write_text("no frontmatter\n", encoding="utf-8")
    assert anchor_line(str(plain), "version") == 1


def test_editor_command_styles():
    assert editor_command("/a/b.md", 7, ("code", "/bin/code", "goto")) == ["/bin/code", "-g", "/a/b.md:7"]
    assert editor_command("/a/b.md", 7, ("subl", "/bin/subl", "colon")) == ["/bin/subl", "/a/b.md:7"]


def test_run_open_file_launches_editor(skill_dir, launched):
    s, calls = launched
    r = api.run_open_file({"skill_id": s.id, "file": "SKILL.md", "line": 3})
    assert r["located"] and calls == [["/bin/code", "-g", os.path.realpath(skill_dir / "SKILL.md") + ":3"]]
    with pytest.raises(ApiError):
        api.run_open_file({"skill_id": s.id, "file": "SKILL.md", "line": 0})


def test_run_open_file_by_anchor(skill_dir, launched):
    s, calls = launched
    r = api.run_open_file({"skill_id": s.id, "anchor": "description"})
    assert r["line"] == 3 and calls[-1][-1] == os.path.realpath(skill_dir / "SKILL.md") + ":3"
    r = api.run_open_file({"skill_id": s.id, "anchor": "version"})
    assert r["line"] == 4
    with pytest.raises(ApiError):
        api.run_open_file({"skill_id": s.id, "anchor": "name"})
