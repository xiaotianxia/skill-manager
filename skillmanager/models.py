"""核心数据模型。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from typing import Any, Optional


@dataclass
class Skill:
    """一个 skill 的统一视图。

    name 来自 frontmatter，**不保证唯一**；id（source:目录名）才是身份标识。
    """

    name: str
    path: str
    source: str = "unknown"
    description: str = ""
    version: Optional[str] = None                          # 统一为 str，缺失为 None
    dependencies: list[str] = field(default_factory=list)  # 依赖的其他 skill 名
    bins: list[str] = field(default_factory=list)          # 依赖的外部 CLI 工具
    license: Optional[str] = None
    disable_model_invocation: bool = False
    file_count: int = 0
    raw: dict[str, Any] = field(default_factory=dict)
    id: str = ""                                           # 唯一身份：<source>:<目录名>
    real_path: str = ""                                    # realpath（解软链后）
    load_error: Optional[str] = None                       # frontmatter/读取失败原因
    aliases: list[str] = field(default_factory=list)       # 指向同一真实目录的其他路径
    alias_entries: list[dict[str, Any]] = field(default_factory=list)  # 同 aliases，带上所在来源：[{path, source}]
    link_chain: list[str] = field(default_factory=list)    # 软链每一跳的目标路径（非软链为空）
    link_broken: bool = False                              # 软链指向的目标不存在
    origin: dict[str, Any] = field(default_factory=dict)   # 来源登记（kind/ref/hash/state…），空表示来源未知
    usage: dict[str, Any] = field(default_factory=dict)    # 调用记录（count/last_at/history），空表示没有历史调用
    agent: str = ""                                        # 属于哪个应用（全局发现模式才有）
    scope: str = ""                                        # 性质：user/project/plugin/builtin/runtime（全局发现模式才有）
    installs: list[dict[str, Any]] = field(default_factory=list)  # 同内容的多处安装（含自己）；只有一处则为空
    fingerprint: dict[str, Any] = field(default_factory=dict)  # Lynx 记录的内容指纹 {hash, first_seen, changed_at}，代替不可信的 version
    allowed_tools: Optional[list[str]] = None              # frontmatter 的 allowed-tools；None 表示没有声明
    capabilities: dict[str, Any] = field(default_factory=dict)  # 能力清单（capabilities.py）：net/read/write/exec/env/summary/needs

    def __post_init__(self) -> None:
        if not self.id:
            self.id = f"{self.source}:{os.path.basename(self.path.rstrip('/'))}"
        if not self.real_path:
            self.real_path = self.path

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
SEVERITY_BY_NAME = {v: k for k, v in SEVERITY_NAMES.items()}


@dataclass
class Issue:
    """一条诊断结果。

    skills 是展示用的名字（前端兼容，可能重名）；skill_ids 是精确引用，程序化处理一律用它。
    data 放规则自己的结构化证据（命中行、软链链路、取舍建议……），供 CLI 和界面展示。
    """

    rule: str
    severity: int
    message: str
    skills: list[str] = field(default_factory=list)
    suggestion: str = ""
    skill_ids: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "severity": SEVERITY_NAMES[self.severity],
            "message": self.message,
            "skills": self.skills,
            "skill_ids": self.skill_ids,
            "suggestion": self.suggestion,
            "data": self.data,
        }
