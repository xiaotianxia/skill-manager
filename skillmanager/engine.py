'''Engine: 扫描 + 诊断的统一入口，CLI 和 API 共用，避免两边语义漂移。'''
from __future__ import annotations

import os
from typing import Optional

from . import capabilities, checks, config, discovery, fingerprints, ignores, installs, outdated, progress, provenance, usage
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


# 全局发现模式默认纳入的范围：只有用户级和项目级，也就是用户真正能治理的部分。
# 插件、运行态、内置都是只读（升级会覆盖），默认不扫：全局实测它们占 88% 的条数和绝大部分耗时，
# 其中大多数问题（缺 version、来源未知等）用户做不了决定。需要时用 --scopes 或接口的 scopes 显式指定。
DEFAULT_SCOPES = ('user', 'project')


def build_sources_from_discovery(
    scopes: Optional[tuple[str, ...]] = None,
    refresh: bool = False,
    home: Optional[str] = None,
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    '''按全局发现结果生成扫描源。返回 (sources, meta)：label 用目录路径（~ 开头），保证唯一。'''
    locs, _ = discovery.discover(home=home, refresh=refresh)
    wanted = set(scopes or DEFAULT_SCOPES)
    h = os.path.normpath(home or config.home())
    sources: dict[str, str] = {}
    meta: dict[str, dict[str, str]] = {}
    for loc in locs:
        if loc.scope not in wanted:
            continue
        label = '~' + loc.path[len(h):] if loc.path != h and config.is_under(loc.path, h) else loc.path
        sources[label] = loc.path
        meta[label] = {'agent': loc.agent, 'scope': loc.scope}
    return sources, meta


def validate_threshold(threshold: float) -> float:
    if not (0 < threshold <= 1):
        raise ValueError('dup_threshold 必须在 (0, 1] 之间')
    return threshold


def analyze(
    sources: dict[str, str],
    dup_threshold: float = 0.82,
    check_updates: bool = False,
    meta: Optional[dict[str, dict[str, str]]] = None,
) -> tuple[list[Skill], list[Issue]]:
    '''扫描 -> 标注来源 -> 跑全部规则。check_updates=True 才会联网查上游（默认离线）。'''
    validate_threshold(dup_threshold)
    progress.stage('scan')
    skills = scan_sources(sources, meta)
    progress.stage('merge')
    if meta:
        skills = installs.merge_installs(skills)   # 全局模式：同内容的多处安装归并成一条
    provenance.annotate(skills)
    fingerprints.annotate(skills)   # Lynx 自己记内容指纹追踪变化，不依赖 frontmatter 里不可信的 version
    usage.annotate_usage(skills, config.home())
    capabilities.annotate(skills)   # 能力清单（审查清单 P0）：只展示，不出问题、不扣分
    progress.stage('rules')
    live = [s for s in skills if not s.link_broken]
    issues = [i for i in Analyzer(live, dup_threshold=dup_threshold, check_dups=False).run() if i.rule != 'duplicate-description']
    issues.extend(checks.check_duplicates(live, dup_threshold))   # 内部上报 dups 阶段；安全扫描在 run_extra 里上报 security 阶段
    issues.extend(checks.run_extra(skills, issues))
    issues.extend(outdated.check_outdated(skills, network=check_updates))
    issues = ignores.filter_issues(skills, issues)   # 用户标为「不是问题」的：CLI 和界面一起过滤，内容一变自动失效
    issues.sort(key=lambda i: (i.severity, -len(i.skills)))
    return skills, issues
