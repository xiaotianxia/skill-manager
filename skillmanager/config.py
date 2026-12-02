"""集中配置：默认目录、标准位置、受保护目录判定、数据目录。

此前 cli.py / api.py / analyzer.py 各抄了一份，统一收口到这里。
"""
from __future__ import annotations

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


def data_dir() -> Path:
    """skill-manager 自己的数据目录（备份等）。可用 SKILLMANAGER_HOME 覆盖。"""
    env = os.environ.get("SKILLMANAGER_HOME")
    return Path(env) if env else Path(home()) / ".skill-manager"


def backup_root() -> Path:
    return data_dir() / "backups"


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
