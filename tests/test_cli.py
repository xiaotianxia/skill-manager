"""命令行链路：--fix-rules 软链修复、备份列表/恢复/置顶/删除/导出，以及参数组合校验。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cli  # noqa: E402

from skillmanager import backup as bk  # noqa: E402

BASIC = "---\nname: {n}\ndescription: x\n---\n"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path / "data"))
    # 恢复备份只允许写回允许的根目录（默认真实 $HOME），测试数据在 tmp 下，需显式放行
    monkeypatch.setenv("SKILLMANAGER_ALLOWED_ROOTS", str(tmp_path))
    return tmp_path


@pytest.fixture
def world(home):
    """一个双跳软链 foo、一个断链 ghost、一个普通的缺 version 的 bar。"""
    d = home / "skills"
    d.mkdir()
    real = home / "lib" / "foo"
    real.mkdir(parents=True)
    (real / "SKILL.md").write_text(BASIC.format(n="foo"), encoding="utf-8")
    mid = home / "mid"
    mid.mkdir()
    (mid / "foo").symlink_to(real)
    (d / "foo").symlink_to(mid / "foo")
    (d / "ghost").symlink_to(home / "nowhere")
    (d / "bar").mkdir()
    (d / "bar" / "SKILL.md").write_text(BASIC.format(n="bar"), encoding="utf-8")
    return {"dir": d, "real": real, "foo": d / "foo", "ghost": d / "ghost", "bar": d / "bar" / "SKILL.md", "orig_foo": str(mid / "foo")}


def run(w, *extra):
    return cli.main(["--no-default-sources", "--source", f"test:{w['dir']}", *extra])


def backup_ids():
    return [r["id"] for r in bk.list_backups()["backups"]]


# ---------- --fix / --fix-rules ----------

def test_fix_dry_run_writes_nothing(world, capsys):
    assert run(world, "--fix-dry-run", "--fix-rules", "double-hop-symlink,broken-symlink,missing-version") == 0
    out = capsys.readouterr().out
    assert "relink" in out and "remove-link" in out
    assert os.readlink(world["foo"]) == world["orig_foo"] and os.path.islink(world["ghost"])
    assert "version:" not in world["bar"].read_text(encoding="utf-8")
    assert backup_ids() == []


def test_fix_default_only_adds_version(world, capsys):
    assert run(world, "--fix") == 0
    out = capsys.readouterr().out
    assert "version: 0.1.0" in world["bar"].read_text(encoding="utf-8")
    assert os.readlink(world["foo"]) == world["orig_foo"] and os.path.islink(world["ghost"])
    assert "--fix-rules" in out  # 软链问题被列为可自动处理的建议


def test_fix_rules_relink_then_restore_roundtrip(world, capsys):
    assert run(world, "--fix", "--fix-rules", "double-hop-symlink") == 0
    out = capsys.readouterr().out
    assert os.readlink(world["foo"]) == os.path.realpath(world["real"])
    assert os.path.islink(world["ghost"])  # 断链没被请求，不动
    assert "version:" not in world["bar"].read_text(encoding="utf-8")  # 只处理指定规则
    [bid] = backup_ids()
    assert f"cli.py --restore {bid}" in out

    assert cli.main(["--restore", bid]) == 0  # 默认只预览
    out = capsys.readouterr().out
    assert "未写盘" in out and "--yes" in out
    assert os.readlink(world["foo"]) == os.path.realpath(world["real"])

    assert cli.main(["--restore", bid, "--yes"]) == 0
    out = capsys.readouterr().out
    assert "已恢复 1 项" in out and "恢复前的状态已另存为备份" in out
    assert os.readlink(world["foo"]) == world["orig_foo"]


def test_broken_link_removed_only_when_named(world, capsys):
    assert run(world, "--fix", "--fix-rules", "broken-symlink") == 0
    capsys.readouterr()
    assert not os.path.lexists(world["ghost"])
    assert os.readlink(world["foo"]) == world["orig_foo"]
    [bid] = backup_ids()
    assert cli.main(["--restore", bid, "--yes"]) == 0
    assert os.path.islink(world["ghost"])


def test_restore_conflict_skipped_unless_overwrite(world, capsys):
    run(world, "--fix", "--fix-rules", "double-hop-symlink")
    [bid] = backup_ids()
    os.unlink(world["foo"])  # 备份之后又被人改了
    os.symlink(str(world["dir"]), world["foo"])
    capsys.readouterr()
    assert cli.main(["--restore", bid]) == 0
    assert "有冲突" in capsys.readouterr().out
    assert cli.main(["--restore", bid, "--yes"]) == 0
    assert os.readlink(world["foo"]) == str(world["dir"])  # 默认跳过，不覆盖
    assert cli.main(["--restore", bid, "--yes", "--restore-overwrite"]) == 0
    assert os.readlink(world["foo"]) == world["orig_foo"]


def test_fix_rules_validation(world):
    for extra in (["--fix", "--fix-rules", "nope"], ["--fix", "--fix-rules", ""], ["--fix-rules", "broken-symlink"]):
        with pytest.raises(SystemExit) as e:
            run(world, *extra)
        assert e.value.code == 2


# ---------- 备份管理 ----------

def test_backups_list_text_and_json(world, capsys):
    cli.main(["--backups"])
    assert "还没有备份" in capsys.readouterr().out
    run(world, "--fix", "--fix-rules", "double-hop-symlink")
    [bid] = backup_ids()
    capsys.readouterr()
    assert cli.main(["--backups"]) == 0
    out = capsys.readouterr().out
    assert bid in out and "整理软链" in out
    assert cli.main(["--backups", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["backups"][0]["id"] == bid and data["backups"][0]["op"] == "fix-symlinks"


def test_pin_blocks_delete_then_delete(world, capsys):
    run(world, "--fix", "--fix-rules", "double-hop-symlink")
    [bid] = backup_ids()
    assert cli.main(["--pin", bid]) == 0
    capsys.readouterr()
    assert cli.main(["--delete-backup", bid, "--yes"]) == 1
    assert "置顶" in capsys.readouterr().err
    assert backup_ids() == [bid]
    assert cli.main(["--unpin", bid]) == 0
    assert cli.main(["--delete-backup", bid, "--yes"]) == 0
    assert backup_ids() == []


def test_delete_requires_yes(world):
    run(world, "--fix", "--fix-rules", "double-hop-symlink")
    [bid] = backup_ids()
    with pytest.raises(SystemExit) as e:
        cli.main(["--delete-backup", bid])
    assert e.value.code == 2
    assert backup_ids() == [bid]


def test_export(world, home, capsys):
    run(world, "--fix", "--fix-rules", "double-hop-symlink")
    [bid] = backup_ids()
    out_dir = home / "out"
    out_dir.mkdir()
    capsys.readouterr()
    assert cli.main(["--export-backup", bid, "--to", str(out_dir)]) == 0
    assert (out_dir / f"{bid}.zip").is_file()
    assert cli.main(["--export-backup", bid, "--to", str(out_dir)]) == 1  # 不覆盖同名文件
    assert cli.main(["--export-backup", bid, "--to", str(home / "missing")]) == 1
    with pytest.raises(SystemExit) as e:
        cli.main(["--export-backup", bid])
    assert e.value.code == 2


def test_unknown_backup_id_is_an_error_not_a_crash(capsys):
    assert cli.main(["--restore", "nope"]) == 1
    assert cli.main(["--pin", "nope"]) == 1
    assert "错误" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [
    ["--backups", "--pin", "x"],
    ["--backups", "--fix"],
    ["--backups", "--fix-rules", "missing-version"],
    ["--yes"],
    ["--to", "/tmp"],
    ["--restore-overwrite"],
    ["--pin", "x", "--yes"],
    ["--backups", "--restore-overwrite"],
])
def test_bad_flag_combinations_exit_2(argv):
    with pytest.raises(SystemExit) as e:
        cli.main(argv)
    assert e.value.code == 2
