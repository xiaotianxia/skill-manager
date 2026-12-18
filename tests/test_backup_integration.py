"""备份包与修复器、API 的联动测试：一次应用一个包、备份失败不改文件、恢复可还原、接口校验与鉴权。"""
from __future__ import annotations

import http.client
import json
import threading
import zipfile

import pytest

from skillmanager import backup as bk
from skillmanager import api as api_mod
from skillmanager.api import (
    ApiError, make_server, run_backup_delete, run_backup_export, run_backup_pin, run_backup_restore,
    run_backups, run_fix,
)
from skillmanager.fixer import APPLIED, FAILED, Fixer
from skillmanager.models import Issue, Skill, WARN

TOKEN = "secret-token"
AUTH = {"X-SkillManager-Token": TOKEN}
BASIC = "---\nname: {n}\ndescription: x\n---\n"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path / "data"))
    return tmp_path


def _skill(tmp_path, name):
    d = tmp_path / "skills" / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_bytes(BASIC.format(n=name).encode("utf-8"))
    return Skill(name=name, path=str(d), source="test", version=None)


def _issue(*skills):
    return Issue(rule="missing-version", severity=WARN, message="缺 version",
                 skills=[s.name for s in skills], skill_ids=[s.id for s in skills])


def _text(skill):
    return (skill_path(skill)).read_text(encoding="utf-8")


def skill_path(skill):
    from pathlib import Path
    return Path(skill.path) / "SKILL.md"


# ---------- 修复器 ----------

def test_one_apply_makes_one_package_for_all_skills(home):
    a, b = _skill(home, "a"), _skill(home, "b")
    fixer = Fixer([a, b], [_issue(a, b)], backup_dir=home / "bk")
    results = fixer.apply(version="1.0.0")
    assert [r.status for r in results] == [APPLIED, APPLIED]
    zips = list((home / "bk").glob("*.zip"))
    assert len(zips) == 1 and fixer.backup_dir == zips[0]
    manifest = bk.verify_backup(zips[0])
    assert {e["skill_id"] for e in manifest["entries"]} == {"test:a", "test:b"}
    assert "version: 1.0.0" in _text(a) and "version: 1.0.0" in _text(b)


def test_dry_run_creates_no_package(home):
    a = _skill(home, "a")
    Fixer([a], [_issue(a)], backup_dir=home / "bk").apply(version="1.0.0", dry_run=True)
    assert not (home / "bk").exists()
    assert "version:" not in _text(a)


def test_backup_failure_leaves_every_file_untouched(home, monkeypatch):
    a, b = _skill(home, "a"), _skill(home, "b")

    def boom(*args, **kwargs):
        raise bk.BackupError("磁盘已满")

    monkeypatch.setattr(bk, "create_backup", boom)
    results = Fixer([a, b], [_issue(a, b)], backup_dir=home / "bk").apply(version="1.0.0")
    assert [r.status for r in results] == [FAILED, FAILED]
    assert all("备份失败" in r.detail for r in results)
    assert "version:" not in _text(a) and "version:" not in _text(b)


def test_restore_after_fix_reverts_and_is_sealed(home):
    a = _skill(home, "a")
    original = _text(a)
    fixer = Fixer([a], [_issue(a)], backup_dir=home / "bk")
    fixer.apply(version="1.0.0")
    bid = fixer.backup_dir.stem
    plan = bk.plan_restore(bid, root=home / "bk", roots=[str(home)])
    assert plan[0]["status"] == "ready"  # 已封存：当前仍是改动后的状态，不算冲突
    res = bk.restore(bid, dry_run=False, root=home / "bk", roots=[str(home)])
    assert res["results"][0]["status"] == "restored"
    assert _text(a) == original


def test_symlinked_skill_file_is_backed_up_by_real_path(home):
    real = _skill(home, "real")
    link_dir = home / "skills" / "linked"
    link_dir.mkdir()
    (link_dir / "SKILL.md").symlink_to(skill_path(real))
    linked = Skill(name="linked", path=str(link_dir), source="test", version=None)
    fixer = Fixer([linked], [_issue(linked)], backup_dir=home / "bk")
    fixer.apply(version="1.0.0")
    manifest = bk.verify_backup(fixer.backup_dir)
    assert manifest["entries"][0]["kind"] == "file"
    assert (link_dir / "SKILL.md").is_symlink()


# ---------- API 业务函数 ----------

def _fix_applied(home):
    d = home / "skills"
    (d / "foo").mkdir(parents=True)
    (d / "foo" / "SKILL.md").write_text("---\nname: foo\ndescription: does something useful here\n---\n", encoding="utf-8")
    res = run_fix({"sources": {"test": str(d)}, "use_defaults": False, "dry_run": False, "version": "1.0.0"})
    return d / "foo" / "SKILL.md", res


def test_run_fix_package_shows_in_list_and_restores(home):
    md, res = _fix_applied(home)
    assert res["backup_dir"].endswith(".zip")
    rows = run_backups({})["backups"]
    assert len(rows) == 1 and rows[0]["status"] == "ok" and rows[0]["op"] == "add-version"
    bid = res["backup_id"]
    assert bid == rows[0]["id"]
    preview = run_backup_restore({"backup_id": bid}, [str(home)])
    assert preview["dry_run"] is True and preview["results"][0]["status"] == "ready"
    assert "version: 1.0.0" in md.read_text(encoding="utf-8")
    approvals = {"0": preview["results"][0]["revision"]}
    done = run_backup_restore({"backup_id": bid, "dry_run": False, "approvals": approvals}, [str(home)])
    assert done["results"][0]["status"] == "restored"
    assert "version:" not in md.read_text(encoding="utf-8")
    rows = {r["id"]: r for r in run_backups({})["backups"]}
    assert rows[bid]["status"] == "restored"
    # 恢复前自动生成的 pre-restore 包最新，排在列表第一位，本身可用于撤销
    assert done["pre_restore_backup"] in rows and rows[done["pre_restore_backup"]]["op"] == "pre-restore"


def test_restore_requires_new_preview_after_edit(home):
    md, result = _fix_applied(home)
    request = {"backup_id": result["backup_id"]}
    revision = run_backup_restore(request)["results"][0]["revision"]
    md.write_text("external edit")
    response = run_backup_restore({**request, "dry_run": False, "approvals": {"0": revision}})
    assert response["results"][0]["status"] == "conflict"
    assert md.read_text() == "external edit"
    assert run_backups({})["backups"][0]["status"] == "ok"


@pytest.mark.parametrize("payload", [
    {},
    {"backup_id": 3},
    {"backup_id": "x", "dry_run": "false"},
    {"backup_id": "x", "on_conflict": 1},
    {"backup_id": "x", "indexes": "0"},
    {"backup_id": "x", "indexes": [True]},
    {"backup_id": "../x"},
    {"backup_id": "nope"},
])
def test_restore_invalid_payload_is_400(payload):
    with pytest.raises(ApiError) as e:
        run_backup_restore(payload, ["/"])
    assert e.value.status == 400


def test_pin_blocks_delete_then_delete(home):
    _md, _res = _fix_applied(home)
    bid = run_backups({})["backups"][0]["id"]
    assert run_backup_pin({"backup_id": bid})["pinned"] is True
    with pytest.raises(ApiError) as e:
        run_backup_delete({"backup_id": bid})
    assert e.value.status == 400
    run_backup_pin({"backup_id": bid, "pinned": False})
    assert run_backup_delete({"backup_id": bid}) == {"deleted": bid}
    assert run_backups({})["backups"] == []


def test_export_limited_to_allowed_roots(home, tmp_path_factory):
    _md, _res = _fix_applied(home)
    bid = run_backups({})["backups"][0]["id"]
    inside = home / "out"
    inside.mkdir()
    assert run_backup_export({"backup_id": bid, "dest_dir": str(inside)}, [str(home)])["exported"]
    outside = tmp_path_factory.mktemp("elsewhere")
    with pytest.raises(ApiError) as e:
        run_backup_export({"backup_id": bid, "dest_dir": str(outside)}, [str(home)])
    assert e.value.status == 403
    with pytest.raises(ApiError) as e:
        run_backup_export({"backup_id": bid}, [str(home)])
    assert e.value.status == 400


# ---------- HTTP 层 ----------

@pytest.fixture
def server(home):
    srv = make_server(0, token=TOKEN, allowed_roots=[str(home)])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _req(srv, path, body, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    h = {"Content-Type": "application/json", **(headers or {})}
    conn.request("POST", path, body=json.dumps(body).encode("utf-8"), headers=h)
    r = conn.getresponse()
    raw = r.read()
    conn.close()
    return r.status, (json.loads(raw) if raw else None)


@pytest.mark.parametrize("path", [
    "/api/backups", "/api/backups/restore", "/api/backups/delete", "/api/backups/pin",
    "/api/backups/export", "/api/backups/open",
])
def test_backup_endpoints_require_token(server, path):
    assert _req(server, path, {})[0] == 401
    assert _req(server, path, {}, {"X-SkillManager-Token": "nope"})[0] == 401


def test_http_list_restore_roundtrip(server, home):
    md, _res = _fix_applied(home)
    status, data = _req(server, "/api/backups", {}, AUTH)
    assert status == 200 and len(data["backups"]) == 1
    bid = data["backups"][0]["id"]
    status, data = _req(server, "/api/backups/restore", {"backup_id": bid, "dry_run": False}, AUTH)
    assert status == 200 and data["results"][0]["status"] == "restored"
    assert "version:" not in md.read_text(encoding="utf-8")


def test_http_restore_unknown_and_bad_input(server):
    assert _req(server, "/api/backups/restore", {"backup_id": "nope"}, AUTH)[0] == 400
    assert _req(server, "/api/backups/restore", {}, AUTH)[0] == 400


def test_http_restore_refused_outside_server_roots(home, tmp_path_factory):
    md, _res = _fix_applied(home)
    bid = run_backups({})["backups"][0]["id"]
    other = tmp_path_factory.mktemp("other_root")
    srv = make_server(0, token=TOKEN, allowed_roots=[str(other)])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        status, data = _req(srv, "/api/backups/restore", {"backup_id": bid, "dry_run": False}, AUTH)
    finally:
        srv.shutdown()
        srv.server_close()
    assert status == 200 and data["results"][0]["status"] == "refused"
    assert "version: 1.0.0" in md.read_text(encoding="utf-8")
