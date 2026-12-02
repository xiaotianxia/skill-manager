'''Engine: 扫描 + 诊断的统一入口，CLI 和 API 共用，避免两边语义漂移。'''
from __future__ import annotations

from typing import Optional

from . import checks, config, outdated, provenance, usage
from .analyzer import Analyzer
from .models import Issue, Skill
from .scanner import scan_sources


def build_sources(
    custom: Optional[dict[str, str]] = None,
    include_bundled: bool = False,
    use_defaults: bool = True,
) -> dict[str, str]:
    '''统一的目录源语义：自定义目录**追加**到默认目录；use_defaults=False 时只扫自定义目录。'''
    sources = dict(config.default_sources()) if use_defaults else {}
    if include_bundled:
        bundled = config.discover_bundled()
        if bundled:
            sources[config.BUNDLED_LABEL] = bundled
    for label, path in (custom or {}).items():
        sources[label] = path
    return sources


def validate_threshold(threshold: float) -> float:
    if not (0 < threshold <= 1):
        raise ValueError('dup_threshold 必须在 (0, 1] 之间')
    return threshold


def analyze(
    sources: dict[str, str],
    dup_threshold: float = 0.82,
    check_updates: bool = False,
) -> tuple[list[Skill], list[Issue]]:
    '''扫描 -> 标注来源 -> 跑全部规则。check_updates=True 才会联网查上游（默认离线）。'''
    validate_threshold(dup_threshold)
    skills = scan_sources(sources)
    provenance.annotate(skills)
    usage.annotate_usage(skills, config.home())
    live = [s for s in skills if not s.link_broken]
    issues = [i for i in Analyzer(live, dup_threshold=dup_threshold).run() if i.rule != 'duplicate-description']
    issues.extend(checks.check_duplicates(live, dup_threshold))
    issues.extend(checks.run_extra(skills, issues))
    issues.extend(outdated.check_outdated(skills, network=check_updates))
    issues.sort(key=lambda i: (i.severity, -len(i.skills)))
    return skills, issues
