"""API 测试：直接测 run_scan / run_fix 函数（不启 HTTP 服务）。"""
from __future__ import annotations

import json

from skillmanager.api import run_fix, run_scan


def test_run_scan_returns_structure(tmp_path, monkeypatch):
    # 造一个假的 skill 目录
    skill_dir = tmp_path / "skills"
    skill_dir.mkdir()
    (skill_dir / "foo").mkdir()
    (skill_dir / "foo" / "SKILL.md").write_text(
        "---\nname: foo\ndescription: does something useful here\n---\n",
        encoding="utf-8",
    )
    result = run_scan({"sources": {"test": str(skill_dir)}})
    assert result["total"] == 1
    assert result["skills"][0]["name"] == "foo"
    assert "issue_count" in result


def test_run_scan_includes_missing_version(tmp_path):
    skill_dir = tmp_path / "skills"
    skill_dir.mkdir()
    (skill_dir / "foo").mkdir()
    (skill_dir / "foo" / "SKILL.md").write_text(
        "---\nname: foo\ndescription: does something useful here\n---\n",
        encoding="utf-8",
    )
    result = run_scan({"sources": {"test": str(skill_dir)}})
    rules = {i["rule"] for i in result["issues"]}
    assert "missing-version" in rules


def test_run_fix_dry_run_no_write(tmp_path):
    skill_dir = tmp_path / "skills"
    skill_dir.mkdir()
    (skill_dir / "foo").mkdir()
    (skill_dir / "foo" / "SKILL.md").write_text(
        "---\nname: foo\ndescription: does something useful here\n---\n",
        encoding="utf-8",
    )
    result = run_fix({"sources": {"test": str(skill_dir)}, "dry_run": True, "version": "1.0.0"})
    assert result["dry_run"] is True
    assert result["results"][0]["applied"] is False
    # 文件没被改
    assert "version:" not in (skill_dir / "foo" / "SKILL.md").read_text(encoding="utf-8")
