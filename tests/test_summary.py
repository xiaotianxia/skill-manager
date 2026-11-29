"""summary / catalog 测试：健康分与结论枚举、可修复数、规则目录覆盖、修复结论。"""
from __future__ import annotations

import re
from pathlib import Path

from skillmanager.catalog import FIX_OUTCOMES, RULES, VERDICTS, build_meta
from skillmanager.models import CRITICAL, INFO, WARN, Issue, Skill
from skillmanager.summary import build_summary, fix_outcome


def _sk(name: str, source: str = "user") -> Skill:
    return Skill(name=name, path=f"/tmp/{source}/{name}", source=source)


def _issue(rule: str, severity: int, *skills: Skill) -> Issue:
    return Issue(rule=rule, severity=severity, message=rule, skills=[s.name for s in skills],
                 skill_ids=[s.id for s in skills])


def test_empty_and_healthy():
    s = build_summary([], [])
    assert s["health"] == {"score": 100, "verdict": "empty"}
    s = build_summary([_sk("a"), _sk("b")], [])
    assert s["health"] == {"score": 100, "verdict": "healthy"}
    assert s["fixable_count"] == 0 and s["by_rule"] == []


def test_verdict_thresholds():
    a, b, c, d = (_sk(n) for n in "abcd")
    # 只有一个 info：分数高，good
    good = build_summary([a, b, c, d], [_issue("vague-description", INFO, a)])
    assert good["health"]["verdict"] == "good"
    # 全是 critical：0 分，critical
    bad = build_summary([a, b], [_issue("same-name", CRITICAL, a, b)])
    assert bad["health"] == {"score": 0, "verdict": "critical"}
    # 分数高但存在 critical 级问题：不能报 good
    many = [_sk(f"s{i}") for i in range(20)]
    s = build_summary(many, [_issue("same-name", CRITICAL, many[0])])
    assert s["health"]["score"] >= 90 and s["health"]["verdict"] == "attention"


def test_score_uses_ids_not_names():
    # 同名的两个 skill 只有一个有问题：按 id 计，不能连带另一个
    x1, x2 = _sk("x", "one"), _sk("x", "two")
    s = build_summary([x1, x2], [_issue("missing-description", CRITICAL, x1)])
    assert s["health"]["score"] == 50


def test_fixable_excludes_protected_and_manual_rules():
    user, bundled = _sk("u"), _sk("b", "bundled")
    issues = [
        _issue("missing-version", WARN, user),
        _issue("missing-version", WARN, bundled),
        _issue("vague-description", INFO, user),
    ]
    s = build_summary([user, bundled], issues)
    assert s["fixable_count"] == 1
    mv = next(r for r in s["by_rule"] if r["rule"] == "missing-version")
    assert mv["count"] == 2 and mv["skill_count"] == 2 and mv["fixable_skill_count"] == 1
    vd = next(r for r in s["by_rule"] if r["rule"] == "vague-description")
    assert vd["fixable_skill_count"] == 0


def test_by_rule_sorted_by_severity_then_count():
    a, b = _sk("a"), _sk("b")
    issues = [_issue("missing-version", WARN, a), _issue("missing-version", WARN, b), _issue("same-name", CRITICAL, a, b)]
    rules = [r["rule"] for r in build_summary([a, b], issues)["by_rule"]]
    assert rules == ["same-name", "missing-version"]


def test_every_analyzer_rule_has_catalog_entry():
    """新增规则忘了登记文案，页面就会退回到原始 code——用这条测试拦住。"""
    src = (Path(__file__).resolve().parent.parent / "skillmanager" / "analyzer.py").read_text(encoding="utf-8")
    emitted = set(re.findall(r'rule="([a-z\-]+)"', src))
    assert emitted, "没解析到任何规则"
    assert emitted <= set(RULES), f"catalog 缺少：{emitted - set(RULES)}"


def test_verdicts_and_outcomes_complete():
    from skillmanager.summary import fix_outcome as fo
    # summary 可能返回的 verdict 都得有文案
    assert {"empty", "healthy", "good", "attention", "critical"} <= set(VERDICTS)
    for v in VERDICTS.values():
        assert v["tone"] in {"good", "warn", "bad", "neutral"} and v["label"] and v["headline"]
    zero = {"applied": 0, "planned": 0, "skipped": 0, "failed": 0}
    produced = {
        fo({**zero, "planned": 1}, True), fo(zero, True),
        fo({**zero, "applied": 1}, False), fo({**zero, "failed": 1}, False),
        fo({**zero, "applied": 1, "failed": 1}, False), fo(zero, False),
    }
    assert produced <= set(FIX_OUTCOMES) and len(produced) == 5


def test_fix_outcome_semantics():
    zero = {"applied": 0, "planned": 0, "skipped": 0, "failed": 0}
    assert fix_outcome({**zero, "planned": 2}, dry_run=True) == "preview_ready"
    assert fix_outcome({**zero, "skipped": 2}, dry_run=True) == "nothing_to_fix"
    assert fix_outcome({**zero, "applied": 1, "failed": 1}, dry_run=False) == "partial"


def test_meta_is_json_serialisable_and_has_defaults():
    import json
    m = build_meta()
    json.dumps(m, ensure_ascii=False)
    assert m["defaults"]["fix_version"] and m["rules"] and m["verdicts"]
