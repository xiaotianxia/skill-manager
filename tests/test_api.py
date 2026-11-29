"""API 测试：业务函数直接测；HTTP 层起一个真实的本地服务测鉴权/Origin/Host/输入校验。"""
from __future__ import annotations

import http.client
import json
import threading

import pytest

from skillmanager.api import ApiError, make_server, run_fix, run_scan

TOKEN = "secret-token"
GOOD_ORIGIN = "tauri://localhost"


def _make_skill_dir(tmp_path, with_version=False):
    skill_dir = tmp_path / "skills"
    (skill_dir / "foo").mkdir(parents=True)
    fm = "---\nname: foo\n" + ("version: 1.0.0\n" if with_version else "") + "description: does something useful here\n---\n"
    (skill_dir / "foo" / "SKILL.md").write_text(fm, encoding="utf-8")
    return skill_dir


# ---------- 业务函数 ----------

def test_run_scan_returns_structure(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)
    result = run_scan({"sources": {"test": str(skill_dir)}, "use_defaults": False})
    assert result["total"] == 1
    assert result["skills"][0]["name"] == "foo"
    assert result["skills"][0]["id"] == "test:foo"
    assert "issue_count" in result


def test_run_scan_includes_missing_version(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)
    result = run_scan({"sources": {"test": str(skill_dir)}, "use_defaults": False})
    rules = {i["rule"] for i in result["issues"]}
    assert "missing-version" in rules
    issue = [i for i in result["issues"] if i["rule"] == "missing-version"][0]
    assert issue["skills"] == ["foo"] and issue["skill_ids"] == ["test:foo"]  # 旧字段保留 + 新增精确引用


def test_run_scan_custom_sources_append_to_defaults(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude" / "skills" / "bar").mkdir(parents=True)
    (home / ".claude" / "skills" / "bar" / "SKILL.md").write_text("---\nname: bar\n---\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    skill_dir = _make_skill_dir(tmp_path)
    appended = run_scan({"sources": {"test": str(skill_dir)}})
    only_custom = run_scan({"sources": {"test": str(skill_dir)}, "use_defaults": False})
    assert appended["total"] == 2 and only_custom["total"] == 1


def test_run_fix_dry_run_no_write(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)
    result = run_fix({"sources": {"test": str(skill_dir)}, "use_defaults": False, "dry_run": True, "version": "1.0.0"})
    assert result["dry_run"] is True
    assert result["results"][0]["applied"] is False
    assert result["results"][0]["status"] == "planned"
    assert "version:" not in (skill_dir / "foo" / "SKILL.md").read_text(encoding="utf-8")


def test_run_fix_defaults_to_dry_run(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)
    result = run_fix({"sources": {"test": str(skill_dir)}, "use_defaults": False})
    assert result["dry_run"] is True
    assert "version:" not in (skill_dir / "foo" / "SKILL.md").read_text(encoding="utf-8")


def test_run_fix_applies_with_backup(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)
    result = run_fix({"sources": {"test": str(skill_dir)}, "use_defaults": False, "dry_run": False, "version": "1.0.0"})
    assert result["results"][0]["status"] == "applied" and result["backup_dir"]
    assert "version: 1.0.0" in (skill_dir / "foo" / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("payload", [
    {"dry_run": "false"},          # 字符串不是布尔，不能当成 truthy/falsy 蒙混
    {"version": "1.0\nevil: x"},
    {"dup_threshold": "abc"},
    {"dup_threshold": 5},
    {"sources": ["/tmp"]},
])
def test_invalid_payload_raises_400(payload):
    with pytest.raises(ApiError) as e:
        run_fix({**payload, "use_defaults": False})
    assert e.value.status == 400


# ---------- HTTP 层 ----------

@pytest.fixture
def server(tmp_path):
    srv = make_server(0, token=TOKEN, allowed_roots=[str(tmp_path)])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _req(srv, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    h = dict(headers or {})
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    raw = r.read()
    conn.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, (json.loads(raw) if raw else None)


AUTH = {"X-SkillManager-Token": TOKEN}


def test_health_needs_no_token(server):
    status, _h, data = _req(server, "GET", "/api/health")
    assert status == 200 and data["ok"] is True


def test_scan_requires_token(server, tmp_path):
    body = {"sources": {"t": str(_make_skill_dir(tmp_path))}, "use_defaults": False}
    assert _req(server, "POST", "/api/scan", body)[0] == 401
    assert _req(server, "POST", "/api/scan", body, {"X-SkillManager-Token": "nope"})[0] == 401
    status, _h, data = _req(server, "POST", "/api/scan", body, AUTH)
    assert status == 200 and data["total"] == 1


def test_fix_requires_token_and_does_not_write_without_it(server, tmp_path):
    skill_dir = _make_skill_dir(tmp_path)
    body = {"sources": {"t": str(skill_dir)}, "use_defaults": False, "dry_run": False}
    assert _req(server, "POST", "/api/fix", body)[0] == 401
    assert "version:" not in (skill_dir / "foo" / "SKILL.md").read_text(encoding="utf-8")
    status, _h, data = _req(server, "POST", "/api/fix", body, AUTH)
    assert status == 200 and data["results"][0]["status"] == "applied"


def test_foreign_origin_rejected_even_with_token(server):
    status, h, _d = _req(server, "POST", "/api/scan", {}, {**AUTH, "Origin": "https://evil.example"})
    assert status == 403
    assert "access-control-allow-origin" not in h


def test_allowed_origin_gets_scoped_cors(server, tmp_path):
    body = {"sources": {"t": str(_make_skill_dir(tmp_path))}, "use_defaults": False}
    status, h, _d = _req(server, "POST", "/api/scan", body, {**AUTH, "Origin": GOOD_ORIGIN})
    assert status == 200
    assert h["access-control-allow-origin"] == GOOD_ORIGIN  # 回显具体 origin，而不是 *


def test_preflight(server):
    status, h, _d = _req(server, "OPTIONS", "/api/scan", headers={"Origin": GOOD_ORIGIN})
    assert status == 204
    assert "x-skillmanager-token" in h["access-control-allow-headers"].lower()
    assert _req(server, "OPTIONS", "/api/scan", headers={"Origin": "https://evil.example"})[0] == 403


def test_bad_host_header_rejected(server):
    assert _req(server, "GET", "/api/health", headers={"Host": "evil.example"})[0] == 403
    assert _req(server, "POST", "/api/scan", {}, {**AUTH, "Host": "evil.example"})[0] == 403


def test_sources_outside_allowed_roots_rejected(server):
    status, _h, data = _req(server, "POST", "/api/scan", {"sources": {"x": "/etc"}, "use_defaults": False}, AUTH)
    assert status == 403


def test_bad_inputs_return_4xx(server):
    assert _req(server, "POST", "/api/scan", b"{not json", AUTH)[0] == 400
    assert _req(server, "POST", "/api/scan", b"[1,2]", AUTH)[0] == 400
    assert _req(server, "POST", "/api/scan", {"dup_threshold": "abc", "use_defaults": False}, AUTH)[0] == 400
    assert _req(server, "POST", "/api/fix", {"dry_run": "false", "use_defaults": False}, AUTH)[0] == 400
    assert _req(server, "POST", "/api/nope", {}, AUTH)[0] == 404


def test_oversized_body_rejected(server):
    server.max_body = 100
    status, _h, _d = _req(server, "POST", "/api/scan", b"{" + b" " * 200 + b"}", AUTH)
    assert status == 413


# ---------- summary / meta / skill_ids ----------

def test_run_scan_includes_summary(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)
    result = run_scan({"sources": {"test": str(skill_dir)}, "use_defaults": False})
    s = result["summary"]
    assert s["health"]["verdict"] in {"good", "attention", "critical", "healthy"}
    assert s["fixable_count"] == 1
    assert s["by_rule"][0]["rule"] == "missing-version"


def test_run_fix_returns_counts_and_outcome(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)
    preview = run_fix({"sources": {"t": str(skill_dir)}, "use_defaults": False})
    assert preview["outcome"] == "preview_ready" and preview["counts"]["planned"] == 1
    applied = run_fix({"sources": {"t": str(skill_dir)}, "use_defaults": False, "dry_run": False})
    assert applied["outcome"] == "applied" and applied["counts"]["applied"] == 1
    again = run_fix({"sources": {"t": str(skill_dir)}, "use_defaults": False, "dry_run": False})
    assert again["outcome"] == "nothing_to_fix"


def test_run_fix_skill_ids_filter(tmp_path):
    skill_dir = tmp_path / "skills"
    for n in ("foo", "bar"):
        (skill_dir / n).mkdir(parents=True)
        (skill_dir / n / "SKILL.md").write_text(f"---\nname: {n}\ndescription: does something useful here\n---\n", encoding="utf-8")
    base = {"sources": {"t": str(skill_dir)}, "use_defaults": False, "dry_run": False}
    result = run_fix({**base, "skill_ids": ["t:foo"]})
    assert [r["skill_id"] for r in result["results"]] == ["t:foo"]
    assert "version:" in (skill_dir / "foo" / "SKILL.md").read_text(encoding="utf-8")
    assert "version:" not in (skill_dir / "bar" / "SKILL.md").read_text(encoding="utf-8")
    assert run_fix({**base, "skill_ids": []})["results"] == []  # 空数组 = 什么都不修，而不是全修


@pytest.mark.parametrize("bad", ["t:foo", [1], {"a": 1}])
def test_run_fix_rejects_bad_skill_ids(bad):
    with pytest.raises(ApiError) as e:
        run_fix({"use_defaults": False, "skill_ids": bad})
    assert e.value.status == 400


def test_meta_endpoint_needs_no_token_but_checks_host(server):
    status, _h, data = _req(server, "GET", "/api/meta")
    assert status == 200 and "missing-version" in data["rules"] and "attention" in data["verdicts"]
    assert _req(server, "GET", "/api/meta", headers={"Host": "evil.example"})[0] == 403
