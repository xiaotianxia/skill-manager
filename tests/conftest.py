"""测试公共配置：把 skill-manager 的数据目录（备份等）隔离到临时目录，绝不碰真实 ~。"""
import os

import pytest


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path_factory.mktemp("sm_home")))


@pytest.fixture(autouse=True)
def _allowed_roots(tmp_path_factory, monkeypatch):
    """写盘闸门默认只放行主目录；测试的 skill 都建在临时目录里，这里把临时根目录也放进来。用例自己设的会覆盖它。"""
    base = str(tmp_path_factory.getbasetemp())
    monkeypatch.setenv("SKILLMANAGER_ALLOWED_ROOTS", os.pathsep.join([base, os.path.expanduser("~")]))


@pytest.fixture(autouse=True)
def _fresh_locations():
    """api 里 skill_id → 目录的表是进程级的，每个用例前后清空，避免用例之间互相串。"""
    from skillmanager import api, usage
    api._LOCATIONS.clear()
    usage._FILE_CACHE.clear()  # 调用记录的按文件缓存同样是进程级的
    usage._FAILED.clear()
    yield
    api._LOCATIONS.clear()
    usage._FILE_CACHE.clear()
    usage._FAILED.clear()
