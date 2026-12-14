"""调用记录详情：每条记录带上应用和会话文件；「在 Finder 中显示」只放行会话目录下的文件。"""
from __future__ import annotations

import json
import os

import pytest

from skillmanager import api, usage


def _call(skill, ts):
    return {"type": "assistant", "timestamp": ts, "cwd": "/x/p",
            "message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": skill}}]}}


def _session(tmp_path, monkeypatch):
    proj = tmp_path / "projects"
    (proj / "p").mkdir(parents=True)
    f = proj / "p" / "s.jsonl"
    f.write_text(json.dumps(_call("pdf", "2026-12-01T00:00:00Z")) + "\n", encoding="utf-8")
    monkeypatch.setattr(usage, "claude_projects_dir", lambda home: proj)
    return proj, f


def test_history_carries_agent_and_file(tmp_path, monkeypatch):
    _proj, f = _session(tmp_path, monkeypatch)
    ev = usage.collect_all(str(tmp_path))["pdf"]["history"][0]
    assert ev["agent"] == "claude-code" and ev["file"] == str(f)
    # 第二次命中按文件缓存，仍带着 file
    assert usage.collect_all(str(tmp_path))["pdf"]["history"][0]["file"] == str(f)


def test_reveal_only_allows_session_files(tmp_path, monkeypatch):
    proj, f = _session(tmp_path, monkeypatch)
    shown = []
    monkeypatch.setattr(api, "reveal_file", shown.append)
    assert api.run_reveal_usage({"file": str(f)})["revealed"] == os.path.realpath(f)
    secret = tmp_path / "secret.txt"
    secret.write_text("x", encoding="utf-8")
    link = proj / "p" / "esc.jsonl"
    os.symlink(secret, link)
    for bad, code in ((str(secret), 403), (str(link), 403), (str(proj / "p" / "gone.jsonl"), 404), ("", 400)):
        with pytest.raises(api.ApiError) as e:
            api.run_reveal_usage({"file": bad})
        assert e.value.status == code, bad
    assert shown == [os.path.realpath(f)]
