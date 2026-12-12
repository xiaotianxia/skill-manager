"""2026-12 设计评审：内容指纹代替 version、通用「不是问题」、从没用过、规则都有归类。"""
import os
import re
from pathlib import Path

from skillmanager import api, checks, fingerprints, ignores
from skillmanager.engine import analyze
from skillmanager.models import Skill

ROOT = Path(__file__).resolve().parent.parent


def _world(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    d = tmp_path / "src" / "foo"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: foo\ndescription: short\n---\nbody\n", encoding="utf-8")
    return {"t": str(tmp_path / "src")}, d


def test_missing_version_is_info_only(tmp_path, monkeypatch):
    sources, _ = _world(tmp_path, monkeypatch)
    _, issues = analyze(sources)
    mv = [i for i in issues if i.rule == "missing-version"]
    assert mv and mv[0].severity == 3


def test_ignore_filters_until_content_changes(tmp_path, monkeypatch):
    sources, d = _world(tmp_path, monkeypatch)
    skills, issues = analyze(sources)
    issue = next(i for i in issues if i.rule == "vague-description")
    entries = {}
    assert ignores.add(entries, issue, skills, "  这是故意写短的  ")
    ignores.save(entries)
    skills, issues = analyze(sources)
    assert "vague-description" not in {i.rule for i in issues}
    act = ignores.active(skills)
    assert len(act) == 1 and act[0]["reason"] == "这是故意写短的" and act[0]["skill_ids"] == [skills[0].id]
    (d / "SKILL.md").write_text("---\nname: foo\ndescription: still short\n---\n", encoding="utf-8")
    skills, issues = analyze(sources)
    assert "vague-description" in {i.rule for i in issues}
    assert ignores.active(skills) == []


def test_ignore_via_fix_api_and_restore(tmp_path, monkeypatch):
    sources, _ = _world(tmp_path, monkeypatch)
    base = {"sources": sources, "use_defaults": False}
    scan = api.run_scan(dict(base))
    sid = scan["skills"][0]["id"]
    r = api.run_fix({**base, "dry_run": False, "skill_ids": [], "ignore": [{"rule": "vague-description", "skill_ids": [sid]}], "ignore_reason": "ok"})
    assert [x["action"] for x in r["results"] if x["applied"]] == ["ignore"]
    assert r["backup_dir"] is None
    assert "vague-description" not in {i["rule"] for i in r["scan"]["issues"]}
    assert len(r["scan"]["ignored"]) == 1
    key = r["scan"]["ignored"][0]["key"]
    assert api.run_ignores_restore({"keys": [key]})["restored"] == 1
    assert "vague-description" in {i["rule"] for i in api.run_scan(dict(base))["issues"]}


def test_fingerprint_tracks_content_not_mtime(tmp_path):
    d = tmp_path / "s"
    d.mkdir()
    f = d / "SKILL.md"
    f.write_text("a", encoding="utf-8")
    s = Skill(name="s", path=str(d))
    fingerprints.annotate([s])
    first = dict(s.fingerprint)
    assert first["hash"] and first["first_seen"]
    os.utime(f, (1, 1))
    fingerprints.annotate([s])
    assert s.fingerprint["hash"] == first["hash"]
    f.write_text("b", encoding="utf-8")
    fingerprints.annotate([s])
    assert s.fingerprint["hash"] != first["hash"] and s.fingerprint["first_seen"] == first["first_seen"]


def test_unused_only_for_tracked_agents_with_history(tmp_path):
    def sk(name, agent, usage=None):
        return Skill(name=name, path=str(tmp_path / name), agent=agent, usage=usage or {})
    used = sk("a", "claude-code", {"count": 3})
    idle = sk("b", "claude-code")
    other = sk("c", "cursor")
    assert [i.skill_ids for i in checks.check_unused([used, idle, other])] == [[idle.id]]
    assert checks.check_unused([sk("b", "claude-code")]) == []  # 整机没有调用记录不下结论


def _emitted_rules() -> set[str]:
    out = set()
    for p in (ROOT / "skillmanager").glob("*.py"):
        out |= set(re.findall(r"rule\s*=\s*['\"]([a-z][a-z-]+)['\"]", p.read_text(encoding="utf-8")))
    return out


def test_every_engine_rule_is_classified_or_explicitly_excluded():
    ts = (ROOT / "src" / "domain" / "kinds.ts").read_text(encoding="utf-8")
    block = ts.split("export const RULE_KIND", 1)[1].split("};", 1)[0]
    mapped = set(re.findall(r'^\s*"?([a-z][a-z-]+)"?\s*:', block, re.M))
    excl = ts.split("export const UNCLASSIFIED_RULES", 1)[1].split("]", 1)[0]
    excluded = set(re.findall(r'"([a-z-]+)"', excl))
    missing = _emitted_rules() - mapped - excluded
    assert not missing, f"引擎会报的规则没有归类，也不在 UNCLASSIFIED_RULES 里：{sorted(missing)}"
    assert not (mapped & excluded)
