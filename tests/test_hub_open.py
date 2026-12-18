"""收拢向导里「打开安装位置」：只放行候选发现看到过的位置，不能借它打开任意路径。"""
import pytest

from skillmanager import api, hub


def test_hub_open_only_known_installs(tmp_path, monkeypatch):
    d = tmp_path / "a"
    d.mkdir()
    monkeypatch.setattr(hub, "install_paths", lambda: {str(d), str(tmp_path / "gone")})
    opened = []
    monkeypatch.setattr(api, "open_folder", lambda p: opened.append(p))
    assert api.run_hub_open({"path": str(d)}) == {"opened": str(d)}
    assert opened == [str(d)]
    for bad, code in (({"path": str(tmp_path)}, 403), ({}, 400), ({"path": str(tmp_path / "gone")}, 404)):
        with pytest.raises(api.ApiError) as e:
            api.run_hub_open(bad)
        assert e.value.status == code
    assert opened == [str(d)]
