"""健康度历史：快照去重、治理原因、返回窗口、坏行容错。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from skillmanager import history
from skillmanager.api import run_scan
from skillmanager.models import CRITICAL, WARN

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=TZ)


def _skills(n):
    return [NS(id=f"s{i}") for i in range(n)]


def _issue(rule, sev, *ids):
    return NS(rule=rule, severity=sev, skill_ids=list(ids))


def _lines():
    return [json.loads(x) for x in history.path().read_text(encoding="utf-8").splitlines()]


@pytest.fixture(autouse=True)
def _reset_pending():
    history._pending = None
    yield
    history._pending = None


def test_signatures_group_skills_by_issue_combo():
    sigs = history.signatures(
        _skills(4),
        [_issue("security-risk", CRITICAL, "s0", "s1"), _issue("missing-version", WARN, "s1", "s2"), _issue("x", WARN, "ghost")],
    )
    assert sigs == [
        [[["missing-version", "warn"]], 1],
        [[["missing-version", "warn"], ["security-risk", "critical"]], 1],
        [[["security-risk", "critical"]], 1],
    ]


def test_same_day_scan_dedup_and_governance_kept():
    history.record(_skills(2), [], NOW)
    history.record(_skills(2), [], NOW + timedelta(hours=1))  # 没变化：不记
    assert len(_lines()) == 1 and _lines()[0]["at"] == NOW.isoformat(timespec="seconds")
    history.record(_skills(2), [_issue("security-risk", CRITICAL, "s0")], NOW + timedelta(hours=2))  # 同一天普通扫描：替换
    assert len(_lines()) == 1 and _lines()[0]["sigs"]
    history.mark("fix")
    history.record(_skills(3), [], NOW + timedelta(hours=3))
    assert [e["reason"] for e in _lines()] == ["scan", "fix"]
    history.record(_skills(4), [], NOW + timedelta(hours=4))  # 上一条是治理：保留它，另记一条
    assert [e["reason"] for e in _lines()] == ["scan", "fix", "scan"]


def test_window_keeps_last_entry_before_cutoff():
    for i, back in enumerate((40, 35, 10, 0)):
        out = history.record(_skills(i + 1), [], NOW - timedelta(days=back))
    assert [e["total"] for e in out] == [2, 3, 4]
    assert len(_lines()) == 4


def test_mark_ignores_unknown_reason_and_bad_lines_are_skipped():
    history.mark("nope")
    history.path().parent.mkdir(parents=True, exist_ok=True)
    history.path().write_text("not json\n{}\n", encoding="utf-8")
    out = history.record(_skills(1), [], NOW)
    assert [e["reason"] for e in out] == ["scan"]
    assert len(_lines()) == 1


def test_local_scan_has_no_history(tmp_path):
    d = tmp_path / "skills" / "foo"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: foo\ndescription: does something useful here\n---\n", encoding="utf-8")
    result = run_scan({"sources": {"test": str(tmp_path / "skills")}, "use_defaults": False})
    assert "history" not in result
    assert not history.path().exists()
