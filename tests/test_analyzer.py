"""Analyzer 测试：各诊断规则。"""
from __future__ import annotations

from skillmanager.analyzer import Analyzer
from skillmanager.models import Skill


def _skill(name, desc="", version=None, deps=None, path="/home/user/.claude/skills/", source="claude-code"):
    return Skill(
        name=name,
        path=f"{path}{name}",
        source=source,
        description=desc,
        version=version,
        dependencies=deps or [],
    )


def _rules(issues):
    return {i.rule for i in issues}


def test_duplicate_description():
    skills = [
        _skill("a", "convert pdf files to text and extract content from documents"),
        _skill("b", "convert pdf files to text and extract content from documents"),
    ]
    issues = Analyzer(skills).run()
    assert "duplicate-description" in _rules(issues)


def test_duplicate_skips_same_name_pairs():
    # 同名的由 same-name 报，不再叠加一条 duplicate-description
    desc = "convert pdf files to text and extract content from documents"
    skills = [
        _skill("foo", desc, source="claude-code"),
        _skill("foo", desc, source="alma-user"),
    ]
    rules = _rules(Analyzer(skills).run())
    assert "same-name" in rules
    assert "duplicate-description" not in rules


def test_same_name():
    skills = [
        _skill("foo", path="/home/user/.claude/skills/", source="claude-code"),
        _skill("foo", path="/home/user/.config/alma/skills/", source="alma-user"),
    ]
    issues = Analyzer(skills).run()
    assert "same-name" in _rules(issues)
    same = [i for i in issues if i.rule == "same-name"][0]
    assert same.skill_ids == ["claude-code:foo", "alma-user:foo"]  # 同名也能分清是哪两个


def test_version_conflict_replaces_same_name_when_versions_differ():
    skills = [
        _skill("foo", version="1.0.0", source="claude-code"),
        _skill("foo", version="2.0.0", source="alma-user"),
    ]
    rules = [i.rule for i in Analyzer(skills).run()]
    assert rules.count("version-conflict") == 1
    assert "same-name" not in rules  # 同一批 skill 不重复报


def test_numeric_suffix_names_are_not_version_variants():
    skills = [_skill("gpt-3", version="1"), _skill("gpt-4", version="2")]
    assert "version-conflict" not in _rules(Analyzer(skills).run())


def test_missing_version_and_description():
    skills = [_skill("bar", desc="")]
    issues = Analyzer(skills).run()
    assert "missing-version" in _rules(issues)
    assert "missing-description" in _rules(issues)


def test_version_zero_is_not_missing():
    skills = [_skill("zero", desc="x", version="0")]
    assert "missing-version" not in _rules(Analyzer(skills).run())


def test_invalid_frontmatter_reported_without_derived_noise():
    s = _skill("broken")
    s.load_error = "frontmatter YAML 解析失败"
    rules = _rules(Analyzer([s]).run())
    assert "invalid-frontmatter" in rules
    assert "missing-version" not in rules
    assert "missing-description" not in rules


def test_missing_version_on_bundled_says_readonly():
    s = _skill("b", desc="x", source="bundled", path="/Applications/Alma.app/Contents/Resources/skills/")
    issue = [i for i in Analyzer([s]).run() if i.rule == "missing-version"][0]
    assert "不会修改" in issue.suggestion


def test_missing_dependency():
    skills = [_skill("a", desc="uses b", deps=["b"])]
    issues = Analyzer(skills).run()
    assert "missing-dependency" in _rules(issues)


def test_vague_description_chinese():
    skills = [_skill("c", desc="飞书审批")]
    issues = Analyzer(skills).run()
    assert "vague-description" in _rules(issues)


def test_vague_description_english_ok():
    skills = [_skill("d", desc="This is a long enough description with many words in it")]
    issues = Analyzer(skills).run()
    assert "vague-description" not in _rules(issues)


def test_nonstandard_location_uses_path_segments(monkeypatch):
    monkeypatch.setenv("HOME", "/home/u")
    ok = _skill("ok", path="/home/u/.claude/skills/")
    backup = _skill("bak", path="/home/u/.claude/skills-backup/")
    issues = Analyzer([ok, backup]).run()
    flagged = [i.skills[0] for i in issues if i.rule == "nonstandard-location"]
    assert flagged == ["bak"]  # skills-backup 不再被当成标准目录
