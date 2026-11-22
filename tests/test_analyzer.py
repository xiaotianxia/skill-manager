"""Analyzer 测试：各诊断规则。"""
from __future__ import annotations

from skillmanager.analyzer import Analyzer
from skillmanager.models import Skill


def _skill(name, desc="", version=None, deps=None, path="/home/user/.claude/skills/"):
    return Skill(
        name=name,
        path=f"{path}{name}",
        source="claude-code",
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


def test_same_name():
    skills = [
        _skill("foo", path="/home/user/.claude/skills/"),
        _skill("foo", path="/home/user/.config/alma/skills/"),
    ]
    issues = Analyzer(skills).run()
    assert "same-name" in _rules(issues)


def test_missing_version_and_description():
    skills = [_skill("bar", desc="")]
    issues = Analyzer(skills).run()
    assert "missing-version" in _rules(issues)
    assert "missing-description" in _rules(issues)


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
