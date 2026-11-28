"""Engine / config 测试：目录源语义、阈值校验、受保护判定。"""
from __future__ import annotations

import pytest

from skillmanager import config
from skillmanager.engine import analyze, build_sources
from skillmanager.models import Skill


def test_build_sources_appends_custom_to_defaults(monkeypatch):
    monkeypatch.setenv("HOME", "/home/u")
    s = build_sources({"mine": "/x"})
    assert list(s) == ["claude-code", "alma-user", "mine"]


def test_build_sources_without_defaults():
    assert build_sources({"mine": "/x"}, use_defaults=False) == {"mine": "/x"}


def test_analyze_rejects_bad_threshold():
    for bad in (0, -1, 1.5):
        with pytest.raises(ValueError):
            analyze({}, bad)


def test_is_under_is_segment_based():
    assert config.is_under("/a/b/c", "/a/b")
    assert config.is_under("/a/b", "/a/b")
    assert not config.is_under("/a/b-backup/c", "/a/b")


def test_protect_reason():
    assert config.protect_reason(Skill(name="x", path="/p/x", source="bundled"))
    assert config.protect_reason(Skill(name="x", path="/Applications/A.app/Contents/x", source="alma-user"))
    assert config.protect_reason(Skill(name="x", path="/home/u/.claude/skills/x", source="claude-code")) is None
