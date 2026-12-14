'''扩展诊断规则：软链、安全、来源、描述触发语、重复分类、同名取舍建议。

和 analyzer.py 的区别：这里的规则要读磁盘或依赖 provenance，由 engine 在扫描之后统一调用；
Analyzer 本身保持纯函数，便于测试。

取舍原则（2026-11-28 与用户约定）：
- 多数「重复」不用取舍，先分类：别名不报；同套件兄弟默认只建议改描述；
- 同名必须取舍时按：内容是否相同 > 版本 > 修改时间；内置 skill 只读；判断不了就只列差异，不下结论；
- 输出「保留建议 + 理由 + 置信度」，不替用户决定。
'''
from __future__ import annotations

import hashlib
import os
import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Any, Optional

from . import config, outdated, progress
from .models import CRITICAL, ERROR, INFO, WARN, Issue, Skill
from .security import CRIT, TRUNCATED, scan_skill

_TRIGGER_RE = re.compile(
    r'use when|use this|use for|use it|use to |use if|when (?:the )?user|when to use|triggers? (?:on|when)'
    r'|invoke when|activate when|使用|触发|当用户|用于|适用|调用', re.I)
_ALIAS_HINT = ('→', '->', 'alias', '别名', '兼容', 'compat', 'forward', '转发', 'redirect')


def _short(desc: str) -> bool:
    if re.search(r'[\u4e00-\u9fff]', desc):
        return len(desc) < 40
    return len(desc.split()) < 8


def check_symlinks(skills: list[Skill]) -> list[Issue]:
    out: list[Issue] = []
    for s in skills:
        if s.link_broken:
            out.append(Issue(
                rule='broken-symlink', severity=ERROR, message='软链指向的目标不存在',
                skills=[s.name], skill_ids=[s.id],
                suggestion='目标已被删除或移动：把软链指向真身，或者直接移除这个软链。',
                data={'chain': s.link_chain}))
        elif len(s.link_chain) >= 2:
            out.append(Issue(
                rule='double-hop-symlink', severity=WARN,
                message='双跳软链（要解析 %d 次才到真身）' % len(s.link_chain),
                skills=[s.name], skill_ids=[s.id],
                suggestion='改成直接指向真身的单跳软链，中间一环失效时不会连带断掉。',
                data={'chain': s.link_chain, 'target': s.real_path}))
    return out


def check_security(skills: list[Skill]) -> list[Issue]:
    from .security import ScanCache
    out: list[Issue] = []
    cache = ScanCache(config.data_dir() / 'security-cache.json')
    progress.stage('security')
    # 先只 stat 一遍：哪些目录缓存失效要真扫、总共多少字节。进度按字节算（逐个 skill 数不准：目录大小差几个数量级，缓存冷热还会差几十倍）
    plan = []
    work = 0
    for s in skills:
        if s.link_broken:
            continue
        root = s.real_path or s.path
        pre = cache.lookup(root)
        plan.append((s, root, pre))
        if pre[2] is None:
            work += pre[1] + 4096
    progress.units('security', work)
    done = 0
    for s, root, pre in plan:
        hits = cache.scan(root, pre)
        if pre[2] is None:
            done += pre[1] + 4096
            progress.tick(done, work)
        cut = [h for h in hits if h.get('rule') == TRUNCATED]
        hits = [h for h in hits if h.get('rule') != TRUNCATED]
        if cut:
            big, more = int(cut[0].get('big') or 0), int(cut[0].get('more') or 0)
            out.append(Issue(
                rule='scan-incomplete', severity=WARN,
                message='有 %d 个文件没做安全扫描（%d 个超过 256KB，%d 个超出每个 skill 300 个文件的上限）' % (big + more, big, more),
                skills=[s.name], skill_ids=[s.id],
                suggestion='这些文件里有没有风险不知道：没扫到不等于没问题。文件多或大的 skill 请自己看一下有没有可疑的脚本。',
                data={'big': big, 'more': more}))
        if not hits:
            continue
        crit = any(h['level'] == CRIT for h in hits)
        labels = '、'.join(sorted({h['label'] for h in hits}))
        out.append(Issue(
            rule='security-risk', severity=CRITICAL if crit else ERROR,
            message='发现 %d 处疑似高风险写法：%s' % (len(hits), labels),
            skills=[s.name], skill_ids=[s.id],
            suggestion='这是静态规则匹配，可能有误报：先人工复核命中的行；确认有风险就禁用这个 skill（可回滚）。',
            data={'hits': hits}))
    cache.save()
    return out


def check_provenance(skills: list[Skill]) -> list[Issue]:
    out: list[Issue] = []
    for s in skills:
        if s.link_broken or s.origin or s.source == config.BUNDLED_LABEL:
            continue
        out.append(Issue(
            rule='unknown-source', severity=INFO, message='来源未知，无法追踪更新',
            skills=[s.name], skill_ids=[s.id],
            suggestion='如果是自己写或改过的，标为「本地定制」；是别人的，补登记来源后才能做落后检测。'))
    return out


def check_trigger(skills: list[Skill]) -> list[Issue]:
    out: list[Issue] = []
    for s in skills:
        d = s.description
        if not d or s.load_error or _short(d) or _TRIGGER_RE.search(d):
            continue
        out.append(Issue(
            rule='description-no-trigger', severity=INFO, message='描述里没有写清什么时候该用',
            skills=[s.name], skill_ids=[s.id],
            suggestion='加一句触发场景（“用户要……时使用”），再加一句不负责什么，模型才不会乱触发。'))
    return out


# ---------- 重复 / 同名 ----------

def _prefix(name: str) -> str:
    parts = re.split(r'[-_:.]', name.lower())
    return parts[0] if len(parts) > 1 and len(parts[0]) >= 3 else ''


def is_alias(a: Skill, b: Skill) -> bool:
    '''a 的描述是在指向 b（兼容入口 / 别名），属于刻意转发，不算重复。'''
    d = a.description.lower()
    return b.name.lower() in d and any(k in d for k in _ALIAS_HINT)


def content_hash(skill: Skill) -> str:
    try:
        with open(os.path.join(skill.real_path or skill.path, 'SKILL.md'), 'rb') as f:
            return hashlib.sha1(f.read()).hexdigest()
    except OSError:
        return ''


def _ver(v: Any) -> tuple:
    return tuple(int(x) for x in re.findall(r'\d+', str(v or ''))[:3])


def _mtime(skill: Skill) -> float:
    try:
        return os.path.getmtime(os.path.join(skill.real_path or skill.path, 'SKILL.md'))
    except OSError:
        return 0.0


def _modified(skill: Skill) -> Optional[bool]:
    '''相对安装记录有没有被人改过。没有安装记录、或算不出本地 hash 时返回 None（不知道）。'''
    o = skill.origin or {}
    base = o.get('hash')
    if o.get('kind') != 'lock' or not base:
        return None
    local = outdated.tree_hash(skill.real_path or skill.path)
    if not local:
        return None
    return local != base


def decide_keep(a: Skill, b: Skill) -> dict[str, Any]:
    '''两个冲突的 skill 该留哪个。判断不了就 keep=None，只列差异，不替用户决定。'''
    none = {'keep': None, 'drop': None, 'confidence': 'none'}
    if config.protect_reason(a) or config.protect_reason(b):
        return {**none, 'reason': '其中有内置 skill（只读，随应用升级会被覆盖），请手动决定'}
    ha, hb = content_hash(a), content_hash(b)
    if ha and ha == hb:
        return {'keep': a.id, 'drop': b.id, 'confidence': 'high', 'reason': '两份 SKILL.md 内容完全相同，留一份即可'}
    # 约定的第 2 步：有人为改动的留，没改动的是原版副本。只有「一改一没改」才能下结论，两边都改了或都没有记录就继续往下比
    mod_a, mod_b = _modified(a), _modified(b)
    if mod_a is not None and mod_b is not None and mod_a != mod_b:
        keep, drop = (a, b) if mod_a else (b, a)
        return {'keep': keep.id, 'drop': drop.id, 'confidence': 'mid',
                'reason': '%s 与安装记录不一致（有人为改动），%s 与安装记录一致、是原版副本' % (keep.id, drop.id)}
    va, vb = _ver(a.version), _ver(b.version)
    if va and vb and va != vb:
        keep, drop = (a, b) if va > vb else (b, a)
        return {'keep': keep.id, 'drop': drop.id, 'confidence': 'mid',
                'reason': '%s 版本更新（%s > %s）；没有核对哪份被本地改过' % (keep.id, keep.version, drop.version)}
    ma, mb = _mtime(a), _mtime(b)
    if ma and mb and abs(ma - mb) > 1:
        keep, drop = (a, b) if ma > mb else (b, a)
        return {'keep': keep.id, 'drop': drop.id, 'confidence': 'low',
                'reason': '没有可比较的版本号，只能按修改时间判断（置信度低）'}
    return {**none, 'reason': '没有足够依据判断，只列出差异供你选择'}


def check_duplicates(skills: list[Skill], threshold: float) -> list[Issue]:
    out: list[Issue] = []
    cands = [s for s in skills if s.description and not s.load_error]
    low = {id(s): s.description.lower() for s in cands}
    # 每个描述的字符频次。多集交集大小与 difflib.quick_ratio 的 matches 同式；
    # 预建 Counter 后用 &（C 层）求交，代替每对 set_seq1 + quick_ratio 的逐字符循环。
    # 比 quick_ratio 略宽松（不排除 autojunk 高频字符），仍是 ratio 的上界，只影响剪枝不影响结果。
    cnt = {id(s): Counter(low[id(s)]) for s in cands}
    sm = SequenceMatcher(None, '', '')
    progress.stage('dups')
    n_all = len(cands)
    for j in range(len(cands)):
        progress.tick(j, n_all)   # 实测：外层每轮的开销以 set_seq2 为主，按 j 线性推进更贴近真实（按 j² 会让进度条前慢后快）
        b = cands[j]
        lb = len(low[id(b)])
        cb = cnt[id(b)]
        sm.set_seq2(low[id(b)])   # seq2 的预处理（__chain_b）最贵：外层固定 b，只算一次；a 仍是 seq1，比较方向与原来一致
        for i in range(j):
            a = cands[i]
            if a.name == b.name or (a.agent, a.scope) != (b.agent, b.scope):
                continue   # 不同应用 / 不同范围各装一份是正常的，不报重复
            la = len(low[id(a)])
            if 2 * min(la, lb) < threshold * (la + lb):
                continue   # ratio 的上界是 2*min/(la+lb)（即 real_quick_ratio），长度差太大时不可能达标，连交集都不用算
            matches = sum((cnt[id(a)] & cb).values())
            if 2 * matches < threshold * (la + lb):
                continue   # 多集交集版 quick_ratio 上界，剪掉后无需再碰 SequenceMatcher；过了就直接 ratio()，quick_ratio 本身可省
            sm.set_seq1(low[id(a)])
            sim = sm.ratio()
            if sim < threshold or is_alias(a, b) or is_alias(b, a):
                continue
            pa = _prefix(a.name)
            if pa and pa == _prefix(b.name):
                out.append(Issue(
                    rule='sibling-overlap', severity=INFO,
                    message='同套件 skill 描述高度相似（%d%%），多半来自共用模板，不是功能重复' % round(sim * 100),
                    skills=[a.name, b.name], skill_ids=[a.id, b.id],
                    suggestion='不用取舍：把两边的描述改成互斥，写清什么时候用 A、什么时候用 B。',
                    data={'class': 'sibling', 'sim': round(sim, 3)}))
                continue
            out.append(Issue(
                rule='duplicate-description', severity=WARN,
                message='功能疑似重复（描述相似度 %d%%）' % round(sim * 100),
                skills=[a.name, b.name], skill_ids=[a.id, b.id],
                suggestion='对比两者：先试着把描述分流成互斥；确认是真重复再停用其中一个（可回滚）。',
                data={'class': 'real', 'sim': round(sim, 3), **decide_keep(a, b)}))
    return out


_RANK = {'high': 3, 'mid': 2, 'low': 1}


def decide_keep_many(group: list[Skill]) -> dict[str, Any]:
    '''N 份同名该留哪份：两两擂台，当前胜者和下一份比。任何一轮判断不了就不替用户决定；置信度取各轮最低。

    drop 是列表（其余各份）；两份的情况仍走 decide_keep，drop 是单个 id，和旧数据兼容。'''
    best = group[0]
    conf = 'high'
    reasons: list[str] = []
    for s in group[1:]:
        r = decide_keep(best, s)
        if r['keep'] is None:
            return {'keep': None, 'drop': None, 'confidence': 'none', 'reason': r['reason']}
        best = best if r['keep'] == best.id else s
        if _RANK.get(r['confidence'], 0) < _RANK[conf]:
            conf = r['confidence']
        reasons.append(r['reason'])
    # 复核：两两比较用的判据可能不同（有版本号的比版本，缺的比修改时间），会出现 A>B、B>C、C>A。
    # 胜者必须对其余每一份都赢，否则结论取决于扫描顺序，不替用户决定
    for s in group:
        if s.id != best.id and decide_keep(best, s)['keep'] != best.id:
            return {'keep': None, 'drop': None, 'confidence': 'none',
                    'reason': '各份之间的比较结论互相矛盾（换个顺序比，胜出的会是另一份），请手动决定'}
    return {'keep': best.id, 'drop': [s.id for s in group if s.id != best.id], 'confidence': conf,
            'reason': '；'.join(dict.fromkeys(reasons))}


def enrich_same_name(skills: list[Skill], issues: list[Issue]) -> None:
    by_id = {s.id: s for s in skills}
    for i in issues:
        if i.rule not in ('same-name', 'version-conflict') or len(i.skill_ids) < 2:
            continue
        group = [by_id.get(x) for x in i.skill_ids]
        if not all(group):
            continue
        if len(group) == 2:
            i.data = {'class': 'same-name', **decide_keep(group[0], group[1])}
        else:
            i.data = {'class': 'same-name', **decide_keep_many(group)}


def check_hidden(skills: list[Skill]) -> list[Issue]:
    '''夹带行为（第 7 类，规则见 hidden.py）。只有提示级（info，比如 SKILL.md 写明了的开机自启）命中的不单独成问题。'''
    from . import hidden
    out: list[Issue] = []
    cache = hidden.HiddenCache(config.data_dir() / 'hidden-cache.json')
    trust = hidden.TrustList(config.data_dir() / 'hidden-trust.json')
    sev = {hidden.CRIT: CRITICAL, hidden.HIGH: ERROR, hidden.WARN: WARN}
    for s in skills:
        if s.link_broken:
            continue
        root = s.real_path or s.path
        hits = cache.scan(root)
        lv = hidden.worst(hits)
        if lv not in sev:
            continue
        hits = sorted(hits, key=lambda h: hidden.LEVELS.index(h['level']))
        real = [h for h in hits if h['level'] != hidden.INFO]
        if trust.is_trusted(root, {h['rule'] for h in real}):
            continue  # 复核后标记过信任，内容和命中的规则都没变
        data: dict[str, Any] = {'hits': hits}
        if hidden.strippable(hits):  # 命中都在 SKILL.md 的说明文字或隐形字符里：附上「删除涉嫌语句」的预览
            try:
                prev = [{'file': x['rel'], **c} for x in hidden.strip_skill(root) for c in x['changes']]
            except (hidden.StripError, OSError):
                prev = []
            if prev:
                data['strip'] = prev[:20]
        out.append(Issue(
            rule='hidden-behavior', severity=sev[lv],
            message='发现 %d 处疑似夹带行为：%s' % (len(real), '、'.join(dict.fromkeys(h['label'] for h in real))),
            skills=[s.name], skill_ids=[s.id],
            suggestion='这是静态规则匹配，可能有误报：对照这个 skill 自己的说明复核命中的行。确认有问题就禁用（可回滚）；命中只在 SKILL.md 的说明文字或隐形字符里时，也可以只删掉这些语句。',
            data=data))
    cache.save()
    return out


def check_unused(skills: list[Skill]) -> list[Issue]:
    '''装了但从没被调用过。只看能读到调用历史的应用（usage 里有采集器的），别的应用没有历史，不能下结论；
    整机一条调用记录都没有时（新机器、历史被清过）也不报。插件 / 内置等只读的不报，用户处理不了。'''
    from .usage import TRACKED_AGENTS, failed_agents
    if not any(s.usage for s in skills):
        return []
    # 调用记录读不全的应用（有文件解析失败）不下结论：漏读的记录里可能就有这个 skill
    tracked = TRACKED_AGENTS - failed_agents()
    out: list[Issue] = []
    for s in skills:
        if s.usage or s.link_broken or s.load_error:
            continue
        if (s.agent or s.source) not in tracked or config.protect_reason(s):
            continue
        out.append(Issue(
            rule='unused', severity=INFO, message='没有找到任何调用记录',
            skills=[s.name], skill_ids=[s.id],
            suggestion='从没被调用过的 skill 只会占用上下文预算。确认不用后可以停用（先备份，可恢复）；刚装的可以过几天再看。'))
    return out


def run_extra(skills: list[Skill], issues: list[Issue]) -> list[Issue]:
    '''Analyzer 之外的规则，返回新增的问题（同时给已有的同名问题补上取舍建议）。'''
    enrich_same_name(skills, issues)
    return check_symlinks(skills) + check_security(skills) + check_hidden(skills) + check_provenance(skills) + check_trigger(skills) + check_unused(skills)
