from skillmanager import api, lastscan


def test_last_scan_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path))
    assert api.run_scan_last({}) == {"cached": False}
    api._scan_result([], [], True, {"global": True})
    out = api.run_scan_last({})
    assert out["cached"] is True
    assert out["scan"]["total"] == 0 and out["scan"]["skills"] == []
    assert isinstance(out["scan"]["scanned_at"], (int, float))


def test_only_slim_global_scan_is_saved(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path))
    api._scan_result([], [], True, {"global": True, "sources": {"x": str(tmp_path)}})
    api._scan_result([], [], False, {"global": True})
    api._scan_result([], [], True, {})
    assert api.run_scan_last({}) == {"cached": False}


def test_version_change_invalidates(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path))
    lastscan.save({"total": 0, "skills": [], "issues": []})
    assert lastscan.load() is not None
    monkeypatch.setattr(lastscan, "__version__", "0.0.0-other")
    assert lastscan.load() is None


def test_rules_change_invalidates(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path))
    lastscan.save({"total": 0, "skills": [], "issues": []})
    assert lastscan.load() is not None
    monkeypatch.setattr(lastscan.history, "rules_signature", lambda: "other-rules")
    assert lastscan.load() is None


def test_old_file_without_rules_is_invalid(tmp_path, monkeypatch):
    import json
    from skillmanager import __version__
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path))
    data = {"format": lastscan.FORMAT, "version": __version__, "scanned_at": 0, "result": {"total": 0, "skills": [], "issues": []}}
    (tmp_path / lastscan.FILENAME).write_text(json.dumps(data), encoding="utf-8")
    assert lastscan.load() is None


def test_corrupt_file_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path))
    (tmp_path / lastscan.FILENAME).write_text("{oops", encoding="utf-8")
    assert lastscan.load() is None
