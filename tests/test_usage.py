"""调用记录采集测试：从 Claude jsonl 提取 tool_use(name=Skill) 并聚合。"""
from __future__ import annotations

import json

from skillmanager import usage


def _write_jsonl(path, records):
    with open(path, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def _call(skill: str, ts: str, cwd: str = "/Users/me/foo", entrypoint: str = "sdk-ts"):
    return {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "x", "name": "Skill", "input": {"skill": skill}},
            ],
        },
        "timestamp": ts,
        "cwd": cwd,
        "entrypoint": entrypoint,
    }


def _noise():
    return {"type": "user", "message": {"role": "user", "content": "hi"}}


def test_collect_claude_aggregates(tmp_path, monkeypatch):
    # 造一个假的 ~/.claude/projects/<p>/*.jsonl
    proj = tmp_path / "proj"
    proj.mkdir(parents=True)
    _write_jsonl(
        proj / "a.jsonl",
        [
            _call("foo", "2026-12-01T10:00:00.000Z"),
            _noise(),
            _call("foo", "2026-12-02T08:00:00.000Z"),
            _call("bar", "2026-12-01T11:00:00.000Z", entrypoint="claude-desktop"),
        ],
    )

    monkeypatch.setattr(usage, "claude_projects_dir", lambda home: proj)
    out = usage.collect_claude(str(tmp_path))

    assert set(out) == {"foo", "bar"}
    assert out["foo"]["count"] == 2
    assert out["foo"]["last_at"] == "2026-12-02T08:00:00.000Z"  # 取最新
    assert out["bar"]["count"] == 1
    # 明细倒序，新的在前
    assert out["foo"]["history"][0]["at"] == "2026-12-02T08:00:00.000Z"


def test_collect_claude_ignores_non_skill(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir(parents=True)
    _write_jsonl(
        proj / "a.jsonl",
        [
            # 非 Skill 工具调用、缺 skill 名的 Skill 调用，都不该被计
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "tool_use", "id": "x", "name": "Bash", "input": {"cmd": "ls"}},
                        {"type": "tool_use", "id": "y", "name": "Skill", "input": {}},
                    ],
                },
                "timestamp": "2026-12-01T10:00:00.000Z",
            },
        ],
    )
    monkeypatch.setattr(usage, "claude_projects_dir", lambda home: proj)
    assert usage.collect_claude(str(tmp_path)) == {}


def test_history_limit(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir(parents=True)
    recs = [_call("foo", f"2026-12-01T00:{i:02d}:00.000Z") for i in range(usage.HISTORY_LIMIT + 5)]
    _write_jsonl(proj / "a.jsonl", recs)
    monkeypatch.setattr(usage, "claude_projects_dir", lambda home: proj)
    out = usage.collect_claude(str(tmp_path))
    assert out["foo"]["count"] == usage.HISTORY_LIMIT + 5
    assert len(out["foo"]["history"]) == usage.HISTORY_LIMIT
