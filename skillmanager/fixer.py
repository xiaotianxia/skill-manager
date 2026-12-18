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

停用重复 skill（disable-skill，需显式传 rules=duplicate-description 且用 skill_ids 指定要停用哪一个）：
- 不批量自动选：没指定、或一组全被选为停用，一律跳过；保留的那一份必须还在磁盘上
- 目录先打进备份包再移走（软链只移除软链本身），备份包自动置顶，恢复它就能找回
- 受保护位置（内置、插件、运行态、.app 内）和还有别名指向的目录不动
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
    "duplicate-description": "disable-skill",
    # 同名冲突 / 版本冲突：和功能重复一样，由调用方用 skill_ids 指定停用哪一份，另一份必须保留
    "same-name": "disable-skill",
    "version-conflict": "disable-skill",
    "hidden-behavior": "disable-flagged",
    "unused": "disable-flagged",  # 从没被调用过：同样只停用用户用 skill_ids 点名的
}
DEFAULT_RULES = frozenset({"missing-version"})
LINK_ACTIONS = frozenset({"remove-link", "relink"})
# 必须由调用方明确指定对象的动作：停用重复 skill 要告诉引擎停用哪一个（skill_ids），不会批量自动选
SELECT_ACTIONS = frozenset({"disable-skill"})
# 停用单个被标记的 skill（夹带行为）：同样必须由调用方用 skill_ids 指定，不会批量自动处理
EXPLICIT_ACTIONS = frozenset({"disable-flagged"})
DISABLE_ACTIONS = frozenset({"disable-skill", "disable-flagged"})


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


def _version_literal(version: str) -> str:
    """YAML 会读成字符串的原样写；会被读成数字、布尔等的加双引号（validate_version 已保证不含引号和换行）。"""
    import yaml
    try:
        loaded = yaml.safe_load(version)
    except yaml.YAMLError:
        loaded = None
    return version if isinstance(loaded, str) and loaded == version else f'"{version}"'


class Fixer:
    """自动修复只做几件可回滚的小事：补 version、双跳软链改指真身、移除断开的软链、停用用户选定的重复 skill。其他危险操作只给建议。"""

    def __init__(self, skills: list[Skill], issues: list[Issue], backup_dir: Optional[Path] = None):
        self.skills = list(skills)
        self.issues = issues
        self._by_id = {s.id: s for s in self.skills}
        self._by_name: dict[str, list[Skill]] = defaultdict(list)
        for s in self.skills:
            self._by_name[s.name].append(s)
        self.backup_root = Path(backup_dir) if backup_dir else config.backup_root()
        self.backup_dir: Optional[Path] = None  # 真正写盘后是本次备份包（zip）的路径
        self._keepers: dict[str, list[str]] = {}  # 被停用的 skill id -> 同一组里保留下来的 skill id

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
        strip_ids: Optional[set[str]] = None,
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
            if action in SELECT_ACTIONS:
                results.extend(self._plan_disable(issue, wanted, done))
                continue
            if action in EXPLICIT_ACTIONS and wanted is None:
                results.extend(FixResult(n, action, SKIPPED, "停用要明确指定停用哪一个，不会批量自动处理", i)
                               for n, i in zip(issue.skills, issue.skill_ids))
                continue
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
        for sid in sorted(strip_ids or ()):  # 夹带行为「删除涉嫌语句」：只删 SKILL.md 里的指令类语句和隐形字符
            skill = self._by_id.get(sid)
            if skill is None:
                results.append(FixResult(sid, "strip-hidden", SKIPPED, "找不到这个 skill（已不存在），不处理", sid))
                continue
            if ("strip-hidden", sid) in done:
                continue
            done.add(("strip-hidden", sid))
            results.append(self._strip(skill, True))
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
        if actions == {"add-version"}:
            op = "add-version"
        elif actions in ({"disable-flagged"}, {"strip-hidden"}):
            op = next(iter(actions))
        elif actions <= DISABLE_ACTIONS:
            op = "disable-skill"
        elif actions <= LINK_ACTIONS:
            op = "fix-symlinks"
        else:
            op = "mixed"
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
        if actions & DISABLE_ACTIONS:
            # 被停用的目录只剩备份包里这一份，置顶，避免被当成「建议清理」
            try:
                bk.pin_backup(self.backup_dir.stem, True, root=self.backup_root)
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
        # 真实文件必须在允许范围内：SKILL.md 软链到外部时，不能顺着软链去改外面的文件
        reason = config.protect_reason_for_path(str(target)) or config.allowed_reason(str(target))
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

        # 1.10 / 010 这类写成裸值会被 YAML 读成数字（1.1、8），加引号保证读回来还是原样的字符串
        new_text = text[:span.insert_at] + f"version: {_version_literal(version)}{span.newline}" + text[span.insert_at:]

        # 写盘前验证：除 version 外其他字段必须完全不变
        new_fm, _b, new_err = parse_frontmatter(new_text)
        got = {k: v for k, v in new_fm.items() if k != "version"}
        if new_err or got != fm or new_fm.get("version") != version:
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
        if action == "disable-skill":
            return self._disable(skill, dry_run)
        if action == "strip-hidden":
            return self._strip(skill, dry_run)
        if action == "disable-flagged":
            return self._disable(skill, dry_run, need_keeper=False, action=action)
        return self._fix_link(skill, action, dry_run)

    def _plan_disable(self, issue: Issue, wanted: Optional[set[str]], done: set[tuple[str, str]]) -> list[FixResult]:
        """重复组里停用被选中的那一个。必须由调用方用 skill_ids 指定停用谁；一组里至少保留一个。"""
        action = "disable-skill"
        ids = list(issue.skill_ids)
        if len(ids) < 2:
            return []

        def name(sid: str) -> str:
            s = self._by_id.get(sid)
            return s.name if s else sid

        if wanted is None:
            return [FixResult(name(i), action, SKIPPED, "停用要明确指定停用哪一个，不会批量自动处理", i) for i in ids]
        drops = [i for i in ids if i in wanted]
        if not drops:
            return []
        if len(drops) == len(ids):
            return [FixResult(name(i), action, SKIPPED, "这一组全被选为停用，至少要保留一个，不处理", i) for i in drops]
        out: list[FixResult] = []
        for sid in drops:
            skill = self._by_id.get(sid)
            if skill is None:
                out.append(FixResult(sid, action, SKIPPED, "找不到这个 skill（已不存在），不处理", sid))
                continue
            keepers = self._keepers.setdefault(sid, [])
            keepers.extend(i for i in ids if i != sid and i not in wanted and i not in keepers)
            if (action, sid) in done:
                continue
            done.add((action, sid))
            out.append(self._disable(skill, True))
        return out

    def _disable(self, skill: Skill, dry_run: bool, need_keeper: bool = True, action: str = "disable-skill") -> FixResult:
        """停用一个重复的 skill：目录先打进备份包，再从原位置移走（软链只移除软链本身）。恢复备份即可找回。

        保留的另一份每次都按磁盘现状重新核对：不在了、或指向同一份内容，就不动手。
        """
        path = skill.path
        target = Path(path)

        def res(status: str, detail: str) -> FixResult:
            return FixResult(skill.name, action, status, detail, skill.id, target)

        is_link = os.path.islink(path)
        probe = dataclasses.replace(skill, real_path=path) if is_link else skill
        # 软链只移除软链本身，看它所在的目录；普通目录看它的真实位置
        reason = config.protect_reason(probe) or config.allowed_reason(os.path.dirname(path) if is_link else path)
        if reason:
            return res(SKIPPED, f"受保护，不修改：{reason}")
        if not is_link and not os.path.isdir(path):
            return res(SKIPPED, "找不到这个 skill 的目录（扫描之后被改动过），不处理")
        if not is_link and skill.aliases:
            return res(SKIPPED, "还有其他路径指向这份目录，移走会让它们断掉，不自动处理")

        kept = ""
        if need_keeper:  # 停用重复 skill：同组里必须还有一份可保留；停用被标记的 skill 不需要
            mine = os.path.realpath(path)
            alive = []
            for kid in self._keepers.get(skill.id, []):
                keeper = self._by_id.get(kid)
                if keeper is not None and os.path.isfile(os.path.join(keeper.path, "SKILL.md")):
                    alive.append(keeper)
            if not alive:
                return res(SKIPPED, "同一组里没有可保留的另一份（已不存在，或也被选为停用），不处理")
            for keeper in alive:
                theirs = os.path.realpath(keeper.path)
                if not is_link and (theirs == mine or config.is_under(theirs, mine) or config.is_under(mine, theirs)):
                    return res(SKIPPED, "保留的那一份和这份是同一内容或互相嵌套，停用会让两边一起消失，不处理")

            kept = "、".join(k.name for k in alive)
        keep_note = f"，保留 {kept}" if kept else ""
        if dry_run:
            return res(PLANNED, f"将停用（先备份再移走，可恢复）{keep_note}")
        where = self.backup_dir.name if self.backup_dir else "?"
        try:
            if is_link:
                os.unlink(path)
            else:
                # 先在同一目录里改名移开（原子操作），改名失败就是原样未动。直接 rmtree 删到一半出错会留下半个目录，
                # SKILL.md 可能还在，被当成残缺的 skill 继续加载。改名后再删，删不干净的残留也不会被扫到
                trash = config.lynx_temp_path(path, "trash")
                os.replace(path, trash)
                shutil.rmtree(trash, ignore_errors=True)
        except OSError as e:
            return res(FAILED, f"停用失败: {e}（原内容在备份里：{where}，可恢复）")
        if os.path.lexists(path):
            return res(FAILED, f"停用后目录仍在，可能只移走了一部分（原内容在备份里：{where}，可恢复）")
        return res(APPLIED, f"已停用{keep_note}（原内容已备份：{where}，恢复它就能找回）")

    def _strip(self, skill: Skill, dry_run: bool) -> FixResult:
        """夹带行为：删掉 SKILL.md 里的涉嫌语句和隐形字符，脚本不动。只有全部命中都能安全删除时才做；删完校验不过就放弃。"""
        from . import hidden
        root = os.path.realpath(skill.real_path or skill.path)
        target = Path(root)

        def res(status: str, detail: str) -> FixResult:
            return FixResult(skill.name, "strip-hidden", status, detail, skill.id, target)

        reason = config.protect_reason(skill) or config.protect_reason_for_path(root) or config.allowed_reason(root)
        if reason:
            return res(SKIPPED, f"受保护，不修改：{reason}")
        if not os.path.isdir(root):
            return res(SKIPPED, "找不到这个 skill 的目录（扫描之后被改动过），不处理")
        hits = hidden.scan_skill(root)
        if not hidden.strippable(hits):
            return res(SKIPPED, "有命中在脚本或代码块里，不能只删语句：请禁用，或打开文件自己改")
        n_hits = len([h for h in hits if h.get('level') != 'info'])
        if not n_hits:
            return res(SKIPPED, "没有可以安全删除的语句")
        if dry_run:
            return res(PLANNED, f"将删除 {n_hits} 处涉嫌语句（先备份，可恢复）")
        try:
            plans = hidden.strip_skill(root)
        except hidden.StripError as e:
            return res(SKIPPED, f"{e}，已放弃，原文件不动")
        except OSError as e:
            return res(FAILED, f"读取失败: {e}")
        n = sum(len(x["changes"]) for x in plans)
        if not n:
            return res(SKIPPED, "没有可以安全删除的语句")
        where = self.backup_dir.name if self.backup_dir else "?"
        # 两阶段写入：先把全部新内容写成临时文件（此阶段原文件一个都没动），
        # 全部成功后再统一 os.replace 落盘。中途失败只清理临时文件，原文件保持原样。
        tmps: list[tuple[str, str]] = []  # (临时文件, 目标文件)
        try:
            for x in plans:
                fd, tmp = tempfile.mkstemp(dir=os.path.dirname(x["path"]), prefix=".lynx.", suffix=".tmp")
                tmps.append((tmp, x["path"]))
                with os.fdopen(fd, "wb") as f:
                    f.write(x["text"].encode("utf-8"))
                shutil.copymode(x["path"], tmp)
        except OSError as e:
            for tmp, _p in tmps:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            return res(FAILED, f"写入失败: {e}，原文件未动（原内容在备份里：{where}，可恢复）")
        for k, (tmp, p) in enumerate(tmps):
            try:
                os.replace(tmp, p)
            except OSError as e:
                for rest, _p in tmps[k:]:  # 当前这个和还没换的临时文件一并清掉
                    try:
                        os.unlink(rest)
                    except OSError:
                        pass
                return res(FAILED, f"替换失败: {e}（部分文件可能已更新，原内容在备份里：{where}，可恢复）")
        return res(APPLIED, f"已删除 {n} 处涉嫌语句（原内容已备份：{where}）；这个 skill 已和上游不一致，以后更新时可能被覆盖或冲突")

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


def suggest_manual_fixes(issues: list[Issue], handled=None) -> str:
    """把没有自动处理的问题列成建议。handled：这次已交给修复器处理的规则，默认只有 missing-version。"""
    lines = ["\n# 需要人工确认的操作（本工具不自动执行）"]
    handled = set(handled) if handled is not None else set(DEFAULT_RULES)
    manual = [i for i in issues if i.rule not in handled]
    if not manual:
        lines.append("（无）")
        return "\n".join(lines)
    for i in manual:
        skill_txt = ", ".join(f"`{s}`" for s in i.skills)
        lines.append(f"- [{i.rule}] {i.message}：{skill_txt}")
        if i.suggestion:
            lines.append(f"  → {i.suggestion}")
        if RULE_ACTIONS.get(i.rule) in SELECT_ACTIONS:
            lines.append("  → 要在界面的治理向导里选择保留哪一个；命令行不批量停用")
        elif i.rule in RULE_ACTIONS:
            lines.append(f"  → 也可以自动处理：先 --fix-dry-run --fix-rules {i.rule} 预览，再 --fix")
    return "\n".join(lines)
