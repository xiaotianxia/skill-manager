"""Fixer 测试：dry-run 不落盘，apply 正确补 version。"""
from __future__ import annotations

from skillmanager.fixer import Fixer
from skillmanager.models import Issue, Skill, WARN


def _skill_with_md(tmp_path, name, content):
    d = tmp_path / name
    d.mkdir()
    md = d / "SKILL.md"
    md.write_text(content, encoding="utf-8")
    return Skill(name=name, path=str(d), source="test", version=None)


def _missing_version_issue(name):
    return Issue(rule="missing-version", severity=WARN, message="缺 version", skills=[name])


def test_dry_run_does_not_write(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", "---\nname: foo\ndescription: x\n---\n")
    issues = [_missing_version_issue("foo")]
    fixer = Fixer([skill], issues)
    results = fixer.apply(version="1.0.0", dry_run=True)
    assert results[0].applied is False
    # 文件未被修改
    assert "version:" not in (tmp_path / "foo" / "SKILL.md").read_text(encoding="utf-8")


def test_apply_writes_version(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", "---\nname: foo\ndescription: x\n---\n")
    issues = [_missing_version_issue("foo")]
    fixer = Fixer([skill], issues)
    results = fixer.apply(version="1.0.0", dry_run=False)
    assert results[0].applied is True
    content = (tmp_path / "foo" / "SKILL.md").read_text(encoding="utf-8")
    assert "version: 1.0.0" in content


def test_apply_skips_existing_version(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", "---\nname: foo\nversion: 2.0.0\ndescription: x\n---\n")
    issues = [_missing_version_issue("foo")]
    fixer = Fixer([skill], issues)
    results = fixer.apply(version="1.0.0", dry_run=False)
    assert results[0].applied is False
    assert "version: 2.0.0" in (tmp_path / "foo" / "SKILL.md").read_text(encoding="utf-8")
