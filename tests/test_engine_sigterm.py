"""壳退出时先发 SIGTERM：引擎要正常退出（退出码 0），并且等正在写盘的操作做完。"""
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from skillmanager import api

ROOT = Path(__file__).resolve().parents[1]


def test_wait_writes_waits_for_running_write(monkeypatch):
    monkeypatch.setattr(api, "_EXIT_GRACE", 5.0)
    api._WRITE_LOCK.acquire()
    threading.Timer(0.3, api._WRITE_LOCK.release).start()
    t0 = time.monotonic()
    api._wait_writes()
    assert time.monotonic() - t0 >= 0.25
    assert not api._WRITE_LOCK.locked()


def test_wait_writes_gives_up_after_grace(monkeypatch):
    monkeypatch.setattr(api, "_EXIT_GRACE", 0.2)
    api._WRITE_LOCK.acquire()
    try:
        t0 = time.monotonic()
        api._wait_writes()
        assert time.monotonic() - t0 < 2
    finally:
        api._WRITE_LOCK.release()


@pytest.mark.skipif(os.name == "nt", reason="Windows 没有 SIGTERM 语义，壳直接结束进程")
def test_sigterm_exits_cleanly(tmp_path):
    env = dict(os.environ, HOME=str(tmp_path))
    for k in ("LYNX_EXIT_WITH_PARENT", "LYNX_PARENT_PID", "SKILLMANAGER_TOKEN"):
        env.pop(k, None)
    p = subprocess.Popen(
        [sys.executable, "-m", "skillmanager.api", "0"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        assert "listening on" in p.stdout.readline()
        p.send_signal(signal.SIGTERM)
        # Python 默认处理 SIGTERM 会以 -15 结束；装了处理函数才会走正常退出
        assert p.wait(timeout=10) == 0
    finally:
        if p.poll() is None:
            p.kill()
        p.stdout.close()
