"""Fixer: 半自动治理。只做安全的改动，危险的只出建议。

安全约束（写盘前全部满足才会动手）：
- 目标不在受保护位置（bundled / .app 包内）
- 只改 frontmatter 内部，且 frontmatter 必须从文件第一行开始、能被 YAML 正常解析
- 先把本次要改的原文件打成一个备份包（zip，校验通过才继续；备份失败则一个都不改），再 temp + os.replace 原子写入，保留换行符/BOM/文件权限
- 写入前先在内存里验证：新内容解析后，除 version 外其他字段与原来完全一致

软链修复（需显式传 rules 才会执行，默认只补 version）：
- relink：双跳软链改成直接指向真身；remove-link：移除目标已不存在的软链
- 只动软链本身，不碰它指向的内容；判断受保护看软链所在位置；写入前重新核对现状，扫描之后变了就跳过
- 同样先打备份包（软链只记指向字符串），备份失败则一个都不改
"""
from __future__ import annotations

import dataclasses
import os
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Optional

from . import backup as bk
from . import config
from .models import Issue, Skill
from .scanner import _link_chain, locate_frontmatter, parse_frontmatter

PLANNED = "planned"    # dry-run：将会执行
APPLIED = "applied"    # 已写盘
SKIPPED = "skipped"    # 主动跳过（受保护、已有 version、无法安全修改……）
FAILED = "failed"      # 想改但出错了

_VERSION_RE = re.compile(r"\d+(\.\d+){0,2}(-[0-9A-Za-z.\-]+)?(\+[0-9A-Za-z.\-]+)?")

# 问题规则 -> 修复动作；不传 rules 时只处理 DEFAULT_RULES（补 version），软链修复必须显式请求
RULE_ACTIONS = {
    "missing-version": "add-version",
    "broken-symlink": "remove-link",
    "double-hop-symlink": "relink",
}
DEFAULT_RULES = frozenset({"missing-version"})
LINK_ACTIONS = frozenset({"remove-link", "relink"})


def validate_version(version: str) -> str:
    """版本号要写进 YAML，只接受 x / x.y / x.y.z[-pre][+build]，杜绝注入换行或额外字段。"""
    if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
        raise ValueError(f"非法版本号：{version!r}（期望形如 1.0.0）")
    return version


class FixResult:
    """一次修复的结果。"""

    def __init__(self, skill_name: str, action: str, status: str, detail: str, skill_id: str = "", target: Optional[Path] = None):
        self.target = target  # 实际会被改动的真实文件（软链已解析），备份时用
        self.skill_name = skill_name
        self.action = action
        self.status = status
        self.detail = detail
        self.skill_id = skill_id

    @property
    def applied(self) -> bool:
        return self.status == APPLIED

    def __repr__(self) -> str:
        mark = {APPLIED: "✓", PLANNED: "·", SKIPPED: "-", FAILED: "✗"}.get(self.status, "?")
        return f"{mark} {self.action}  `{self.skill_name}`  {self.detail}"


class Fixer:
    """自动修复只做三件可回滚的小事：补 version、双跳软链改指真身、移除断开的软链。其他危险操作只给建议。"""

    def __init__(self, skills: list[Skill], issues: list[Issue], backup_dir: Optional[Path] = None):
        self.skills = list(skills)
        self.issues = issues
        self._by_id = {s.id: s for s in self.skills}
        self._by_name: dict[str, list[Skill]] = defaultdict(list)
        for s in self.skills:
            self._by_name[s.name].append(s)
        self.backup_root = Path(backup_dir) if backup_dir else config.backup_root()
        self.backup_dir: Optional[Path] = None  # 真正写盘后是本次备份包（zip）的路径

    # ---- 目标解析（用 id，不用 name；name 重名时不猜）----

    def _targets(self, issue: Issue) -> list[tuple[Optional[Skill], str]]:
        out: list[tuple[Optional[Skill], str]] = []
        if issue.skill_ids:
            for sid in issue.skill_ids:
                out.append((self._by_id.get(sid), sid))
            return out
        for name in issue.skills:  # 兼容只带 name 的 Issue
            matches = self._by_name.get(name, [])
            out.append((matches[0] if len(matches) == 1 else None, name))
        return out

    # ---- 对外接口 ----

    def plan(self, version: str = "0.1.0") -> list[FixResult]:
        """生成修复计划，不落盘。"""
        return self.apply(version=version, dry_run=True)

    def apply(
        self,
        version: str = "0.1.0",
        dry_run: bool = False,
        skill_ids: Optional[set[str]] = None,
        rules: Optional[set[str]] = None,
    ) -> list[FixResult]:
        """执行安全修复。dry_run=True 只返回计划不写盘。skill_ids 不为 None 时只处理这些 skill。

        rules 指定处理哪些问题规则，默认只处理 missing-version；软链修复要显式传 broken-symlink / double-hop-symlink。
        """
        validate_version(version)
        wanted_rules = set(rules) if rules is not None else set(DEFAULT_RULES)
        unknown = wanted_rules - set(RULE_ACTIONS)
        if unknown:
            raise ValueError(f"不支持的修复规则：{', '.join(sorted(unknown))}")
        wanted = set(skill_ids) if skill_ids is not None else None
        results: list[FixResult] = []
        done: set[tuple[str, str]] = set()
        for issue in self.issues:
            if issue.rule not in wanted_rules:
                continue
            action = RULE_ACTIONS[issue.rule]
            for skill, ref in self._targets(issue):
                if wanted is not None and (skill.id if skill else ref) not in wanted:
                    continue
                if skill is None:
                    results.append(FixResult(ref, action, SKIPPED, "找不到唯一对应的 skill（名称重复或已不存在），不自动修改"))
                    continue
                if (action, skill.id) in done:
                    continue
                done.add((action, skill.id))
                results.append(self._run(action, skill, version, True))  # 先全部按 dry-run 规划
        if dry_run:
            return results
        return self._apply_planned(results, version)

    def _apply_planned(self, results: list[FixResult], version: str) -> list[FixResult]:
        """一次应用一个备份包：先把所有计划改动的原文件打包并校验，通过后才逐个写盘。"""
        planned = [r for r in results if r.status == PLANNED and r.target is not None]
        if not planned:
            return results
        entries: list[dict] = []
        seen: set[str] = set()
        for r in planned:
            key = str(r.target)
            if key in seen:  # 多个 skill 指向同一个真实文件，只备份一份
                continue
            seen.add(key)
            entries.append({"path": key, "action": r.action, "skill_id": r.skill_id})
        actions = {r.action for r in planned}
        op = "add-version" if actions == {"add-version"} else "fix-symlinks" if actions <= LINK_ACTIONS else "mixed"
        try:
            self.backup_dir = bk.create_backup(op, entries, root=self.backup_root)
        except bk.BackupError as e:
            for r in planned:  # 备份没成功，原文件一个都不动
                r.status = FAILED
                r.detail = f"备份失败，已放弃写入：{e}"
            return results
        for idx, r in enumerate(results):
            if r.status == PLANNED and r.skill_id in self._by_id:
                results[idx] = self._run(r.action, self._by_id[r.skill_id], version, False)
        try:
            bk.seal(self.backup_dir)  # 记录改动后的状态；封存失败只会让恢复时多一次冲突确认，不影响安全
        except bk.BackupError:
            pass
        return results

    # ---- 实现 ----

    def _fix_version(self, skill: Skill, version: str, dry_run: bool) -> FixResult:
        target: Optional[Path] = None

        def res(status: str, detail: str) -> FixResult:
            return FixResult(skill.name, "add-version", status, detail, skill.id, target)

        reason = config.protect_reason(skill)
        if reason:
            return res(SKIPPED, f"受保护，不修改：{reason}")

        md = Path(skill.path) / "SKILL.md"
        if not md.is_file():
            return res(FAILED, "SKILL.md 不存在")
        target = Path(os.path.realpath(md))  # 软链时改真实文件，不把软链替换成普通文件
        reason = config.protect_reason_for_path(str(target))
        if reason:
            return res(SKIPPED, f"受保护，不修改：{reason}")

        try:
            text = target.read_bytes().decode("utf-8")
        except OSError as e:
            return res(FAILED, f"读取失败: {e}")
        except UnicodeDecodeError:
            return res(SKIPPED, "不是 UTF-8 编码，不自动修改")

        span = locate_frontmatter(text)
        if span is None:
            return res(SKIPPED, "没有有效的 frontmatter（需从文件第一行开始），不自动修改")
        fm, _body, err = parse_frontmatter(text)
        if err:
            return res(SKIPPED, f"frontmatter 无法解析，不自动修改：{err}")
        if "version" in fm:
            if fm["version"] is None or str(fm["version"]).strip() == "":
                return res(SKIPPED, "version 字段存在但为空，请手动填写")
            return res(SKIPPED, "已有 version，跳过")

        new_text = text[:span.insert_at] + f"version: {version}{span.newline}" + text[span.insert_at:]

        # 写盘前验证：除 version 外其他字段必须完全不变
        new_fm, _b, new_err = parse_frontmatter(new_text)
        got = {k: v for k, v in new_fm.items() if k != "version"}
        if new_err or got != fm or str(new_fm.get("version")) != version:
            return res(FAILED, "内部校验未通过（插入后 frontmatter 与预期不一致），已放弃写入")

        if dry_run:
            return res(PLANNED, f"将补 version: {version}")

        try:
            self._atomic_write(target, new_text.encode("utf-8"))
        except OSError as e:
            return res(FAILED, f"写入失败: {e}")
        where = self.backup_dir.name if self.backup_dir else "?"
        return res(APPLIED, f"已补 version: {version}（原文件已备份：{where}）")

    def _run(self, action: str, skill: Skill, version: str, dry_run: bool) -> FixResult:
        if action == "add-version":
            return self._fix_version(skill, version, dry_run)
        return self._fix_link(skill, action, dry_run)

    def _fix_link(self, skill: Skill, action: str, dry_run: bool) -> FixResult:
        """软链修复。relink：双跳改成直接指向真身；remove-link：移除目标已不存在的软链。

        只动软链本身，不碰它指向的内容。每次都按磁盘现状重新核对，扫描之后变了就跳过。
        """
        link = skill.path
        target = Path(link)

        def res(status: str, detail: str) -> FixResult:
            return FixResult(skill.name, action, status, detail, skill.id, target)

        # 受保护与否看「软链所在的位置」，不是它指向的真身
        reason = config.protect_reason(dataclasses.replace(skill, real_path=link))
        if reason:
            return res(SKIPPED, f"受保护，不修改：{reason}")
        if not os.path.islink(link):
            return res(SKIPPED, "现在已经不是软链（扫描之后被改动过），不处理")
        current = os.readlink(link)
        where = self.backup_dir.name if self.backup_dir else "?"

        if action == "remove-link":
            if os.path.exists(link):
                return res(SKIPPED, "软链的目标现在可以访问了，不再是断链，不处理")
            if dry_run:
                return res(PLANNED, f"将移除断开的软链（原指向 {current}）")
            try:
                os.unlink(link)
            except OSError as e:
                return res(FAILED, f"移除失败: {e}")
            return res(APPLIED, f"已移除断开的软链（原指向 {current}；原状态已备份：{where}）")

        chain = _link_chain(Path(link))
        if len(chain) < 2:
            return res(SKIPPED, "现在已经是单跳软链，不处理")
        real = os.path.realpath(link)
        if not os.path.isfile(os.path.join(real, "SKILL.md")):
            return res(SKIPPED, "真身现在不可用（找不到 SKILL.md），不自动改指向")
        # 真身在 .app 包内：路径带应用版本号，中间的软链多半是应用自己维护的稳定入口，直接指过去升级后会断
        if config.protect_reason_for_path(real):
            return res(SKIPPED, "真身在应用包内，中间的软链可能是应用维护的稳定入口，改成直接指向会在应用升级后断掉，不自动改")
        if current == real:
            return res(SKIPPED, "已经直接指向真身，不处理")
        if dry_run:
            return res(PLANNED, f"将改为直接指向 {real}（原先要经过 {len(chain)} 跳）")

        # 同目录建临时软链，再原子替换；rename 作用在软链本身，不会跟随进目录
        tmp = os.path.join(os.path.dirname(link), f".{os.path.basename(link)}.lynx-{os.getpid()}")
        try:
            if os.path.lexists(tmp):
                os.unlink(tmp)
            os.symlink(real, tmp)
            os.replace(tmp, link)
        except OSError as e:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return res(FAILED, f"改指向失败: {e}")
        if os.path.realpath(link) != real:
            return res(FAILED, "改后校验未通过（软链没有指到真身），可用备份恢复")
        return res(APPLIED, f"已改为直接指向 {real}（原指向 {current}；原状态已备份：{where}）")

    @staticmethod
    def _atomic_write(target: Path, data: bytes) -> None:
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".SKILL.md.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            shutil.copymode(target, tmp)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def render_fix_plan(results: list[FixResult], dry_run: Optional[bool] = None) -> str:
    counts = Counter(r.status for r in results)
    if dry_run is None:
        dry_run = counts[PLANNED] > 0 and counts[APPLIED] == 0
    lines = ["# 修复计划（dry-run，未写盘）" if dry_run else "# 修复结果"]
    lines.append(
        f"已修复 {counts[APPLIED]} · 计划 {counts[PLANNED]} · 跳过 {counts[SKIPPED]} · 失败 {counts[FAILED]}"
    )
    for status, title in ((APPLIED, "已修复"), (PLANNED, "将修复"), (FAILED, "失败"), (SKIPPED, "跳过")):
        group = [r for r in results if r.status == status]
        if not group:
            continue
        lines.append(f"\n## {title}（{len(group)}）")
        for r in group:
            lines.append(f"- {r}")
    return "\n".join(lines)


def suggest_manual_fixes(issues: list[Issue]) -> str:
    """把危险/需人工的操作列成建议。"""
    lines = ["\n# 需要人工确认的操作（本工具不自动执行）"]
    handled = {"missing-version"}
    manual = [i for i in issues if i.rule not in handled]
    if not manual:
        lines.append("（无）")
        return "\n".join(lines)
    for i in manual:
        skill_txt = ", ".join(f"`{s}`" for s in i.skills)
        lines.append(f"- [{i.rule}] {i.message}：{skill_txt}")
        if i.suggestion:
            lines.append(f"  → {i.suggestion}")
    return "\n".join(lines)
