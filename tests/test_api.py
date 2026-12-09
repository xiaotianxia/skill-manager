"""API 测试：业务函数直接测；HTTP 层起一个真实的本地服务测鉴权/Origin/Host/输入校验。"""
from __future__ import annotations

import http.client
import json
import threading

import pytest

from skillmanager import api as api_mod
from skillmanager.api import ApiError, make_server, run_fix, run_open, run_scan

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


# ---------- 打开目录 ----------

def _open_payload(skill_dir, **extra):
    return {"sources": {"test": str(skill_dir)}, "use_defaults": False, **extra}


def test_run_open_resolves_dir_by_skill_id(tmp_path, monkeypatch):
    skill_dir = _make_skill_dir(tmp_path)
    opened = []
    monkeypatch.setattr(api_mod, "open_folder", opened.append)
    skills = run_scan(_open_payload(skill_dir))["skills"]
    result = run_open(_open_payload(skill_dir, skill_id=skills[0]["id"]))
    assert opened == [result["opened"]]
    assert result["opened"].endswith("foo")


def test_run_open_after_scan_skips_rescan(tmp_path, monkeypatch):
    """扫描过之后打开目录直接查表，不再扫描。"""
    skill_dir = _make_skill_dir(tmp_path)
    monkeypatch.setattr(api_mod, "open_folder", lambda p: None)
    sid = run_scan(_open_payload(skill_dir))["skills"][0]["id"]

    def boom(*_a, **_k):
        raise AssertionError("查表命中时不应再扫描")

    monkeypatch.setattr(api_mod, "_scan_only", boom)
    monkeypatch.setattr(api_mod, "analyze", boom)
    assert run_open(_open_payload(skill_dir, skill_id=sid))["opened"].endswith("foo")


def test_run_open_without_scan_falls_back_to_light_scan(tmp_path, monkeypatch):
    """没扫过（表是空的）：走轻量扫描找到位置，不跑规则和 usage 统计。"""
    skill_dir = _make_skill_dir(tmp_path)
    monkeypatch.setattr(api_mod, "open_folder", lambda p: None)
    sid = run_scan(_open_payload(skill_dir))["skills"][0]["id"]
    api_mod._LOCATIONS.clear()

    def boom(*_a, **_k):
        raise AssertionError("打开目录不应跑完整扫描")

    monkeypatch.setattr(api_mod, "analyze", boom)
    assert run_open(_open_payload(skill_dir, skill_id=sid))["opened"].endswith("foo")


def test_run_open_moved_skill_rescans(tmp_path, monkeypatch):
    """表里的路径已经不存在（扫描之后被挪走/删掉）：重新轻量扫描，不会返回旧路径。"""
    skill_dir = _make_skill_dir(tmp_path)
    monkeypatch.setattr(api_mod, "open_folder", lambda p: None)
    sid = run_scan(_open_payload(skill_dir))["skills"][0]["id"]
    api_mod._LOCATIONS[sid] = str(tmp_path / "gone")
    assert run_open(_open_payload(skill_dir, skill_id=sid))["opened"].endswith("foo")


@pytest.mark.parametrize("payload", [{}, {"skill_id": ""}, {"skill_id": 3}])
def test_run_open_rejects_bad_skill_id(payload):
    with pytest.raises(ApiError) as e:
        run_open(payload)
    assert e.value.status == 400


def test_run_open_unknown_skill_is_404(tmp_path, monkeypatch):
    skill_dir = _make_skill_dir(tmp_path)
    monkeypatch.setattr(api_mod, "open_folder", lambda p: None)
    with pytest.raises(ApiError) as e:
        run_open(_open_payload(skill_dir, skill_id="nope:nope"))
    assert e.value.status == 404


def test_open_requires_token(server):
    status, _h, _d = _req(server, "POST", "/api/open", {"skill_id": "x"})
    assert status == 401


def test_run_scan_slim_keeps_only_ui_fields(tmp_path):
    d = tmp_path / 's' / 'a'
    d.mkdir(parents=True)
    (d / 'SKILL.md').write_text('---\nname: a\ndescription: x\n---\n', encoding='utf-8')
    base = {'sources': {'t': str(tmp_path / 's')}, 'use_defaults': False}
    full = run_scan(base)
    slim = run_scan({**base, 'slim': True})
    assert slim['total'] == full['total'] and slim['issue_count'] == full['issue_count']
    s = slim['skills'][0]
    assert {'id', 'name', 'path', 'source', 'description', 'version', 'file_count', 'origin', 'usage'} <= set(s)
    assert 'raw' not in s and 'installs' not in s and 'real_path' not in s
    assert 'raw' in full['skills'][0]                       # 默认（命令行、旧调用方）仍是完整数据
    assert all(set(i['data']) <= {'hits', 'chain', 'target'} for i in slim['issues'])
    assert [i['skill_ids'] for i in slim['issues']] == [i['skill_ids'] for i in full['issues']]


def test_run_scan_slim_must_be_bool():
    import pytest
    with pytest.raises(ApiError):
        run_scan({'slim': 'yes'})


# ---------- 收拢（hub）接口 ----------

def test_hub_plan_and_apply_require_token(server):
    assert _req(server, "POST", "/api/hub/plan", {})[0] == 401
    assert _req(server, "POST", "/api/hub/apply", {"names": ["x"]})[0] == 401


def test_hub_apply_validates_inputs(server, monkeypatch):
    assert _req(server, "POST", "/api/hub/apply", {"names": []}, AUTH)[0] == 400
    assert _req(server, "POST", "/api/hub/apply", {"names": "x"}, AUTH)[0] == 400
    assert _req(server, "POST", "/api/hub/apply", {"names": ["x"], "dry_run": "yes"}, AUTH)[0] == 400
    # hub 不在允许根目录内 → 403
    assert _req(server, "POST", "/api/hub/apply", {"names": ["x"], "hub": "/etc"}, AUTH)[0] == 403


def test_hub_plan_calls_engine(server, monkeypatch):
    calls = {}
    monkeypatch.setattr("skillmanager.api.hub.plan_merge", lambda hub: calls.setdefault("hub", hub) or {"hub": hub, "groups": []})
    status, _h, data = _req(server, "POST", "/api/hub/plan", {}, AUTH)
    assert status == 200 and data["groups"] == []


def test_hub_apply_calls_engine(server, monkeypatch):
    captured = {}
    def fake(names, hub=None, dry_run=True):
        captured["x"] = (names, hub, dry_run)
        return {"dry_run": dry_run, "results": []}
    monkeypatch.setattr("skillmanager.api.hub.apply_merge", fake)
    status, _h, data = _req(server, "POST", "/api/hub/apply", {"names": ["foo"], "dry_run": False}, AUTH)
    assert status == 200 and data["dry_run"] is False
    assert captured["x"] == (["foo"], None, False)
