"""测试公共配置：把 skill-manager 的数据目录（备份等）隔离到临时目录，绝不碰真实 ~。"""
import pytest


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path_factory.mktemp("sm_home")))
