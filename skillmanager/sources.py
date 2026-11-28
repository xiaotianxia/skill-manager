"""Shared source discovery utilities."""
from __future__ import annotations

import os
from pathlib import Path

def default_sources() -> dict[str, str]:
    """返回默认扫描源：claude-code 用户目录 + alma-user 目录。"""
    home = os.path.expanduser("~")
    return {
        "claude-code": os.path.join(home, ".claude", "skills"),
        "alma-user": os.path.join(home, ".config", "alma", "skills"),
    }


def discover_bundled() -> str | None:
    """自动探测 Alma.app 的 bundled skills 目录。"""
    candidates = [
        "/Applications/Alma.app/Contents/Resources/alma-server/resources/bundled-skills",
    ]
    for c in candidates:
        if os.path.isdir(c):
            return c
    return None


def build_sources(
    extra: dict[str, str] | None,
    include_bundled: bool = False,
) -> dict[str, str]:
    """根据参数构建最终的扫描源字典。

    - extra: 自定义源（来自 CLI --source 或 API payload.sources）
    - include_bundled: 是否包含 bundled skills
    """
    # 传了自定义 sources 就用自定义的，否则用默认目录
    if extra:
        sources = dict(extra)
    else:
        sources = default_sources()

    if include_bundled:
        bundled = discover_bundled()
        if bundled:
            sources["bundled"] = bundled

    return sources