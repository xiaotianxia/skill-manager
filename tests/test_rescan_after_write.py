"""恢复备份 / 收拢写盘后：传 rescan=true 时同一个请求里带回全局扫描结果；不传、预览、扫描失败都不带。"""
import pytest

from skillmanager import api as api_mod


@pytest.fixture
def fake_scan(monkeypatch):
    calls = []

    def analyze(payload):
        calls.append(payload)
        return [], []

    monkeypatch.setattr(api_mod, "_analyze", analyze)
    return calls


def test_restore_with_rescan(monkeypatch, fake_scan):
    monkeypatch.setattr(api_mod.bk, "restore", lambda *a, **k: {"dry_run": False, "results": [{"applied": True}]})
    r = api_mod.run_backup_restore({"backup_id": "x", "dry_run": False, "rescan": True})
    assert r["scan"]["total"] == 0 and fake_scan == [{"global": True}]
    assert "scan" not in api_mod.run_backup_restore({"backup_id": "x", "dry_run": False})


def test_restore_nothing_applied_or_dry_run_has_no_scan(monkeypatch, fake_scan):
    monkeypatch.setattr(api_mod.bk, "restore", lambda *a, **k: {"dry_run": False, "results": [{"applied": False}]})
    assert "scan" not in api_mod.run_backup_restore({"backup_id": "x", "dry_run": False, "rescan": True})
    assert "scan" not in api_mod.run_backup_restore({"backup_id": "x", "dry_run": True, "rescan": True})
    assert fake_scan == []


def test_hub_apply_with_rescan(monkeypatch, fake_scan):
    monkeypatch.setattr(api_mod.hub, "apply_merge", lambda *a, **k: {"dry_run": False, "results": []})
    r = api_mod.run_hub_apply({"names": ["a"], "dry_run": False, "rescan": True})
    assert r["scan"]["total"] == 0


def test_rescan_failure_keeps_write_result(monkeypatch):
    def boom(payload):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(api_mod, "_analyze", boom)
    monkeypatch.setattr(api_mod.hub, "apply_merge", lambda *a, **k: {"dry_run": False, "results": []})
    r = api_mod.run_hub_apply({"names": ["a"], "dry_run": False, "rescan": True})
    assert "scan" not in r and r["results"] == []
