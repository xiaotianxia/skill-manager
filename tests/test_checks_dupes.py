"""同名/重复取舍：decide_keep 的判断顺序、别名、同套件兄弟、真重复。"""
from __future__ import annotations

import os

from skillmanager.checks import check_duplicates, decide_keep, decide_keep_many, is_alias
from skillmanager.models import Skill
from skillmanager.outdated import tree_hash

DESC = "convert pdf files to text and extract content from documents"
FAKE_BASE = "0" * 40


def _mk(tmp_path, name, body="x", version=None, desc=DESC, source="claude-code"):
    d = tmp_path / source / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(body, encoding="utf-8")
    return Skill(name=name, path=str(d), source=source, description=desc, version=version)


def _touch(skill, ts):
    p = os.path.join(skill.path, "SKILL.md")
    os.utime(p, (ts, ts))


def test_identical_content_keeps_one(tmp_path):
    a = _mk(tmp_path, "foo", "same", source="s1")
    b = _mk(tmp_path, "foo", "same", source="s2")
    r = decide_keep(a, b)
    assert r["keep"] == a.id and r["drop"] == b.id and r["confidence"] == "high"


def test_builtin_is_never_decided(tmp_path):
    a = _mk(tmp_path, "foo", "a", source="s1")
    b = _mk(tmp_path, "foo", "b", source="s2")
    b.scope = "builtin"
    r = decide_keep(a, b)
    assert r["keep"] is None and r["confidence"] == "none"


def test_many_picks_newest_version(tmp_path):
    a = _mk(tmp_path, "foo", "a", version="1.0.0", source="s1")
    b = _mk(tmp_path, "foo", "b", version="1.2.0", source="s2")
    c = _mk(tmp_path, "foo", "c", version="1.1.0", source="s3")
    r = decide_keep_many([a, b, c])
    assert r["keep"] == b.id and sorted(r["drop"]) == sorted([a.id, c.id]) and r["confidence"] == "mid"


def test_many_undecidable_if_any_builtin(tmp_path):
    a = _mk(tmp_path, "foo", "a", version="1.0.0", source="s1")
    b = _mk(tmp_path, "foo", "b", version="1.2.0", source="s2")
    c = _mk(tmp_path, "foo", "c", version="1.1.0", source="s3")
    c.scope = "builtin"
    r = decide_keep_many([a, b, c])
    assert r["keep"] is None and r["confidence"] == "none"


def test_locally_modified_beats_newer_version(tmp_path):
    a = _mk(tmp_path, "foo", "orig", version="2.0.0", source="s1")
    a.origin = {"kind": "lock", "hash": tree_hash(a.path)}   # 和安装记录一致 = 没改过
    b = _mk(tmp_path, "foo", "mine", version="1.0.0", source="s2")
    b.origin = {"kind": "lock", "hash": FAKE_BASE}           # 对不上安装记录 = 被改过
    r = decide_keep(a, b)
    assert r["keep"] == b.id and r["drop"] == a.id and r["confidence"] == "mid"
    assert "改动" in r["reason"]


def test_both_modified_falls_through_to_version(tmp_path):
    a = _mk(tmp_path, "foo", "a", version="2.0.0", source="s1")
    b = _mk(tmp_path, "foo", "b", version="1.0.0", source="s2")
    a.origin = {"kind": "lock", "hash": FAKE_BASE}
    b.origin = {"kind": "lock", "hash": FAKE_BASE}
    r = decide_keep(a, b)
    assert r["keep"] == a.id and "版本" in r["reason"]


def test_only_one_has_install_record_does_not_decide_by_modification(tmp_path):
    a = _mk(tmp_path, "foo", "a", version="1.0.0", source="s1")
    b = _mk(tmp_path, "foo", "b", version="2.0.0", source="s2")
    a.origin = {"kind": "lock", "hash": FAKE_BASE}   # b 没有记录，没法比较，不能凭 a 被改就留 a
    r = decide_keep(a, b)
    assert r["keep"] == b.id


def test_newer_version_wins(tmp_path):
    a = _mk(tmp_path, "foo", "a", version="1.2.0", source="s1")
    b = _mk(tmp_path, "foo", "b", version="1.10.0", source="s2")
    r = decide_keep(a, b)
    assert r["keep"] == b.id and r["confidence"] == "mid"


def test_mtime_fallback_is_low_confidence(tmp_path):
    a = _mk(tmp_path, "foo", "a", source="s1")
    b = _mk(tmp_path, "foo", "b", source="s2")
    _touch(a, 1_000_000)
    _touch(b, 2_000_000)
    r = decide_keep(a, b)
    assert r["keep"] == b.id and r["confidence"] == "low"


def test_no_basis_only_lists_differences(tmp_path):
    a = _mk(tmp_path, "foo", "a", source="s1")
    b = _mk(tmp_path, "foo", "b", source="s2")
    _touch(a, 2_000_000)
    _touch(b, 2_000_000)
    r = decide_keep(a, b)
    assert r["keep"] is None and r["drop"] is None and r["confidence"] == "none"


def test_is_alias_needs_name_and_hint():
    a = Skill(name="old", path="/x/old", description="Compatibility entry -> new, forwards to new")
    b = Skill(name="new", path="/x/new", description="does the real work")
    assert is_alias(a, b)
    assert not is_alias(b, a)
    c = Skill(name="other", path="/x/other", description="mentions new in passing, nothing else")
    assert not is_alias(c, b)


def test_sibling_suite_only_suggests_rewriting_descriptions(tmp_path):
    a = _mk(tmp_path, "lark-minutes", "a")
    b = _mk(tmp_path, "lark-note", "b")
    issues = check_duplicates([a, b], 0.82)
    assert [i.rule for i in issues] == ["sibling-overlap"]
    assert issues[0].data["class"] == "sibling"
    assert "keep" not in issues[0].data   # 兄弟不取舍


def test_real_duplicate_carries_keep_suggestion(tmp_path):
    a = _mk(tmp_path, "alpha", "same")
    b = _mk(tmp_path, "beta", "same")
    issues = check_duplicates([a, b], 0.82)
    assert [i.rule for i in issues] == ["duplicate-description"]
    d = issues[0].data
    assert d["class"] == "real" and d["keep"] and d["confidence"] == "high"


def test_alias_is_not_reported_as_duplicate(tmp_path):
    desc = "alias of beta: " + DESC
    a = _mk(tmp_path, "alpha", "a", desc=desc)
    b = _mk(tmp_path, "beta", "b", desc=desc)
    assert check_duplicates([a, b], 0.82) == []


def test_different_agent_or_scope_is_not_duplicate(tmp_path):
    a = _mk(tmp_path, "alpha", "a")
    b = _mk(tmp_path, "beta", "b")
    a.agent, b.agent = "claude-code", "alma"
    assert check_duplicates([a, b], 0.82) == []
