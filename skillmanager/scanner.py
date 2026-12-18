"""Scanner: 遍历多个目录源，解析 SKILL.md 的 frontmatter 与结构。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml

from .discovery import _PRUNE, _PRUNE_PREFIX
from .models import Skill

_BOM = "\ufeff"
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache"}


class _NoAliasLoader(yaml.SafeLoader):
    """拒绝 YAML 别名（*name）。几百字节的「别名炸弹」能展开成几十 MB，扫描、转 JSON、比较时会 OOM 或卡死；
    SKILL.md 的 frontmatter 用不到别名，遇到就当解析失败（锚点 &name 本身不影响）。"""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("不支持 YAML 别名（*引用），出于安全不解析")
        return super().compose_node(parent, index)


@dataclass
class FrontmatterSpan:
    """frontmatter 在原文里的位置，Scanner 解析、Fixer 插入共用。"""

    raw: str          # 两条 --- 之间的 YAML 文本
    insert_at: int    # 开头 --- 行之后的偏移（插入新字段的位置）
    body_start: int   # 结尾 --- 行之后的偏移（正文起点）
    newline: str      # 该文件使用的换行符


def locate_frontmatter(text: str) -> Optional[FrontmatterSpan]:
    """frontmatter 必须从文件第一行开始，且以单独一行 --- 闭合；否则返回 None。"""
    start = 1 if text.startswith(_BOM) else 0
    lines = text[start:].splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return None
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"
    offset = start + len(lines[0])
    insert_at = offset
    raw_parts: list[str] = []
    for line in lines[1:]:
        if line.strip() == "---":
            return FrontmatterSpan("".join(raw_parts), insert_at, offset + len(line), newline)
        raw_parts.append(line)
        offset += len(line)
    return None


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str, Optional[str]]:
    """返回 (frontmatter dict, 正文, 错误原因)。错误原因为 None 表示解析正常。"""
    span = locate_frontmatter(text)
    if span is None:
        if text.lstrip(_BOM).startswith("---"):
            return {}, text, "frontmatter 未闭合（缺少结尾的 ---）"
        return {}, text, "没有 frontmatter（文件开头不是 ---）"
    body = text[span.body_start:]
    try:
        data = yaml.load(span.raw, Loader=_NoAliasLoader) or {}
    except yaml.YAMLError as e:
        first = (str(e).splitlines() or [""])[0]
        return {}, body, f"frontmatter YAML 解析失败：{first}"
    if not isinstance(data, dict):
        return {}, body, "frontmatter 不是键值映射"
    return data, body, None


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """兼容旧接口：返回 (frontmatter dict, 正文)，失败时 dict 为空。"""
    fm, body, _err = parse_frontmatter(text)
    return fm, body


def _extract_deps(fm: dict[str, Any]) -> tuple[list[str], list[str]]:
    """从 metadata.requires 里提取 skill 依赖和 bin 依赖。"""
    meta = fm.get("metadata") or {}
    if not isinstance(meta, dict):
        return [], []
    req = meta.get("requires") or {}
    if not isinstance(req, dict):
        return [], []
    skills = req.get("skills") or []
    bins = req.get("bins") or []
    if not isinstance(skills, list):
        skills = []
    if not isinstance(bins, list):
        bins = []
    return [str(s) for s in skills], [str(b) for b in bins]


def _norm_version(v: Any) -> Optional[str]:
    """YAML 会把 1.0 解析成 float、0 解析成 int；统一成 str，缺失/空为 None。"""
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _as_bool(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("true", "yes", "1")
    return bool(v)


def _split_tools(text: str) -> list[str]:
    """allowed-tools 的字符串写法：逗号或空白分隔，括号里的不拆（Bash(git add:*) 是一项）。"""
    out: list[str] = []
    cur = ''
    depth = 0
    for ch in text:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth = max(0, depth - 1)
        if depth == 0 and (ch == ',' or ch.isspace()):
            if cur.strip():
                out.append(cur.strip())
            cur = ''
            continue
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _allowed_tools(fm: dict[str, Any]) -> Optional[list[str]]:
    """frontmatter 的 allowed-tools：没写返回 None（和写了空值区分开），列表和字符串两种写法都认。"""
    key = next((k for k in ('allowed-tools', 'allowed_tools', 'allowedTools') if k in fm), None)
    if key is None:
        return None
    v = fm.get(key)
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return _split_tools(str(v))


def _count_files(root: Path) -> int:
    """统计文件数，跳过 .git / node_modules / .venv 等，且不跟随软链目录。"""
    n = 0
    for _dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        n += len(files)
    return n


def _link_chain(entry: Path) -> list[str]:
    """软链每一跳的目标路径；不是软链返回空列表。"""
    chain: list[str] = []
    p = str(entry)
    while os.path.islink(p) and len(chain) < 10:
        target = os.readlink(p)
        p = target if os.path.isabs(target) else os.path.normpath(os.path.join(os.path.dirname(p), target))
        chain.append(p)
    return chain


def _broken_link_skill(entry: Path, source: str) -> Skill:
    return Skill(
        name=entry.name,
        path=str(entry),
        source=source,
        id=f"{source}:{entry.name}",
        real_path=str(entry),
        link_broken=True,
        link_chain=_link_chain(entry),
    )


def scan_skill_dir(
    dir_path: Path,
    source: str,
    seen: Optional[dict[str, Skill]] = None,
    agent: str = "",
    scope: str = "",
    recursive: bool = False,
) -> list[Skill]:
    """扫描一个目录，把它下面所有含 SKILL.md 的子目录当成 skill。

    seen: realpath -> Skill。同一个真实目录经多条路径（软链）出现时只保留第一个，
    其余路径记入 aliases，避免产生假的 same-name / duplicate。
    """
    skills: list[Skill] = []
    if seen is None:
        seen = {}
    if not dir_path.is_dir():
        return skills
    entries = _list_entries(dir_path, recursive)

    for entry in entries:
        if entry.name.startswith(_PRUNE_PREFIX):
            continue  # Lynx 自己的临时目录（收拢、停用时留下的 .lynx-bak / .lynx-trash 等），不是 skill
        if entry.is_symlink() and not entry.exists():
            skills.append(_broken_link_skill(entry, source))
            continue
        if not entry.is_dir():
            continue
        skill_md = entry / "SKILL.md"
        if not skill_md.is_file():
            continue

        real = os.path.realpath(entry)
        rel = os.path.relpath(str(entry), str(dir_path))   # 平铺目录下等于目录名；分类子目录下带上子路径，保证 id 唯一
        if real in seen:
            if str(entry) != seen[real].path and str(entry) not in seen[real].aliases:
                seen[real].aliases.append(str(entry))
                seen[real].alias_entries.append({"path": str(entry), "source": source, "agent": agent,
                                                 "scope": scope, "id": f"{source}:{rel}", "link": entry.is_symlink()})
            continue

        load_error: Optional[str] = None
        fm: dict[str, Any] = {}
        try:
            text = skill_md.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            load_error = f"读取 SKILL.md 失败：{e}"
        else:
            fm, _body, load_error = parse_frontmatter(text)

        deps, bins = _extract_deps(fm)
        skill = Skill(
            name=str(fm.get("name") or entry.name),
            path=str(entry),
            source=source,
            description=str(fm.get("description") or "").strip(),
            version=_norm_version(fm.get("version")),
            dependencies=deps,
            bins=bins,
            license=fm.get("license"),
            disable_model_invocation=_as_bool(fm.get("disable-model-invocation", False)),
            file_count=_count_files(entry),
            raw=fm,
            id=f"{source}:{rel}",
            real_path=real,
            agent=agent,
            scope=scope,
            load_error=load_error,
            link_chain=_link_chain(entry),
            allowed_tools=_allowed_tools(fm),
        )
        seen[real] = skill
        skills.append(skill)
    return skills


def _list_entries(dir_path: Path, recursive: bool) -> list[Path]:
    """候选 skill 目录。recursive=False：只看直接子目录；True：往下找，遇到含 SKILL.md 的目录就停（与全局发现规则一致）。"""
    if not recursive:
        try:
            return sorted(dir_path.iterdir())
        except OSError:
            return []
    found: list[Path] = []
    for cur, dirs, files in os.walk(dir_path):
        # 断开的软链在 os.walk 里出现在 files 而不是 dirs：单独收进来，交给 broken-symlink 规则
        for f in sorted(files):
            full = Path(cur) / f
            if full.is_symlink() and not full.exists():
                found.append(full)
        keep: list[str] = []
        for d in sorted(dirs):
            if d in _PRUNE or d.startswith(_PRUNE_PREFIX):
                continue
            full = Path(cur) / d
            if (full / "SKILL.md").is_file():
                found.append(full)
                continue
            keep.append(d)
        dirs[:] = keep
    return found


def scan_sources(sources: dict[str, str], meta: Optional[dict[str, dict[str, str]]] = None) -> list[Skill]:
    """扫描多个源。sources: {source_label: dir_path}。

    meta: {source_label: {agent, scope}}。给了 meta 的源按全局发现模式处理：递归找、带上 agent/scope。
    """
    from . import progress
    all_skills: list[Skill] = []
    seen: dict[str, Skill] = {}
    meta = meta or {}
    for n, (label, path) in enumerate(sources.items()):
        progress.tick(n, len(sources))
        m = meta.get(label)
        if m:
            all_skills.extend(scan_skill_dir(
                Path(path), label, seen,
                agent=m.get("agent", ""), scope=m.get("scope", ""), recursive=True,
            ))
        else:
            all_skills.extend(scan_skill_dir(Path(path), label, seen))
    return all_skills
