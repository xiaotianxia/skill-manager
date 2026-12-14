'''Discovery：全盘找 SKILL.md，按 (agent, scope) 归类，结果缓存。

只回答「机器上有哪些放 skill 的目录、各属于哪个应用、是什么性质」，不解析 skill 内容。
一个「位置」(Location) = 一个 skills 根目录。分类子目录（如 ~/.hermes/skills/apple）并入它的 skills 根。

scope（性质）：
- user     用户级：~/.<agent>/skills（自己装的、自己能改）
- project  项目级：Desktop / Documents 等项目根目录下，项目里的 .<agent>/skills 或 skills/
- plugin   插件 / 市场 / 扩展缓存（由应用维护，只读）
- builtin  内置：builtin / bundled / optional-skills / skills-cursor / .app 包内 / ~/.local（只读）
- runtime  运行态：应用自己生成和管理的目录（工作区、bot、Library/Application Support，只读）
- suspect  疑似非 skill：路径里有 docs/（SKILL.md 可能只是文档）
- trash    废纸篓
- unknown  归不进以上任何一类

默认纳入：只有 user 和 project。其余需要用户在勾选页（P3）手动勾上。
缓存：结果存到 <data_dir>/discovery.json，日常直接读缓存；--rediscover 才重新遍历。
'''
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from . import config

SKILL_FILE = 'SKILL.md'
CACHE_VERSION = 3

USER = 'user'
PROJECT = 'project'
PLUGIN = 'plugin'
BUILTIN = 'builtin'
RUNTIME = 'runtime'
SUSPECT = 'suspect'
TRASH = 'trash'
UNKNOWN = 'unknown'

SCOPE_ORDER = [USER, PROJECT, PLUGIN, BUILTIN, RUNTIME, SUSPECT, UNKNOWN, TRASH]
SCOPE_LABELS = {
    USER: '用户级',
    PROJECT: '项目级',
    PLUGIN: '插件',
    BUILTIN: '内置',
    RUNTIME: '运行态',
    SUSPECT: '疑似非 skill',
    UNKNOWN: '未归类',
    TRASH: '废纸篓',
}
INCLUDE_BY_DEFAULT = {USER, PROJECT}
READONLY_SCOPES = {PLUGIN, BUILTIN, RUNTIME, TRASH}

# 已知 agent 的配置目录名；项目里出现这些目录名，就能判断 skill 属于哪个 agent
AGENT_DIRS = {
    '.claude', '.qoder', '.qoder-cn', '.qoder-cli', '.trae', '.trae-cn', '.trae-cn-enterprise',
    '.cursor', '.codex', '.agents', '.cline', '.gemini', '.codebuddy', '.copilot',
    '.windsurf', '.opencode', '.kimi', '.kimi-work', '.minimax', '.workbuddy', '.workbuddy-ai',
    '.qwen', '.qwenworkcn', '.lingma', '.hermes', '.mavis', '.openclaw', '.qclaw', '.grok',
    '.zcode', '.dsh',
}
# 同一个应用的多个目录名合并成一个 agent
AGENT_ALIASES = {
    'claude': 'claude-code',
    'qoder-cn': 'qoder',
    'qoder-cli': 'qoder',
    'trae-cn': 'trae',
    'trae-cn-enterprise': 'trae',
    'workbuddy-ai': 'workbuddy',
    'qwenworkcn': 'qwen',
    'kimi-work': 'kimi',
}

# 用户自己放项目的目录（home 下第一层，不区分大小写）。只有这里面的才算「项目级」
PROJECT_ROOTS = {
    'desktop', 'documents', 'developer', 'projects', 'project', 'code', 'dev', 'work',
    'workspace', 'workspaces', 'src', 'repos', 'github', 'git', 'gitlab', 'source',
}
# home 下的点目录里，出现这些层级说明是应用自己管理的运行态数据
_RUNTIME_SEGS = {
    'projects', 'bots', 'managed', 'data', 'owners', 'app-data', 'conversations', 'turns',
    'dispatches', '.autowonder', 'autowonder', 'scratch',
}
# home 下的点目录里，出现这些层级说明是应用自带的
_BUILTIN_SEGS = {
    'optional-skills', 'skills-cursor', 'hermes-agent', 'resources', 'design_libraries',
    'security-resources', 'examples',
}

# 遍历时直接跳过：体量大、不可能放 skill、缓存/测试临时目录，或者是我们自己的数据
_PRUNE = {
    '.git', 'node_modules', '.venv', 'venv', '__pycache__', '.pytest_cache',
    '.Trash', '.skill-manager', '.alma-snapshots', '.cache', '.npm', '.cargo', '.rustup',
    '.nvm', '.pyenv', '.gradle', '.m2', '.docker', '.oh-my-zsh', '.vscode',
    'Caches', 'Cache', 'Code Cache', 'GPUCache', 'Crashpad', 'target', 'dist', 'build',
    'Pictures', 'Music', 'Movies', 'Applications',
    'scratch', 'backups', 'logs', 'worktrees', 'site-packages', 'archive-v0', 'uv',
}
_PRUNE_PREFIX = ('pytest-of-', '.lynx-')  # .lynx-*：Lynx 写盘时留的临时目录（config.LYNX_TMP_PREFIX）
_DOC_DIRS = {'docs', 'doc', 'documentation'}


@dataclass
class Location:
    path: str                     # skills 根目录
    agent: str                    # 属于哪个应用
    scope: str                    # 性质，见模块说明
    count: int = 0                # 该根目录下（含分类子目录）skill 目录总数（含软链）
    unique: int = 0               # 按 realpath 去重后的数量
    readonly: bool = False        # 只读：只提示，不进修复队列
    include_default: bool = False # 勾选页默认是否纳入
    sample: list[str] = field(default_factory=list)  # 前几个 skill 目录名，供肉眼核对

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _agent_name(dirname: str) -> str:
    n = dirname.lstrip('.').lower()
    return AGENT_ALIASES.get(n, n)


def classify(location: str, home: str) -> tuple[str, str]:
    '''根据路径判断 (agent, scope)。纯函数，不碰磁盘。判断顺序见 scope 说明，先命中先返回。'''
    loc = os.path.normpath(location)
    h = os.path.normpath(home)
    parts = [p for p in loc.split(os.sep) if p]
    leaf = parts[-1] if parts else ''
    rel: Optional[list[str]] = None
    if loc != h and config.is_under(loc, h):
        rel = os.path.relpath(loc, h).split(os.sep)

    agent = 'unknown'
    home_level = False   # 在 home 下的点目录 / .config / Library 里，即应用自己的数据目录
    in_project_root = False
    if rel:
        first = rel[0]
        if first == '.Trash':
            return 'unknown', TRASH
        if first == '.config' and len(rel) > 1:
            agent, home_level = _agent_name(rel[1]), True
        elif first == '.local':
            agent, home_level = 'local', True
        elif first == 'Library' and len(rel) > 2 and rel[1] == 'Application Support':
            agent, home_level = rel[2].lower(), True
        elif first.startswith('.'):
            agent, home_level = _agent_name(first), True
        elif first.lower() in PROJECT_ROOTS:
            in_project_root = True
    if not home_level:
        for p in parts:
            if p in AGENT_DIRS:
                agent = _agent_name(p)
                break
    if 'doubao' in loc.lower():
        agent = 'doubao'

    names = rel if rel else parts
    low = [p.lower() for p in names]

    if any(p.endswith('.app') for p in parts):
        scope = BUILTIN
    elif any(p in _DOC_DIRS for p in low):
        scope = SUSPECT
    elif any('backup' in p for p in low):
        scope = SUSPECT   # 备份目录：里面的 SKILL.md 是历史副本，不是生效的 skill
    elif any(p == 'plugins' or p.startswith('plugin') or 'marketplace' in p or p == 'extensions' for p in low):
        scope = PLUGIN
    elif any(p.startswith(('builtin', '.builtin', 'bundled')) for p in low):
        scope = BUILTIN
    elif home_level and rel and (rel[0] == '.local' or any(p in _BUILTIN_SEGS for p in low)):
        scope = BUILTIN
    elif leaf == '.skills' or agent == 'doubao':
        scope = RUNTIME
    elif home_level and rel and (rel[0] == 'Library' or any(p in _RUNTIME_SEGS for p in low[1:])):
        scope = RUNTIME
    elif home_level and leaf == 'skills':
        scope = USER
    elif in_project_root and (leaf == 'skills' or 'skill' in leaf.lower() or any(p in AGENT_DIRS for p in parts)):
        scope = PROJECT
    elif rel and not home_level and not in_project_root:
        scope = RUNTIME   # home 下既不是点目录也不是项目根目录：应用自己生成的工作区
    else:
        scope = UNKNOWN
    if agent == 'unknown' and scope in (RUNTIME, SUSPECT) and rel and not in_project_root and not home_level:
        # home 下顶层的应用工作区：autowonder_workspaces_qoder_10052 -> qoder，Coze -> coze
        m = re.match(r'autowonder_workspaces_([a-z0-9]+)_\d+$', rel[0])
        if m:
            agent = m.group(1)
        elif 'backup' not in rel[0].lower():
            agent = _agent_name(rel[0])
    return agent, scope


def _root_of(location: str, home: str) -> str:
    '''分类子目录并入 skills 根：取 home 以下最外层名为 skills / .skills 的那一级。'''
    parts = location.split(os.sep)
    start = len(home.split(os.sep)) if config.is_under(location, home) else 0
    for i in range(start, len(parts)):
        if parts[i] in ('skills', '.skills'):
            return os.sep.join(parts[:i + 1])
    return location


def _walk(home: str, extra_roots: list[str]) -> dict[str, list[str]]:
    '''遍历，返回 {位置目录: [skill 目录, ...]}。找到 skill 目录后不再往里钻。'''
    found: dict[str, list[str]] = {}
    roots = [home] + [r for r in extra_roots if not config.is_under(r, home)]
    lib = os.path.join(home, 'Library')
    for root in roots:
        for cur, dirs, _files in os.walk(root):
            if cur == lib:
                # Library 体量很大，只看 Application Support（应用自己的数据）
                dirs[:] = [d for d in dirs if d == 'Application Support']
                continue
            keep: list[str] = []
            for d in sorted(dirs):
                if d in _PRUNE or d.startswith(_PRUNE_PREFIX):
                    continue
                full = os.path.join(cur, d)
                if os.path.isfile(os.path.join(full, SKILL_FILE)):
                    found.setdefault(cur, []).append(full)
                    continue
                keep.append(d)
            dirs[:] = keep
    return found


def cache_path():
    return config.data_dir() / 'discovery.json'


def load_cache(home: str) -> Optional[tuple[list[Location], dict[str, Any]]]:
    try:
        data = json.loads(cache_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get('version') != CACHE_VERSION or data.get('home') != home:
        return None
    try:
        locs = [Location(**d) for d in data.get('locations', [])]
    except TypeError:
        return None
    meta = {k: v for k, v in data.items() if k != 'locations'}
    meta['cached'] = True
    return locs, meta


def save_cache(meta: dict[str, Any], locs: list[Location]) -> None:
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {**meta, 'locations': [l.to_dict() for l in locs]}
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.discovery.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def discover(
    home: Optional[str] = None,
    refresh: bool = False,
    extra_roots: Optional[list[str]] = None,
) -> tuple[list[Location], dict[str, Any]]:
    '''发现并归类所有放 skill 的目录。有缓存且不 refresh 时直接读缓存。'''
    h = os.path.normpath(home or config.home())
    if not refresh:
        cached = load_cache(h)
        if cached:
            return cached
    t0 = time.time()
    grouped: dict[str, list[str]] = {}
    for loc, dirs in _walk(h, extra_roots or []).items():
        grouped.setdefault(_root_of(loc, h), []).extend(dirs)
    locs: list[Location] = []
    for root, dirs in grouped.items():
        agent, scope = classify(root, h)
        locs.append(Location(
            path=root,
            agent=agent,
            scope=scope,
            count=len(dirs),
            unique=len({os.path.realpath(d) for d in dirs}),
            readonly=scope in READONLY_SCOPES,
            include_default=scope in INCLUDE_BY_DEFAULT,
            sample=sorted(os.path.basename(d) for d in dirs)[:3],
        ))
    locs.sort(key=lambda l: (SCOPE_ORDER.index(l.scope), l.agent, l.path))
    meta: dict[str, Any] = {
        'version': CACHE_VERSION,
        'home': h,
        'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'elapsed_s': round(time.time() - t0, 1),
        'total_dirs': len(locs),
        'total_skills': sum(l.unique for l in locs),
        'cached': False,
    }
    save_cache(meta, locs)
    return locs, meta


def _short(path: str, home: str) -> str:
    if path != home and config.is_under(path, home):
        return '~' + path[len(home):]
    return path


def render_discovery(locs: list[Location], meta: dict[str, Any], verbose: bool = False) -> str:
    '''默认只逐条展开默认纳入的两类，其余按应用汇总；verbose=True 全部逐条展开。'''
    home = meta.get('home') or config.home()
    lines: list[str] = []
    if meta.get('cached'):
        src = '读自缓存（生成于 %s）' % meta.get('generated_at', '?')
    else:
        src = '刚完成全盘扫描，耗时 %.1fs' % meta.get('elapsed_s', 0)
    lines.append('发现 %d 个目录、%d 个 skill（按真实路径去重）· %s' % (
        len(locs), sum(l.unique for l in locs), src))
    lines.append('☑ = 默认纳入，☐ = 默认不纳入。分类不对请告诉我。--rediscover 重新全盘发现，--discover-full 逐条展开全部。')
    for scope in SCOPE_ORDER:
        group = [l for l in locs if l.scope == scope]
        if not group:
            continue
        tags = ['默认纳入' if scope in INCLUDE_BY_DEFAULT else '默认不纳入']
        if scope in READONLY_SCOPES:
            tags.append('只读')
        lines.append('')
        lines.append('【%s】%d 个目录 · %d 个 skill · %s' % (
            SCOPE_LABELS[scope], len(group), sum(l.unique for l in group), '、'.join(tags)))
        if verbose or scope in INCLUDE_BY_DEFAULT:
            for l in group:
                mark = '☑' if l.include_default else '☐'
                extra = ' (含 %d 个软链/重复路径)' % (l.count - l.unique) if l.count > l.unique else ''
                lines.append('  %s %-12s %4d  %s%s' % (mark, l.agent, l.unique, _short(l.path, home), extra))
        else:
            by_agent: dict[str, list[int]] = {}
            for l in group:
                d = by_agent.setdefault(l.agent, [0, 0])
                d[0] += 1
                d[1] += l.unique
            for a, (nd, ns) in sorted(by_agent.items(), key=lambda kv: -kv[1][1]):
                lines.append('  ☐ %-12s %4d  %d 个目录' % (a, ns, nd))
    agents: dict[str, int] = {}
    for l in locs:
        agents[l.agent] = agents.get(l.agent, 0) + l.unique
    lines.append('')
    lines.append('按应用汇总：' + '，'.join('%s %d' % (a, n) for a, n in sorted(agents.items(), key=lambda kv: -kv[1])))
    return '\n'.join(lines)
