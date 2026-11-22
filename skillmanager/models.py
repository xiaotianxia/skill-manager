"""核心数据模型。"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional


@dataclass
class Skill:
    """一个 skill 的统一视图。"""

    name: str
    path: str
    source: str = "unknown"
    description: str = ""
    version: Optional[str] = None
    dependencies: list[str] = field(default_factory=list)  # 依赖的其他 skill 名
    bins: list[str] = field(default_factory=list)          # 依赖的外部 CLI 工具
    license: Optional[str] = None
    disable_model_invocation: bool = False
    file_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# 严重度：数字越小越严重
CRITICAL = 0
ERROR = 1
WARN = 2
INFO = 3

SEVERITY_NAMES = {
    CRITICAL: "critical",
    ERROR: "error",
    WARN: "warn",
    INFO: "info",
}


@dataclass
class Issue:
    """一条诊断结果。"""

    rule: str
    severity: int
    message: str
    skills: list[str] = field(default_factory=list)
    suggestion: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "severity": SEVERITY_NAMES[self.severity],
            "message": self.message,
            "skills": self.skills,
            "suggestion": self.suggestion,
        }
