"""清空历史数据：删除全部备份包（含置顶的），残留 meta 一并清掉。"""
from skillmanager import backup as bk, config
from skillmanager.api import run_backups_clear


def _pack(root, name, pinned=False):
    root.mkdir(parents=True, exist_ok=True)
    zp = root / f"{name}.zip"
    zp.write_bytes(b"PK")
    bk._write_meta(zp, {"pinned": pinned})
    return zp


def test_clear_backups_deletes_pinned_too():
    root = config.backup_root()
    _pack(root, "a")
    _pack(root, "b", pinned=True)
    _pack(root, "c")
    (root / "orphan.meta.json").write_text("{}", encoding="utf-8")
    assert run_backups_clear({}) == {"deleted": 3}
    assert list(root.iterdir()) == []
    assert run_backups_clear({}) == {"deleted": 0}


def test_clear_backups_without_dir():
    assert run_backups_clear({}) == {"deleted": 0}
