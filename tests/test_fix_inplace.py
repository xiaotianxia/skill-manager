"""修复后不再全盘重扫：/api/fix 带回就地更新的扫描结果，要和真实重扫一致。"""
from types import SimpleNamespace as NS

from skillmanager.api import _after_fix, run_fix, run_scan
from skillmanager.models import WARN, Issue


def _skills_dir(tmp_path):
    d = tmp_path / "skills"
    for name in ("foo", "bar"):
        (d / name).mkdir(parents=True)
        (d / name / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: does something useful for {name} tasks here\n---\n", encoding="utf-8")
    return d


def _key(scan):
    return sorted((i["rule"], tuple(sorted(i["skill_ids"]))) for i in scan["issues"])


def test_fix_returns_scan_equal_to_rescan(tmp_path):
    payload = {"sources": {"test": str(_skills_dir(tmp_path))}, "use_defaults": False, "slim": True}
    before = run_scan(payload)
    assert any(i["rule"] == "missing-version" for i in before["issues"])
    r = run_fix({**payload, "dry_run": False, "skill_ids": ["test:foo"]})
    assert _key(r["scan"]) == _key(run_scan(payload))
    foo = next(s for s in r["scan"]["skills"] if s["id"] == "test:foo")
    assert foo["version"] == "0.1.0"


def test_dry_run_has_no_scan(tmp_path):
    payload = {"sources": {"test": str(_skills_dir(tmp_path))}, "use_defaults": False}
    assert "scan" not in run_fix({**payload, "dry_run": True})


def test_after_fix_drops_removed_skill_and_broken_pairs():
    skills = [NS(id="a", name="A"), NS(id="b", name="B"), NS(id="c", name="C")]
    issues = [
        Issue("duplicate-description", WARN, "", ["A", "B"], skill_ids=["a", "b"]),
        Issue("sibling-overlap", WARN, "", ["A", "B", "C"], skill_ids=["a", "b", "c"]),
        Issue("security-risk", WARN, "", ["B"], skill_ids=["b"]),
        Issue("double-hop-symlink", WARN, "", ["C"], skill_ids=["c"]),
    ]
    results = [NS(applied=True, action="disable-skill", skill_id="b"), NS(applied=True, action="relink", skill_id="c"),
               NS(applied=False, action="disable-skill", skill_id="a")]
    s2, i2 = _after_fix(skills, issues, results, "0.1.0")
    assert [s.id for s in s2] == ["a", "c"]
    assert [(i.rule, i.skill_ids, i.skills) for i in i2] == [("sibling-overlap", ["a", "c"], ["A", "C"])]
