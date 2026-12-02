'''调用记录采集：回答「这个 skill 被谁、何时调用过」。

只读本机已有的历史文件，不联网。把多个 agent 的调用痕迹聚合成一份
`{skill名: usage}`，再由 engine 按名字匹配挂到对应 Skill 上。

数据源（可扩展）：
- Claude Code：`~/.claude/projects/**/*.jsonl`，assistant 消息里的
  `tool_use` 且 `name == "Skill"`，`input.skill` 是 skill 名，外层带 `timestamp`、
  `cwd`（项目路径）、`entrypoint`。
- 其他 agent（Codex / OpenCode …）：已实测其历史库里没有可稳定解析的
  skill 调用痕迹，暂不实现；将来有稳定格式再补适配器。

usage 结构：
    {
        "count": int,           # 历史被调用总次数
        "last_at": str | None,  # 最近一次调用时间（ISO）
        "history": [            # 最近 N 次明细，倒序（新的在前）
            {"at": "...", "project": "...", "entrypoint": "..."},
            ...
        ],
    }
'''
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

# 明细最多保留多少条，避免把几 MB 的时间线全塞进接口
HISTORY_LIMIT = 20


def claude_projects_dir(home: str) -> Path:
    return Path(home, '.claude', 'projects')


def _iter_jsonl(root: Path):
    '''逐行产出 (jsonl 文件路径, 解析后的对象)。只解析含 "Skill" 的行，跳过其余。'''
    if not root.is_dir():
        return
    for p in root.rglob('*.jsonl'):
        try:
            with open(p, encoding='utf-8', errors='replace') as fh:
                for line in fh:
                    if '"Skill"' not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    yield p, obj
        except OSError:
            continue


def _skill_calls(home: str):
    '''提取 Claude 历史里所有 skill 调用，产出 (skill名, {at, project, entrypoint})。'''
    root = claude_projects_dir(home)
    for p, obj in _iter_jsonl(root):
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


def collect_all(home: str) -> dict[str, dict[str, Any]]:
    '''汇总所有 agent 的调用记录。当前只有 Claude Code；其他适配器就绪后在这里合并。'''
    return collect_claude(home)


def annotate_usage(skills: list, home: str) -> None:
    '''把调用记录按名字匹配挂到 Skill 上。匹配键：frontmatter name 或目录名。'''
    usage = collect_all(home)
    if not usage:
        return
    for s in skills:
        if s.link_broken:
            continue
        dirname = os.path.basename(s.path.rstrip('/'))
        entry = usage.get(s.name) or usage.get(dirname)
        if entry:
            s.usage = entry
