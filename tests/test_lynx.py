"""新的 lynx 命令行（scan / fix / ignore / backups 子命令）的基本覆盖。

不重复 test_cli.py 的覆盖：那边测的是旧 cli.py 的平铺参数；这里测的是新子命令、编号，以及
`fix` 默认自动处理安全项 / `--only` 按编号处理 / `ignore` 按编号忽略这套新行为。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import lynx  # noqa: E402

BASIC = "---\nname: {n}\ndescription: x\n---\n"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path / "data"))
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
    return {"dir": d, "real": real, "foo": d / "foo", "ghost": d / "ghost",
            "bar": d / "bar" / "SKILL.md", "orig_foo": str(mid / "foo")}


def scan(w, *extra):
    return lynx.main(["scan", "--no-default-sources", "--source", f"test:{w['dir']}", *extra])


def fix(*extra):
    return lynx.main(["fix", *extra])


def ignore_cmd(*extra):
    return lynx.main(["ignore", *extra])


def backups_cmd(*extra):
    return lynx.main(["backups", *extra])


# ---------- scan ----------

def test_scan_json_numbers_and_auto_flags(world, capsys):
    assert scan(world, "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["total"] >= 1
    rules = {i["rule"] for i in data["issues"]}
    assert {"missing-version", "broken-symlink", "double-hop-symlink"} <= rules
    numbers = [i["number"] for i in data["issues"]]
    assert numbers == sorted(set(numbers))  # 编号从 1 开始且不重复
    for i in data["issues"]:
        if i["rule"] in ("missing-version", "broken-symlink", "double-hop-symlink"):
            assert i["auto"] is True


def test_scan_plain_report_has_rollup(world, capsys):
    assert scan(world, "--plain") == 0
    out = capsys.readouterr().out
    assert "lynx fix" in out
    assert "\U0001F534" not in out and "\U0001F7E0" not in out  # --plain 不带 emoji


# ---------- fix 默认自动处理 ----------

def test_fix_default_applies_safe_rules(world, capsys):
    assert scan(world, "--plain") == 0
    capsys.readouterr()
    assert fix() == 0
    capsys.readouterr()
    assert "version: 0.1.0" in world["bar"].read_text(encoding="utf-8")
    assert os.readlink(world["foo"]) == os.path.realpath(world["real"])
    assert not os.path.lexists(world["ghost"])


def test_fix_dry_run_writes_nothing(world, capsys):
    assert scan(world) == 0
    capsys.readouterr()
    assert fix("--dry-run") == 0
    capsys.readouterr()
    assert "version:" not in world["bar"].read_text(encoding="utf-8")
    assert os.readlink(world["foo"]) == world["orig_foo"]
    assert os.path.islink(world["ghost"])


def test_fix_only_targets_single_issue(world, capsys):
    assert scan(world, "--json") == 0
    data = json.loads(capsys.readouterr().out)
    n = next(i["number"] for i in data["issues"] if i["rule"] == "missing-version")
    assert fix("--only", str(n)) == 0
    capsys.readouterr()
    assert "version: 0.1.0" in world["bar"].read_text(encoding="utf-8")
    assert os.readlink(world["foo"]) == world["orig_foo"]  # 软链没被点名，不动
    assert os.path.islink(world["ghost"])


def test_fix_only_without_scan_errors(world, capsys):
    assert fix("--only", "1") == 1
    assert "lynx scan" in capsys.readouterr().err


# ---------- ignore ----------

def test_ignore_then_rescan_excludes_issue(world, capsys):
    assert scan(world, "--json") == 0
    data = json.loads(capsys.readouterr().out)
    before = len(data["issues"])
    n = next(i["number"] for i in data["issues"] if i["rule"] == "missing-version")
    assert ignore_cmd(str(n), "--reason", "test ignore") == 0
    capsys.readouterr()

    assert scan(world, "--json") == 0
    data2 = json.loads(capsys.readouterr().out)
    assert len(data2["issues"]) == before - 1

    assert ignore_cmd("--list", "--json") == 0
    active = json.loads(capsys.readouterr().out)
    assert len(active) == 1
    key = active[0]["key"]

    assert ignore_cmd("--restore", key) == 0
    capsys.readouterr()
    assert ignore_cmd("--list", "--json") == 0
    assert json.loads(capsys.readouterr().out) == []


# ---------- backups 子命令是否正确转发到 clibackup ----------

def test_backups_list_and_delete(world, capsys):
    assert scan(world) == 0
    capsys.readouterr()
    assert fix() == 0
    capsys.readouterr()

    assert backups_cmd("list", "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["backups"]
    bid = data["backups"][0]["id"]

    assert backups_cmd("delete", bid) == 2  # 没加 --yes
    capsys.readouterr()
    assert backups_cmd("delete", bid, "--yes") == 0
