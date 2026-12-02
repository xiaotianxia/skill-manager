"""Fixer 测试：dry-run 不落盘、安全约束、备份、原子写入、不误伤文件。"""
from __future__ import annotations

import os
import stat

import pytest

from skillmanager.fixer import APPLIED, FAILED, PLANNED, SKIPPED, Fixer, validate_version
from skillmanager.models import Issue, Skill, WARN
from skillmanager.scanner import parse_frontmatter

BASIC = "---\nname: foo\ndescription: x\n---\n"


def _skill_with_md(tmp_path, name, content, source="test", parent=None):
    base = (tmp_path / parent) if parent else tmp_path
    d = base / name
    d.mkdir(parents=True)
    md = d / "SKILL.md"
    md.write_bytes(content.encode("utf-8"))
    return Skill(name=name, path=str(d), source=source, version=None)


def _missing_version_issue(name, skill=None):
    return Issue(
        rule="missing-version", severity=WARN, message="缺 version",
        skills=[name], skill_ids=[skill.id] if skill else [],
    )


def _read(tmp_path, *parts):
    return (tmp_path.joinpath(*parts) / "SKILL.md").read_bytes().decode("utf-8")


def _fixer(skill, tmp_path, name="foo"):
    return Fixer([skill], [_missing_version_issue(name, skill)], backup_dir=tmp_path / "bk")


def test_dry_run_does_not_write(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", BASIC)
    results = _fixer(skill, tmp_path).apply(version="1.0.0", dry_run=True)
    assert results[0].status == PLANNED and results[0].applied is False
    assert "version:" not in _read(tmp_path, "foo")
    assert not (tmp_path / "bk").exists()  # dry-run 连备份目录都不建


def test_apply_writes_version(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", BASIC)
    results = _fixer(skill, tmp_path).apply(version="1.0.0", dry_run=False)
    assert results[0].status == APPLIED and results[0].applied is True
    content = _read(tmp_path, "foo")
    assert "version: 1.0.0" in content
    fm, _b, err = parse_frontmatter(content)
    assert err is None and fm["name"] == "foo" and str(fm["version"]) == "1.0.0"


def test_apply_skips_existing_version(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", "---\nname: foo\nversion: 2.0.0\ndescription: x\n---\n")
    results = _fixer(skill, tmp_path).apply(version="1.0.0", dry_run=False)
    assert results[0].status == SKIPPED and results[0].applied is False
    assert "version: 2.0.0" in _read(tmp_path, "foo")


def test_skips_empty_version_key(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", "---\nname: foo\nversion:\n---\n")
    before = _read(tmp_path, "foo")
    results = _fixer(skill, tmp_path).apply(version="1.0.0")
    assert results[0].status == SKIPPED
    assert _read(tmp_path, "foo") == before  # 不会产生重复的 version 键


def test_no_frontmatter_but_hr_in_body_is_untouched(tmp_path):
    content = "# Foo\n\nintro\n---\nmore text\n"
    skill = _skill_with_md(tmp_path, "foo", content)
    results = _fixer(skill, tmp_path).apply(version="1.0.0")
    assert results[0].status == SKIPPED
    assert _read(tmp_path, "foo") == content  # 旧实现会把 version 插进正文


def test_version_inside_code_block_does_not_block_fix(tmp_path):
    content = "---\nname: foo\ndescription: x\n---\n\n```yaml\nversion: 9\n```\n"
    skill = _skill_with_md(tmp_path, "foo", content)
    results = _fixer(skill, tmp_path).apply(version="1.0.0")
    assert results[0].status == APPLIED
    new = _read(tmp_path, "foo")
    fm, body, _ = parse_frontmatter(new)
    assert str(fm["version"]) == "1.0.0"
    assert body == "\n```yaml\nversion: 9\n```\n"  # 正文原样保留


def test_unterminated_or_broken_frontmatter_is_skipped(tmp_path):
    for i, content in enumerate(["---\nname: foo\nno closing\n", "---\nname: [oops\n---\n"]):
        skill = _skill_with_md(tmp_path, f"s{i}", content)
        r = Fixer([skill], [_missing_version_issue(skill.name, skill)], backup_dir=tmp_path / "bk").apply()
        assert r[0].status == SKIPPED
        assert _read(tmp_path, f"s{i}") == content


def test_crlf_and_bom_preserved(tmp_path):
    content = "\ufeff---\r\nname: foo\r\ndescription: x\r\n---\r\nbody\r\n"
    skill = _skill_with_md(tmp_path, "foo", content)
    assert _fixer(skill, tmp_path).apply(version="1.0.0")[0].status == APPLIED
    data = (tmp_path / "foo" / "SKILL.md").read_bytes()
    assert data.startswith(b"\xef\xbb\xbf---\r\n")
    assert b"version: 1.0.0\r\n" in data
    assert b"\n" not in data.replace(b"\r\n", b"")  # 没有混入裸 LF


def test_file_mode_preserved_and_no_temp_left(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", BASIC)
    md = tmp_path / "foo" / "SKILL.md"
    os.chmod(md, 0o640)
    _fixer(skill, tmp_path).apply(version="1.0.0")
    assert stat.S_IMODE(os.stat(md).st_mode) == 0o640
    assert [p.name for p in (tmp_path / "foo").iterdir()] == ["SKILL.md"]


def test_backup_contains_original(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", BASIC)
    fixer = _fixer(skill, tmp_path)
    fixer.apply(version="1.0.0")
    import zipfile
    zips = list((tmp_path / "bk").glob("*.zip"))
    assert len(zips) == 1
    with zipfile.ZipFile(zips[0]) as zf:
        assert zf.read("payload/0/data").decode("utf-8") == BASIC


def test_bundled_source_is_protected(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", BASIC, source="bundled")
    results = _fixer(skill, tmp_path).apply(version="1.0.0")
    assert results[0].status == SKIPPED and "受保护" in results[0].detail
    assert _read(tmp_path, "foo") == BASIC


def test_inside_app_bundle_is_protected(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", BASIC, source="alma-user", parent="Some.app/Contents/skills")
    results = _fixer(skill, tmp_path).apply(version="1.0.0")
    assert results[0].status == SKIPPED
    assert _read(tmp_path, "Some.app/Contents/skills", "foo") == BASIC


def test_symlinked_skill_md_edits_real_file(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", BASIC)
    real = tmp_path / "foo" / "REAL.md"
    (tmp_path / "foo" / "SKILL.md").rename(real)
    (tmp_path / "foo" / "SKILL.md").symlink_to(real)
    assert _fixer(skill, tmp_path).apply(version="1.0.0")[0].status == APPLIED
    assert (tmp_path / "foo" / "SKILL.md").is_symlink()  # 软链还在，没被替换成普通文件
    assert "version: 1.0.0" in real.read_text(encoding="utf-8")


def test_same_name_targets_resolved_by_id(tmp_path):
    a = _skill_with_md(tmp_path, "foo", BASIC, source="s1", parent="s1")
    b = _skill_with_md(tmp_path, "foo", "---\nname: foo\nversion: 3.0.0\n---\n", source="s2", parent="s2")
    fixer = Fixer([a, b], [_missing_version_issue("foo", a)], backup_dir=tmp_path / "bk")
    results = fixer.apply(version="1.0.0")
    assert [r.status for r in results] == [APPLIED]
    assert "version: 1.0.0" in _read(tmp_path, "s1", "foo")
    assert "version: 3.0.0" in _read(tmp_path, "s2", "foo")  # 同名的另一个没被误改


def test_ambiguous_name_without_id_is_not_guessed(tmp_path):
    a = _skill_with_md(tmp_path, "foo", BASIC, source="s1", parent="s1")
    b = _skill_with_md(tmp_path, "foo", BASIC, source="s2", parent="s2")
    fixer = Fixer([a, b], [_missing_version_issue("foo")], backup_dir=tmp_path / "bk")
    results = fixer.apply(version="1.0.0")
    assert results[0].status == SKIPPED
    assert "version:" not in _read(tmp_path, "s1", "foo")
    assert "version:" not in _read(tmp_path, "s2", "foo")


def test_missing_file_reports_failed(tmp_path):
    skill = Skill(name="ghost", path=str(tmp_path / "ghost"), source="test")
    results = Fixer([skill], [_missing_version_issue("ghost", skill)], backup_dir=tmp_path / "bk").apply()
    assert results[0].status == FAILED


def test_invalid_version_rejected(tmp_path):
    skill = _skill_with_md(tmp_path, "foo", BASIC)
    for bad in ("1.0\nevil: x", "", "abc", "1.0.0 # c"):
        with pytest.raises(ValueError):
            _fixer(skill, tmp_path).apply(version=bad)
    assert validate_version("1.2.3-rc.1+build5")
    assert _read(tmp_path, "foo") == BASIC


def test_plugin_and_runtime_scopes_are_protected():
    from skillmanager import config
    from skillmanager.models import Skill
    for scope in ('plugin', 'runtime', 'builtin'):
        s = Skill(name='x', path='/tmp/x', source='s', scope=scope)
        assert config.protect_reason(s), scope
    assert config.protect_reason(Skill(name='x', path='/tmp/x', source='s', scope='user')) is None
