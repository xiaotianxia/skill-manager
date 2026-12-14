"""集中配置：默认目录、标准位置、受保护目录判定、数据目录。

此前 cli.py / api.py / analyzer.py 各抄了一份，统一收口到这里。
"""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Optional

BUNDLED_LABEL = "bundled"

_BUNDLED_CANDIDATES = [
    "/Applications/Alma.app/Contents/Resources/alma-server/resources/bundled-skills",
]


def home() -> str:
    return os.path.expanduser("~")


def default_sources() -> dict[str, str]:
    h = home()
    return {
        "claude-code": os.path.join(h, ".claude", "skills"),
        "alma-user": os.path.join(h, ".config", "alma", "skills"),
    }


def discover_bundled() -> Optional[str]:
    """自动探测 Alma.app 的 bundled skills 目录。"""
    for c in _BUNDLED_CANDIDATES:
        if os.path.isdir(c):
            return c
    return None


def standard_dirs() -> list[str]:
    return list(default_sources().values())


def is_under(path: str, base: str) -> bool:
    """path 是否等于 base 或在 base 之下（按路径段比较，避免 skills-backup 这类前缀误判）。"""
    p = os.path.normpath(path)
    b = os.path.normpath(base)
    return p == b or p.startswith(b.rstrip(os.sep) + os.sep)


def allowed_roots() -> list[str]:
    """允许写盘的根目录：SKILLMANAGER_ALLOWED_ROOTS（os.pathsep 分隔），没设就是主目录。api / backup / fixer 共用这一个来源。"""
    env = os.environ.get("SKILLMANAGER_ALLOWED_ROOTS", "")
    return [r for r in env.split(os.pathsep) if r] or [home()]


def allowed_reason(path: str, roots: Optional[list[str]] = None) -> Optional[str]:
    """写盘闸门：path 解析软链后的真实位置不在允许的根目录下，返回原因；在范围内返回 None。

    只看 path 本身会被软链骗过：SKILL.md 或 skill 目录是指向外部的软链时，真正被改的是外部文件。
    """
    real = os.path.realpath(path)
    rs = [os.path.realpath(os.path.expanduser(r)) for r in (roots if roots is not None else allowed_roots())]
    if any(is_under(real, r) for r in rs):
        return None
    return f"真实位置不在允许修改的范围内：{real}"


@contextlib.contextmanager
def file_lock(path):
    """跨进程互斥：CLI 和界面引擎可能同时读改写同一个数据文件。锁文件是 <path>.lock；没有 fcntl 的平台不加锁。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:
        yield
        return
    with open(str(p) + ".lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def data_dir() -> Path:
    """skill-manager 自己的数据目录（备份等）。可用 SKILLMANAGER_HOME 覆盖。"""
    env = os.environ.get("SKILLMANAGER_HOME")
    return Path(env) if env else Path(home()) / ".skill-manager"


def backup_root() -> Path:
    return data_dir() / "backups"


# Lynx 写盘时在原目录旁边留的临时目录（收拢改名的 .bak、复制中的副本、停用待删的目录）都以它开头；
# 扫描时跳过（discovery._PRUNE_PREFIX），不会被当成多出来的 skill
LYNX_TMP_PREFIX = ".lynx-"


def lynx_temp_path(path: str, kind: str) -> str:
    """path 同目录下的临时名：.lynx-<kind>-<pid>-<随机>-<原名>。放在同一目录，os.replace 才是原子改名。"""
    import secrets

    parent, name = os.path.split(os.path.normpath(path))
    return os.path.join(parent, f"{LYNX_TMP_PREFIX}{kind}-{os.getpid()}-{secrets.token_hex(3)}-{name}")


def protect_reason_for_path(path: str) -> Optional[str]:
    """路径在 .app 应用包内则受保护：写入会破坏签名，升级时也会被覆盖。"""
    for part in Path(path).parts:
        if part.endswith(".app"):
            return "位于 .app 应用包内（改动会破坏签名，升级时会被覆盖）"
    return None


def protect_reason(skill) -> Optional[str]:
    """返回该 skill 为什么不能被自动修改；可修改则返回 None。"""
    scope = getattr(skill, "scope", "")
    if skill.source == BUNDLED_LABEL or scope == "builtin":
        return "内置 skill（随应用分发，升级时会被覆盖）"
    if scope == "plugin":
        return "插件 skill（由应用或插件市场维护，升级时会被覆盖）"
    if scope == "runtime":
        return "运行态 skill（应用自己生成和管理，改了也会被重写）"
    return protect_reason_for_path(skill.real_path or skill.path)


def registry_path() -> Path:
    """用户手工登记的来源（本地定制、补登记的 repo 等）。"""
    return data_dir() / "provenance.json"
