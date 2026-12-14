'''调用记录采集：回答「这个 skill 被谁、何时调用过」。

只读本机已有的历史文件，不联网。把多个 agent 的调用痕迹聚合成一份
`{skill名: usage}`，再由 engine 按名字匹配挂到对应 Skill 上。

每个 agent 一个独立适配器，互不依赖：一个解析失败不影响其他来源（collect_all 里
逐个 try/except）。按判定依据分三类，置信度不同，界面应分开展示（见 usage 结构里的
confidence 字段）：

- CONFIRMED（结构化）：该 agent 有专门的文件读取工具，或直接给出 skill 名的专用工具，
  参数里有结构化依据，直接判定「读取/调用了某个 skill」。
    - Claude Code：~/.claude/projects/**/*.jsonl，assistant 消息里 tool_use 且
      name=="Skill"，input.skill 直接就是 skill 名。
    - 豆包 Agent 模式：.doubao/agent_mode/workspace/.sessions/<session>/agents/<agent>/
      system/trajectory.jsonl，assistant 的 tool_calls 里 function.name 是读取类工具
      （Read 等），function.arguments.file_path 以 SKILL.md 结尾，取其上一级目录名。
    - Hermes：~/.hermes/state.db（sqlite），messages.tool_calls 结构化 JSON，分两种信号：
      function.name=="skill_view" 时 arguments.name 直接就是 skill 名（比路径判定更强，
      不需要反推目录名）；function.name=="read_file" 时 arguments.path 以 SKILL.md 结尾，
      取上一级目录名——但 read_file 也会读非 skill 文件（如 config.yaml），必须先过滤
      路径后缀再采信。
    - Cline：~/.cline/data/sessions/<session>/<session>.messages.json，assistant 消息里
      tool_use name=="read_files"，input.files[].path 以 SKILL.md 结尾，取上一级目录名。
- SUSPECTED（命令文本扫描）：该 agent 没有专门的文件读取工具，只有通用 shell 执行，
  只能对命令字符串做正则扫描「有没有提到某个 skill 的 SKILL.md 路径」——不代表确认
  读取了内容（可能只是 ls/grep 到路径，或者命令里是未展开的 shell 变量比如 $d，会被
  误判成一个不存在的"skill 名"，但因为 annotate_usage 按真实 skill 名精确匹配，这类
  死键不会污染到任何真实 skill 上），也可能因为命令被转义/变形而漏检。
    - Codex：~/.codex/sessions/**/*.jsonl，payload.type=="function_call" 且
      name=="exec_command"，扫 arguments.cmd。
    - zcode：~/.zcode/cli/rollout/*.jsonl，response.toolCalls 里 name 是 Bash 类，
      扫 input.command。
    - Hermes：同一份 messages.tool_calls 里 function.name 为 terminal/search_files 等
      通用执行类工具时，退化成文本扫描 arguments 里的 command/pattern 字段。
    - Cline：同一份 messages.json 里 tool_use name=="run_commands"，扫
      input.commands[] 里每条命令字符串。

还有一种更弱的 CONTENT_MATCH 模式（已发现但暂不实现）：某些 skill 的 SKILL.md 里写明
"不要直接读文件，用 <cli> skills read <name> 取内容"（如 Hermes 下的 lark-cli），这种
调用在工具参数里完全不出现文件路径或 skill 名，只有 terminal 工具的输出内容恰好等于
某个已知 SKILL.md 的正文——要检测只能拿已知 skill 内容去匹配工具输出，成本和误判率都
比前两种高，先记录这个模式，不纳入这批实现。

其他 agent（Cursor / Copilot 等）历史存储是 sqlite，已探查过 schema：Copilot 的
turns/forge_trajectory_events 两张关键表里 SKILL.md 命中数为 0（真实没有痕迹，不是
解析不到），Cline 的 sessions.db/tasks.db 两个库也没有相关表——这些已确认没有可用
信号，不必再适配。有新的稳定格式再补适配器——新增一个 agent 只需要在 _ADAPTERS 里
登记一个采集函数，collect_all/annotate_usage 不用改。

usage 结构（挂在 Skill.usage 上，collect_all 的返回值）：
    {
        "count": int,           # 历史被调用总次数（所有来源合计）
        "last_at": str | None,  # 最近一次调用时间（ISO）
        "confidence": "confirmed" | "suspected",  # 任一来源 confirmed 就算 confirmed
        "sources": {agent: {"count": int, "confidence": str}},  # 按来源拆开的明细
        "history": [            # 最近 N 次明细，倒序（新的在前）
            {"at": "...", "project": "...", "entrypoint": "...", "agent": "...", "confidence": "..."},
            ...
        ],
    }
'''
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import datetime
from pathlib import Path
from typing import Any, Optional

# 明细最多保留多少条，避免把几 MB 的时间线全塞进接口
HISTORY_LIMIT = 20

CONFIRMED = 'confirmed'
SUSPECTED = 'suspected'


# ---------------- Claude Code（结构化：专用 Skill 工具，置信度 confirmed） ----------------

def claude_projects_dir(home: str) -> Path:
    return Path(home, '.claude', 'projects')


# ---------------- 按文件缓存解析结果（Claude / 豆包 / Codex / zcode / Cline 共用） ----------------
# 引擎是常驻进程，每次扫描都会重新汇总调用记录。会话文件大多是历史、不会再变：按 (mtime, 大小) 记下每个文件
# 解析出的事件，没变过的直接复用，只重新解析新增和被追加的文件。
# Hermes 是 sqlite（写入可能只落在 -wal 文件里，主库 mtime 不一定变），本身也只要几毫秒，不走这个缓存。
_FILE_CACHE: dict[str, dict[str, tuple[tuple[int, int], list]]] = {}
_log = logging.getLogger('lynx.usage')
# 最近一次 collect_all 里记录读不全的应用（某个文件解析失败、整个适配器出错）。这些应用不能下「从没用过」的结论
_FAILED: set[str] = set()


def _cached_events(kind: str, paths, parse) -> list:
    '''逐个文件：签名没变就复用上次的事件，变了或是新文件再 parse(p)。读不了的文件跳过、不缓存。
    每次按这次找到的文件重建表，删掉的会话文件不会一直留在内存里。'''
    old = _FILE_CACHE.get(kind, {})
    new: dict[str, tuple[tuple[int, int], list]] = {}
    out: list = []
    for p in paths:
        key = str(p)
        try:
            st = os.stat(p)  # 先取签名再读：读的过程中文件被追加，下次签名对不上会重新解析，不会漏
        except OSError:
            continue
        sig = (st.st_mtime_ns, st.st_size)
        hit = old.get(key)
        if hit is not None and hit[0] == sig:
            events = hit[1]
        else:
            try:
                events = list(parse(p))
            except OSError:
                continue
            except Exception as e:  # 格式变了、有坏行：只跳过这一个文件（不缓存，下次重试），并记下这个应用的记录不完整
                _FAILED.add(kind)
                _log.warning('解析调用记录失败，已跳过：%s（%s: %s）', p, type(e).__name__, e)
                continue
        for e in events:  # 记下每条记录来自哪个会话文件，界面可以在 Finder 里显示它
            if isinstance(e, tuple) and len(e) >= 2 and isinstance(e[1], dict):
                e[1].setdefault('file', key)
        new[key] = (sig, events)
        out.extend(events)
    _FILE_CACHE[kind] = new
    return out


def _jsonl_objs(p: Path, *needles: str):
    '''逐行产出 jsonl 里解析后的对象。只解析同时含全部 needles 的行，跳过其余，避免整份 json.loads。'''
    with open(p, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if not all(n in line for n in needles):
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):  # 一行 `[1, "Skill"]` 这种不是对象的坏行直接跳过，不能让整个文件作废
                yield obj


def _skill_calls(home: str):
    '''提取 Claude 历史里所有 skill 调用，产出 (skill名, {at, project, entrypoint})。'''
    root = claude_projects_dir(home)
    if not root.is_dir():
        return []
    return _cached_events('claude-code', root.rglob('*.jsonl'), lambda p: _claude_file(p))


def _claude_file(p: Path):
    '''单个 Claude 会话文件里的 skill 调用。'''
    for obj in _jsonl_objs(p, '"Skill"'):
        content = (obj.get('message') or {}).get('content')
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get('type') != 'tool_use' or block.get('name') != 'Skill':
                continue
            inp = block.get('input') or {}
            name = inp.get('skill') if isinstance(inp, dict) else None
            if not isinstance(name, str) or not name:
                continue
            at = obj.get('timestamp') or ''
            yield name, {
                'at': at,
                'project': _short_cwd(obj.get('cwd') or ''),
                'entrypoint': obj.get('entrypoint') or '',
            }


def _short_cwd(cwd: str) -> str:
    '''把 cwd 压成最后一个路径段，避免暴露完整用户路径。'''
    return os.path.basename(cwd.rstrip('/')) or cwd


def collect_claude(home: str) -> dict[str, dict[str, Any]]:
    '''聚合 Claude Code 的调用记录。返回 {skill名: usage}。'''
    out: dict[str, dict[str, Any]] = {}
    for name, ev in _skill_calls(home):
        entry = out.setdefault(name, {'count': 0, 'last_at': None, 'history': []})
        entry['count'] += 1
        if not entry['last_at'] or (ev['at'] and ev['at'] > entry['last_at']):
            entry['last_at'] = ev['at']
        entry['history'].append(ev)
    # 明细倒序（新的在前）+ 截断
    for entry in out.values():
        entry['history'].sort(key=lambda e: e['at'], reverse=True)
        del entry['history'][HISTORY_LIMIT:]
    return out


# ---------------- 豆包 Agent 模式（结构化：Read 工具 + file_path，置信度 confirmed） ----------------

_READ_TOOL_NAMES = {'Read', 'read_file', 'view_file'}


def doubao_sessions_dir(home: str) -> Path:
    return Path(
        home, 'Library', 'Application Support', 'Doubao', 'Default',
        '.doubao', 'agent_mode', 'workspace', '.sessions',
    )


def _doubao_calls(home: str):
    '''产出 (skill目录名, {at, project, entrypoint})。判定依据：assistant 的 tool_calls 里
    有读取类工具（Read 等）读取了某个 .../<skill名>/SKILL.md——不是文本里提到 SKILL.md
    就算（工具执行结果里可能只是扫描报告提到这个路径，那不算调用）。'''
    root = doubao_sessions_dir(home)
    if not root.is_dir():
        return []
    return _cached_events('doubao', root.glob('*/agents/*/system/trajectory.jsonl'), lambda p: _doubao_file(p))


def _ms_iso(v) -> str:
    """epoch 毫秒（cline 的 'ts' 字段）转成 ISO；无效返回空串。"""
    try:
        n = int(v)
    except (TypeError, ValueError):
        return ''
    if n <= 0:
        return ''
    try:
        return datetime.datetime.utcfromtimestamp(n / 1000).strftime('%Y-%m-%dT%H:%M:%SZ')
    except (OverflowError, OSError, ValueError):
        return ''


def _doubao_session_time(p: Path) -> str:
    """豆包 trajectory.jsonl 的事件不带时间戳，30 天窗口全靠这里兜底。

    优先取同目录 assignment.md 的 `Created:`（会话开始时间，ISO）。取不到再退到
    trajectory.jsonl 自身的 mtime（会话最后写入）。两者都是近似——调用发生在会话中间——
    但方向保守：assignment.md 的 Created 只会把调用算旧，不会把旧的算成新的。
    """
    am = p.with_name('assignment.md')
    if am.is_file():
        try:
            m = re.search(r'Created:\s*(\S+)', am.read_text(encoding='utf-8', errors='replace'))
            if m:
                return m.group(1)
        except OSError:
            pass
    try:
        return datetime.datetime.utcfromtimestamp(p.stat().st_mtime).strftime('%Y-%m-%dT%H:%M:%SZ')
    except OSError:
        return ''


def _doubao_file(p: Path):
    # 路径形如 .../.sessions/<session_id>/agents/<agent_id>/system/trajectory.jsonl
    # 事件没有时间字段，用会话时间兜底（见 _doubao_session_time）
    sess_at = _doubao_session_time(p)
    parts = p.parts
    session, agent = '', ''
    try:
        sess_idx = parts.index('.sessions')
        session = parts[sess_idx + 1]
        agent = parts[sess_idx + 3]
    except (ValueError, IndexError):
        pass
    for obj in _jsonl_objs(p, 'SKILL.md', '"tool_calls"'):
        if obj.get('role') != 'assistant':
            continue
        for tc in obj.get('tool_calls') or []:
            fn = tc.get('function') or {}
            if fn.get('name') not in _READ_TOOL_NAMES:
                continue
            args = fn.get('arguments')
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    continue
            if not isinstance(args, dict):
                continue
            file_path = args.get('file_path') or args.get('path') or args.get('file')
            if not isinstance(file_path, str) or not file_path.endswith('SKILL.md'):
                continue
            name = os.path.basename(os.path.dirname(file_path))
            if not name:
                continue
            yield name, {
                'at': obj.get('timestamp') or obj.get('ts') or sess_at,
                'project': session,
                'entrypoint': agent,
            }


def collect_doubao(home: str) -> dict[str, dict[str, Any]]:
    '''聚合豆包 Agent 模式的调用记录。返回 {skill目录名: usage}，confidence=confirmed。'''
    out: dict[str, dict[str, Any]] = {}
    for name, ev in _doubao_calls(home):
        entry = out.setdefault(name, {'count': 0, 'last_at': None, 'history': [], 'confidence': CONFIRMED})
        entry['count'] += 1
        if ev['at'] and (not entry['last_at'] or ev['at'] > entry['last_at']):
            entry['last_at'] = ev['at']
        entry['history'].append(ev)
    for entry in out.values():
        entry['history'].sort(key=lambda e: e['at'], reverse=True)
        del entry['history'][HISTORY_LIMIT:]
    return out


# ---------------- 命令文本扫描共用工具（Codex / zcode / Hermes-terminal / Cline-run_commands） ----------------
# 这些来源没有专门的文件读取工具（或同时混有通用执行类工具），只能对命令字符串做正则
# 扫描，命中「提到某个 skill 的 SKILL.md 路径」不代表确认读取了内容。标记为 suspected，
# 与 confirmed 来源分开看。

_SKILL_MD_RE = re.compile(r'''([^/\s'"\\]+)/SKILL\.md''')


def _scan_cmd_for_skills(cmd: str) -> set[str]:
    return {m.group(1) for m in _SKILL_MD_RE.finditer(cmd)}


def _collect_command_scan(events) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, ev in events:
        entry = out.setdefault(name, {'count': 0, 'last_at': None, 'history': [], 'confidence': SUSPECTED})
        entry['count'] += 1
        if ev['at'] and (not entry['last_at'] or ev['at'] > entry['last_at']):
            entry['last_at'] = ev['at']
        entry['history'].append(ev)
    for entry in out.values():
        entry['history'].sort(key=lambda e: e['at'], reverse=True)
        del entry['history'][HISTORY_LIMIT:]
    return out


def _collect_structured(events) -> dict[str, dict[str, Any]]:
    '''结构化来源的通用聚合：events 产出 (skill名, ev)，ev 不含 confidence（由调用方统一标 confirmed）。'''
    out: dict[str, dict[str, Any]] = {}
    for name, ev in events:
        entry = out.setdefault(name, {'count': 0, 'last_at': None, 'history': [], 'confidence': CONFIRMED})
        entry['count'] += 1
        if ev['at'] and (not entry['last_at'] or ev['at'] > entry['last_at']):
            entry['last_at'] = ev['at']
        entry['history'].append(ev)
    for entry in out.values():
        entry['history'].sort(key=lambda e: e['at'], reverse=True)
        del entry['history'][HISTORY_LIMIT:]
    return out


# ---------------- Codex（命令文本扫描，置信度 suspected） ----------------

def codex_sessions_dir(home: str) -> Path:
    return Path(home, '.codex', 'sessions')


def _codex_calls(home: str):
    root = codex_sessions_dir(home)
    if not root.is_dir():
        return []
    return _cached_events('codex', root.rglob('*.jsonl'), lambda p: _codex_file(p))


def _codex_file(p: Path):
    for obj in _jsonl_objs(p, 'SKILL.md', '"function_call"'):
        payload = obj.get('payload') or {}
        if payload.get('type') != 'function_call' or payload.get('name') != 'exec_command':
            continue
        args_raw = payload.get('arguments')
        args: Optional[dict] = None
        if isinstance(args_raw, str):
            try:
                args = json.loads(args_raw)
            except ValueError:
                continue
        elif isinstance(args_raw, dict):
            args = args_raw
        if not isinstance(args, dict):
            continue
        cmd = args.get('cmd') or args.get('command') or ''
        if not isinstance(cmd, str):
            continue
        for name in _scan_cmd_for_skills(cmd):
            yield name, {
                'at': obj.get('timestamp') or '',
                'project': '',
                'entrypoint': 'exec_command',
            }


def collect_codex(home: str) -> dict[str, dict[str, Any]]:
    '''聚合 Codex 的调用记录（命令文本扫描）。返回 {skill目录名: usage}，confidence=suspected。'''
    return _collect_command_scan(_codex_calls(home))


# ---------------- zcode（命令文本扫描，置信度 suspected） ----------------

def zcode_rollout_dir(home: str) -> Path:
    return Path(home, '.zcode', 'cli', 'rollout')


def _zcode_calls(home: str):
    root = zcode_rollout_dir(home)
    if not root.is_dir():
        return []
    return _cached_events('zcode', root.glob('*.jsonl'), lambda p: _zcode_file(p))


def _zcode_file(p: Path):
    for obj in _jsonl_objs(p, 'SKILL.md', '"toolCalls"'):
        resp = obj.get('response') or {}
        for tc in resp.get('toolCalls') or []:
            if tc.get('name') not in ('Bash', 'bash', 'shell'):
                continue
            inp = tc.get('input') or {}
            cmd = inp.get('command') if isinstance(inp, dict) else None
            if not isinstance(cmd, str):
                continue
            for name in _scan_cmd_for_skills(cmd):
                yield name, {
                    'at': obj.get('completedAt') or obj.get('startedAt') or '',
                    'project': '',
                    'entrypoint': 'Bash',
                }


def collect_zcode(home: str) -> dict[str, dict[str, Any]]:
    '''聚合 zcode 的调用记录（命令文本扫描）。返回 {skill目录名: usage}，confidence=suspected。'''
    return _collect_command_scan(_zcode_calls(home))


# ---------------- Hermes（sqlite，结构化 skill_view/read_file=confirmed，terminal/search_files=suspected） ----------------

_HERMES_READ_TOOL_NAMES = {'read_file', 'view_file', 'Read'}
_HERMES_COMMAND_TOOL_NAMES = {'terminal', 'search_files'}


def hermes_state_db(home: str) -> Path:
    return Path(home, '.hermes', 'state.db')


def _hermes_ts_to_iso(ts: Any) -> str:
    '''Hermes 的 timestamp 是 unix 秒（float），统一转成 ISO 8601，和其他来源的格式对齐。'''
    if ts is None:
        return ''
    try:
        import datetime
        return datetime.datetime.utcfromtimestamp(float(ts)).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    except (TypeError, ValueError, OSError):
        return ''


def _hermes_calls(home: str):
    '''产出 (skill名或目录名, {at, project, entrypoint}, confidence)。三种信号按置信度降序：
    skill_view.arguments.name 直接给出 skill 名（最强，不需要反推）；read_file 类工具
    的 arguments.path 以 SKILL.md 结尾（结构化但要先过滤非 skill 文件）；terminal/
    search_files 退化成命令文本扫描（弱信号）。'''
    db_path = hermes_state_db(home)
    if not db_path.is_file():
        return
    hermes_file = str(db_path)  # Hermes 没有单独的会话文件，记录都在这个数据库里
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    try:
        cur = con.execute(
            "SELECT session_id, tool_calls, timestamp FROM messages "
            "WHERE role='assistant' AND tool_calls IS NOT NULL AND tool_calls != '' "
            "AND (tool_calls LIKE '%SKILL.md%' OR tool_calls LIKE '%skill_view%')"
        )
        for session_id, tool_calls_raw, ts in cur:
            if not tool_calls_raw:
                continue
            try:
                tool_calls = json.loads(tool_calls_raw)
            except (ValueError, TypeError):
                continue
            if not isinstance(tool_calls, list):
                continue
            at = _hermes_ts_to_iso(ts)
            for tc in tool_calls:
                fn = (tc.get('function') or {}) if isinstance(tc, dict) else {}
                fname = fn.get('name')
                args_raw = fn.get('arguments')
                args: Optional[dict] = None
                if isinstance(args_raw, str):
                    try:
                        args = json.loads(args_raw)
                    except (ValueError, TypeError):
                        args = None
                elif isinstance(args_raw, dict):
                    args = args_raw
                if not isinstance(args, dict):
                    continue
                if fname == 'skill_view':
                    name = args.get('name')
                    if isinstance(name, str) and name:
                        yield name, {'at': at, 'project': session_id, 'file': hermes_file, 'entrypoint': 'skill_view'}, CONFIRMED
                elif fname in _HERMES_READ_TOOL_NAMES:
                    path = args.get('path') or args.get('file_path')
                    if isinstance(path, str) and path.endswith('SKILL.md'):
                        name = os.path.basename(os.path.dirname(path))
                        if name:
                            yield name, {'at': at, 'project': session_id, 'file': hermes_file, 'entrypoint': fname}, CONFIRMED
                elif fname in _HERMES_COMMAND_TOOL_NAMES:
                    text = args.get('command') or args.get('pattern') or ''
                    if isinstance(text, str):
                        for name in _scan_cmd_for_skills(text):
                            yield name, {'at': at, 'project': session_id, 'file': hermes_file, 'entrypoint': fname}, SUSPECTED
    finally:
        con.close()


def collect_hermes(home: str) -> dict[str, dict[str, Any]]:
    '''聚合 Hermes 的调用记录。混合置信度：skill_view/read_file 为 confirmed，
    terminal/search_files 文本扫描为 suspected，各自独立聚合后再按名字合并。'''
    confirmed_events = []
    suspected_events = []
    for name, ev, conf in _hermes_calls(home):
        if conf == CONFIRMED:
            confirmed_events.append((name, ev))
        else:
            suspected_events.append((name, ev))
    confirmed = _collect_structured(confirmed_events)
    suspected = _collect_command_scan(suspected_events)
    out: dict[str, dict[str, Any]] = {}
    for name, entry in confirmed.items():
        out[name] = entry
    for name, entry in suspected.items():
        if name in out:
            out[name]['count'] += entry['count']
            out[name]['history'].extend(entry['history'])
            if entry.get('last_at') and (not out[name]['last_at'] or entry['last_at'] > out[name]['last_at']):
                out[name]['last_at'] = entry['last_at']
        else:
            out[name] = entry
    for entry in out.values():
        entry['history'].sort(key=lambda e: e.get('at') or '', reverse=True)
        del entry['history'][HISTORY_LIMIT:]
    return out


# ---------------- Cline（JSON 会话文件，read_files=confirmed，run_commands=suspected） ----------------

def cline_sessions_dir(home: str) -> Path:
    return Path(home, '.cline', 'data', 'sessions')


def _cline_calls(home: str):
    '''产出 (skill目录名, {at, project, entrypoint}, confidence)。read_files.input.files[].path
    以 SKILL.md 结尾为 confirmed；run_commands.input.commands[] 的命令文本扫描为 suspected。'''
    root = cline_sessions_dir(home)
    if not root.is_dir():
        return []
    return _cached_events('cline', root.glob('*/*.messages.json'), lambda p: _cline_file(p))


def _cline_file(p: Path):
    with open(p, encoding='utf-8', errors='replace') as fh:
        try:
            data = json.load(fh)
        except ValueError:
            return  # 写到一半的 JSON：本次按没有记录处理，文件写完签名一变会重新解析
    session_id = data.get('sessionId') or p.stem
    msgs = data.get('messages') or []
    if not isinstance(msgs, list):
        return
    for m in msgs:
        if not isinstance(m, dict) or m.get('role') != 'assistant':
            continue
        content = m.get('content')
        if not isinstance(content, list):
            continue
        at = _ms_iso(m.get('ts')) or m.get('timestamp') or m.get('at') or ''
        for block in content:
            if not isinstance(block, dict) or block.get('type') != 'tool_use':
                continue
            bname = block.get('name')
            inp = block.get('input') or {}
            if bname == 'read_files':
                for fobj in inp.get('files') or []:
                    path = fobj.get('path') if isinstance(fobj, dict) else None
                    if isinstance(path, str) and path.endswith('SKILL.md'):
                        name = os.path.basename(os.path.dirname(path))
                        if name:
                            yield name, {'at': at, 'project': session_id, 'entrypoint': 'read_files'}, CONFIRMED
            elif bname == 'run_commands':
                for cmd in inp.get('commands') or []:
                    if isinstance(cmd, str):
                        for name in _scan_cmd_for_skills(cmd):
                            yield name, {'at': at, 'project': session_id, 'entrypoint': 'run_commands'}, SUSPECTED


def collect_cline(home: str) -> dict[str, dict[str, Any]]:
    '''聚合 Cline 的调用记录。混合置信度，同 collect_hermes 的合并方式。'''
    confirmed_events = []
    suspected_events = []
    for name, ev, conf in _cline_calls(home):
        if conf == CONFIRMED:
            confirmed_events.append((name, ev))
        else:
            suspected_events.append((name, ev))
    confirmed = _collect_structured(confirmed_events)
    suspected = _collect_command_scan(suspected_events)
    out: dict[str, dict[str, Any]] = {}
    for name, entry in confirmed.items():
        out[name] = entry
    for name, entry in suspected.items():
        if name in out:
            out[name]['count'] += entry['count']
            out[name]['history'].extend(entry['history'])
            if entry.get('last_at') and (not out[name]['last_at'] or entry['last_at'] > out[name]['last_at']):
                out[name]['last_at'] = entry['last_at']
        else:
            out[name] = entry
    for entry in out.values():
        entry['history'].sort(key=lambda e: e.get('at') or '', reverse=True)
        del entry['history'][HISTORY_LIMIT:]
    return out


# ---------------- 汇总：登记一个 agent = 在这里加一行 ----------------

_ADAPTERS: dict[str, Any] = {
    'claude-code': collect_claude,
    'doubao': collect_doubao,
    'codex': collect_codex,
    'zcode': collect_zcode,
    'hermes': collect_hermes,
    'cline': collect_cline,
}
# 能读到调用历史的应用：只有这些应用里的 skill 才能判断「从没用过」
TRACKED_AGENTS = frozenset(_ADAPTERS)


def session_roots(home: str) -> list[str]:
    '''各应用存会话记录的目录：「在 Finder 中显示」只放行这些目录下的文件。'''
    return [str(claude_projects_dir(home)), str(doubao_sessions_dir(home)), str(codex_sessions_dir(home)),
            str(zcode_rollout_dir(home)), str(hermes_state_db(home).parent), str(cline_sessions_dir(home))]


def failed_agents() -> frozenset:
    '''最近一次 collect_all 里调用记录读不全的应用。'''
    return frozenset(_FAILED)


def _merge(target: dict[str, dict[str, Any]], source: dict[str, dict[str, Any]], agent: str) -> None:
    for name, entry in source.items():
        dest = target.setdefault(
            name,
            {'count': 0, 'last_at': None, 'history': [], 'confidence': SUSPECTED, 'sources': {}},
        )
        dest['count'] += entry['count']
        if entry.get('last_at') and (not dest['last_at'] or entry['last_at'] > dest['last_at']):
            dest['last_at'] = entry['last_at']
        conf = entry.get('confidence', CONFIRMED)
        if conf == CONFIRMED:
            dest['confidence'] = CONFIRMED  # 任一来源 confirmed，整体就按 confirmed 处理
        for ev in entry.get('history', []):
            ev = dict(ev)
            ev['agent'] = agent
            ev['confidence'] = conf
            dest['history'].append(ev)
        dest['sources'][agent] = {'count': entry['count'], 'confidence': conf, 'last_at': entry.get('last_at')}


def _collect(home: str) -> dict[str, dict[str, Any]]:
    '''汇总所有 agent 的调用记录，history 不做整体截断（每个应用各自最多 HISTORY_LIMIT 条）。
    每个适配器独立运行，单个解析失败（权限/格式变化等）不影响其他来源——不能因为一个 agent 的历史格式变了
    就让全部调用记录消失。读不全的应用记进 _FAILED（见 failed_agents），对它们不下「从没用过」的结论。'''
    out: dict[str, dict[str, Any]] = {}
    _FAILED.clear()
    for agent, fn in _ADAPTERS.items():
        try:
            _merge(out, fn(home), agent)
        except Exception as e:
            _FAILED.add(agent)
            _log.warning('读取 %s 的调用记录失败，已跳过：%s: %s', agent, type(e).__name__, e)
            continue
    for entry in out.values():
        entry['history'].sort(key=lambda e: e.get('at') or '', reverse=True)
    return out


def collect_all(home: str) -> dict[str, dict[str, Any]]:
    '''汇总所有 agent 的调用记录，每个 skill 名最多保留 HISTORY_LIMIT 条最近的记录。'''
    out = _collect(home)
    for entry in out.values():
        del entry['history'][HISTORY_LIMIT:]
    return out


def _skill_agents(s, home: str) -> set:
    '''这个 skill 装在哪些应用里：卡片本身、归并掉的同内容副本、指向它的软链（按路径判断属于哪个应用）。'''
    from .discovery import classify
    agents = {s.agent or s.source}
    links = list(getattr(s, 'alias_entries', None) or [])
    for inst in getattr(s, 'installs', None) or []:
        agents.add(inst.get('agent') or inst.get('source') or '')
        links += inst.get('aliases') or []
    for a in links:
        if a.get('path'):
            agents.add(classify(a['path'], home)[0])
    return agents


def _for_agents(entry: dict[str, Any], agents: set) -> Optional[dict[str, Any]]:
    '''只留 agents 里这些应用的调用记录；一条都没有返回 None。'''
    if not agents <= TRACKED_AGENTS:
        # 有一处装在读不到调用历史的应用里（或几个应用共用的目录）：不知道记录是不是它的，照旧按名字算，
        # 免得把实际在用的误判成「从没用过」
        out = dict(entry)
        out['history'] = entry['history'][:HISTORY_LIMIT]
        return out
    srcs = {a: v for a, v in (entry.get('sources') or {}).items() if a in agents}
    if not srcs:
        return None
    lasts = [v['last_at'] for v in srcs.values() if v.get('last_at')]
    return {
        'count': sum(v['count'] for v in srcs.values()),
        'last_at': max(lasts) if lasts else None,
        'history': [e for e in entry['history'] if e.get('agent') in srcs][:HISTORY_LIMIT],
        'confidence': CONFIRMED if any(v.get('confidence') == CONFIRMED for v in srcs.values()) else SUSPECTED,
        'sources': srcs,
    }


def annotate_usage(skills: list, home: str) -> None:
    '''把调用记录挂到 Skill 上：按 frontmatter name 或目录名匹配，而且只算这个 skill 所在应用的记录——
    codex 里一个没用过的 pdf 不能挂上 Claude 里 pdf 的调用记录，否则永远不会被报「从没用过」。'''
    usage = _collect(home)
    if not usage:
        return
    for s in skills:
        if s.link_broken:
            continue
        dirname = os.path.basename(s.path.rstrip('/'))
        agents = None
        for key in dict.fromkeys((s.name, dirname)):
            entry = usage.get(key)
            if not entry:
                continue
            if agents is None:
                agents = _skill_agents(s, home)
            entry = _for_agents(entry, agents)
            if entry:
                s.usage = entry
                break
