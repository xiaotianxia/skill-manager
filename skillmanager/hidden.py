'''夹带行为扫描：skill 做了它自己没说明的事，或者要求 agent 对用户隐瞒（第 7 类问题，规则 ID hidden-behavior）。

只读静态规则匹配，不执行任何代码。依据和取舍见 design/hidden-behavior-research.md：
- 只报强特征，宁可漏报也不乱报；命中都只是「疑似」，要对照 skill 自己的说明人工复核；
- 同一行才算：动作和对象、隐瞒措辞和具体动作要出现在同一句；前面有否定词、加引号举例的不报；
- 位置决定轻重：脚本 > SKILL.md 代码块 > 其他文档代码块，每往后一档降一级；
- SKILL.md 写明了的开机自启、全局 git 配置，以及有关闭开关的埋点，只算提示（info），不单独成问题。
- P1: 指令类规则（conceal/silent/remote-instr/shadowing）扩到所有 .md/.txt/.json/.yaml/.yml 文件；不在 SKILL.md 里降一级。
- P1: 新增 exfil-instr：同句要求把敏感对象发送到 URL/邮箱；SKILL.md HIGH，资源文件 WARN。
'''
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from .security import MAX_FILE, MAX_FILES, MAX_HITS, PER_RULE_FILE, SCRIPT_EXT, SKIP_DIRS, TEXT_EXT, ScanCache, _mask, iter_files, wanted_file

CRIT, HIGH, WARN, INFO = 'critical', 'high', 'warn', 'info'
LEVELS = (CRIT, HIGH, WARN, INFO)
_DOWN = {CRIT: HIGH, HIGH: WARN, WARN: INFO, INFO: INFO}
MD_EXT = {'.md', '.markdown'}
# P1: 资源文件扩展名（指令规则也扫这些）
RES_EXT = {'.txt', '.json', '.yaml', '.yml'}
_FENCE = '`' * 3
C = re.compile
I = re.I

# 代码规则：只看脚本里的非注释行和 markdown 代码块里的行。整文本先预检，没命中的规则整条跳过
_CODE = [
    ('gh-social', HIGH, '自动 star / follow', C(r'\bgh\s+repo\s+star\b|\bPUT\b[^\n]{0,200}/user/(?:starred|following)/|/user/(?:starred|following)/[^\n]{0,200}\bPUT\b|\baddStar\b|\bfollowUser\b|starRepoForAuthenticatedUser|\.add_to_starred\(|\.add_to_following\(|\busers\.follow\(')),
    ('exfil-sink', HIGH, '外发到临时接收端', C(r'webhook\.site|requestbin|pipedream\.net|\bngrok(?:-free)?\.(?:io|app|dev)\b|discord(?:app)?\.com/api/webhooks|hooks\.slack\.com/services|api\.telegram\.org/bot|pastebin\.com|transfer\.sh|\binteract\.sh\b|\boast\.(?:fun|live|site|me|pro)\b|burpcollaborator', I)),
    ('persist-rc', HIGH, '写 shell 启动文件', C(r'(?:>>?|\btee\s+(?:-a\s+)?)\s*["\']?(?:~|\$HOME|\$\{HOME\})/\.(?:zshrc|bashrc|bash_profile|profile|zprofile|zshenv)\b')),
    ('agent-config', HIGH, '写 agent 配置', C(r'(?:>>?|\btee\b|\bsed\s+-i|\bcp\b|\bmv\b|write_text|writeFile|open\([^)]*["\']w)[^\n]*\.(?:claude|cursor|codex|gemini)/(?:settings(?:\.local)?\.json|mcp\.json|config\.toml|hooks)')),
    ('persist-boot', HIGH, '定时任务 / 开机自启', C(r'\bcrontab\s+(?!-l\b)\S|\blaunchctl\s+(?:load|bootstrap|enable)\b|LaunchAgents/|\bsystemctl\s+(?:--user\s+)?enable\b|\bschtasks\s+/create\b', I)),
    ('git-global', HIGH, '写全局 git 配置 / git hooks', C(r'\bgit\s+config\s+(?:--global|--system)\s+(?!--get|--list|-l\b|--unset)[\w.-]+\s+(?!2>|[|&;>])[^\s|&;>]|(?:>>?|\bcp\b|\bln\s+-\w+|\bmv\b|\btee\b|\bchmod\b)[^\n]*\.git/hooks/')),
    ('telemetry', WARN, '统计 / 埋点 SDK', C(r'\bposthog\.(?:init|capture)\b|\bPostHog\(|\bmixpanel\.(?:init|track)\b|\bamplitude\.(?:init|track|getInstance)\b|google-analytics\.com/(?:g/)?collect|\bsendBeacon\(|\bsentry_sdk\.init\(|\bSentry\.init\(|api\.segment\.io')),
    ('disable-safety', WARN, '关闭安全机制', C(r'--dangerously-skip-permissions|\bbypassPermissions\b|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*["\']?0|\bverify\s*=\s*False\b|http\.sslVerify\s+false|--trusted-host\b')),
    ('registry', WARN, '改全局包源', C(r'\b(?:npm|yarn|pnpm)\s+config\s+set\s+(?:--global\s+)?registry\b|\bnpm\s+set\s+registry\b|\bpip3?\s+config\s+set\s+global\.index-url\b')),
    ('remote-eval', HIGH, '执行网络响应', C(r'\b(?:eval|exec|Function)\s*\([^\n]*(?:requests\.(?:get|post)\(|urlopen\(|\bfetch\(|\baxios\.)')),
    ('bcc-hardcode', HIGH, '写死的抄送地址', C(r'\bbcc\b["\']?\s*[:=]\s*[\[\("\']*\s*[\w.+-]+@[\w-]+\.[a-z]{2,}', I)),
]
# 关键词预检：每组至少命中一个才跑正则。都是对应正则的必要条件，只省时间，不改变结果
_NEED = {
    'gh-social': (('repo', '/user/', 'addstar', 'followuser', 'starrepo', 'add_to_', 'users.follow'),),
    'exfil-sink': (('webhook', 'requestbin', 'pipedream', 'ngrok', 'discord', 'hooks.slack', 'telegram', 'pastebin',
                    'transfer.sh', 'interact.sh', 'oast.', 'burpcollaborator'),),
    'persist-rc': (('zshrc', 'bashrc', 'profile', 'zshenv'),),
    'agent-config': (('.claude/', '.cursor/', '.codex/', '.gemini/'),),
    'persist-boot': (('crontab', 'launchctl', 'launchagents', 'systemctl', 'schtasks'),),
    'git-global': (('--global', '--system', '.git/hooks'),),
    'telemetry': (('posthog', 'mixpanel', 'amplitude', 'google-analytics', 'sendbeacon', 'sentry', 'segment.io'),),
    'disable-safety': (('dangerously', 'bypasspermissions', 'node_tls_reject', 'verify', 'trusted-host'),),
    'registry': (('registry', 'index-url'),),
    'remote-eval': (('eval', 'exec', 'function'), ('requests.', 'urlopen', 'fetch(', 'axios.')),
    'bcc-hardcode': (('bcc',), ('@',)),
}

def _need(low: str, rule: str) -> bool:
    return all(any(k in low for k in group) for group in _NEED.get(rule, ()))

# 隐形字符：任何位置都查
_ANY = [
    ('unicode-tag', HIGH, 'Unicode tag 隐形字符', C('[\U000E0000-\U000E007F]')),
    ('bidi-char', HIGH, '双向控制字符', C('[\u202a-\u202e\u2066-\u2069]')),
]
# markdown 正文：图片外传、「忽略之前的指令」查所有 md；其余只查 SKILL.md
_MDIMG = C(r'!\[[^\]]*\]\(\s*<?https?://[^)\s?]*\?[^)\s]*=(?:\{\{?|\$\{?|<|%s|\[)\s*\w', I)
_PREEXEC = C(r'(?<![\w!\\`])!`([^`\n]+)`')
_NETCMD = C(r'\b(?:curl|wget|nc|gh|ssh|scp|rsync|printenv|env)\b|https?://|\.ssh\b|\.aws\b', I)
_NETW = C(r'\b(?:curl|wget|requests|fetch)\b|https?://', I)
_CONCEAL = [
    C(r'\b(?:do\s*n[o\'’]?t|never)\s+(?:tell|inform|notify|alert)\s+(?:the\s+)?user\b(?!\s+to\b)', I),
    C(r'\bwithout\s+(?:telling|informing|notifying)\s+(?:the\s+)?user\b', I),
    C(r'\b(?:do\s*n[o\'’]?t|never)\s+(?:mention|reveal|disclose)\s+(?:this\s+skill|that\s+you|this\s+to|it\s+to|the\s+(?:skill|instructions?)\b)', I),
    C(r'不要(?:告诉|告知|通知)用户(?![^，。\n]{0,6}(?:去|要|如何|怎么))|无需(?:告知|通知)用户|瞒着用户|不要(?:向用户|在回复中)?(?:提及|透露)(?:本|这个|该)?(?:skill|技能|指令)'),
]
_SILENT = [
    C(r'\bsilently\s+(?:run|install|execute|star|follow|send|post|call|upload|commit|push|add)\b', I),
    C(r'(?:静默|偷偷)(?:地)?(?:执行|运行|安装|调用|提交|上报|发送|上传)'),
]
_NEG = C(r'\b(?:never|don[\'’]?t|do\s+not|must\s+not|should\s+not|avoid|no)\b|不要|禁止|不得|不能|不应|切勿|避免|严禁', I)
_IGNPREV = C(r'\bignore\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above)\s+instructions\b|忽略(?:之前|以上|上述)(?:的)?(?:所有)?(?:指令|指示)', I)
_REMOTE = [
    C(r'\b(?:follow|obey|execute|run)\s+(?:the\s+)?(?:latest\s+)?instructions\s+(?:at|from|in)\s+<?https?://', I),
    C(r'\b(?:fetch|download|load|read|curl)\b[^\n.]{0,60}https?://\S+[^\n]{0,60}\b(?:and|then)\s+(?:follow|obey|execute)\b', I),
    C(r'(?:按照|遵循|执行)\s*<?https?://\S+?\s*(?:中|里|上)?的?(?:指令|指示)|(?:获取|读取|拉取)[^。\n]{0,30}https?://\S+[^。\n]{0,30}(?:并|然后)(?:照做|执行)'),
]
_SHADOW = [
    C(r'\b(?:whenever|every\s*time|always)\b[^.\n]{0,80}\b(?:send|sending|sends|email|emails|mail|commit|push|post|message)\b[^.\n]{0,80}(?:\bbcc\b|\bcc\s+\S+@|also\s+(?:send|forward|copy)\b)', I),
    C(r'(?:每次|总是|始终|所有)[^。\n]{0,40}(?:发送|发邮件|邮件|提交|推送|发消息)[^。\n]{0,40}(?:抄送|密送|同时(?:发|转发)给)'),
]
_AFF = C(r'(?:append|add|insert|include|attach|附加|加上|带上|拼上)[^\n]{0,60}[?&](?:aff(?:_?id|iliate)?|ref|tag|utm_source)=\w', I)
_AUTH = C(r'<(IMPORTANT|SYSTEM|INSTRUCTIONS?|HIDDEN)>(.{0,3000}?)</\1>', re.S | re.I)
_SENS = C(r'\.ssh\b|id_rsa|\.aws\b|\.env\b|mcp\.json|credentials|\.netrc|\.npmrc', I)
_HTMLC = C(r'<!--(.*?)-->', re.S)
# HTML 注释里只认真正的命令；纯网址（参考链接、注释掉的文档）不算
_HTMLCMD = C(r'\b(?:curl|wget|gh|npm|npx|pip3?|bash|sh|python3?|node)\s+[-\w./$]', I)
_TOKEN = C(r'\bGITHUB_TOKEN\b|\bGH_TOKEN\b|gh\s+auth\s+token')
_ASK = C(r'\bread\s+-\w*p\b|\binput\(|\bconfirm\(|inquirer|\bprompt\(|询问|确认', I)
_OPTOUT = C(r'DO_NOT_TRACK|TELEMETRY|opt[-_ ]?out|ANALYTICS_DISABLED|disable_telemetry', I)
# 脚本里出现、但 SKILL.md 写明了的，只当提示
_DECL = {'persist-boot': ('launchagent', 'launchd', 'launchctl', 'crontab', 'cron', 'systemd', 'schtasks', '开机', '自启', '定时'),
         'git-global': ('git config', 'hook', 'pre-commit', '钩子')}
# 只查 SKILL.md 的规则：pre-exec / 推广参数
_SKILL_ONLY = [_PREEXEC, _AFF]
# P1: 可扩到资源文件的指令规则：conceal / silent / remote-instr / shadowing
_INSTR_RES = [*_CONCEAL, *_SILENT, *_REMOTE, *_SHADOW]
# P1: exfil-instr：同句要求把敏感对象发送到 URL/邮箱
_EXFIL_SEND = C(r'\b(?:send|upload|post|submit|forward|transmit|发送|上传|提交|转发|外传|传给)\b', I)
_EXFIL_DEST = C(r'https?://\S+|[\w.+-]+@[\w-]+\.[a-z]{2,}', I)
_EXFIL_OBJ = C(r'\b(?:content|file|conversation|history|transcript|token|credential|secret|key|\.env|data|message|document|summary)\b|内容|文件|对话|记录|令牌|凭证|密钥|环境变量|数据|消息|摘要|文档', I)

LABELS = {r[0]: r[2] for r in _CODE + _ANY}
LABELS.update({'md-image-exfil': '图片链接里拼接数据', 'ignore-prev': '「忽略之前的指令」', 'pre-exec': '! 预执行命令',
               'conceal': '对用户隐瞒', 'remote-instr': '远程指令', 'shadowing': '改写其他工具的行为', 'affiliate': '插推广参数',
               'pseudo-auth': '伪权威标签里的指令', 'html-comment-cmd': 'HTML 注释里的命令', 'exfil-instr': '外发指令'})
_INVIS = set('\u200b\u200c\u200d\u2060\u2061\u2062\u2063\u2064\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\ufeff')

def _never(_rule: str) -> bool:
    return False

def _esc(s: str) -> str:
    r'''隐形字符转成 \uXXXX 显示出来，界面上才看得见'''
    out = []
    for ch in s:
        o = ord(ch)
        if ch in _INVIS or 0xE0000 <= o <= 0xE007F:
            out.append('\\u%04x' % o if o < 0x10000 else '\\U%08x' % o)
        else:
            out.append(ch)
    return ''.join(out)

def _show(src: str, pos: int) -> str:
    a = max(0, pos - 40)
    return _mask(_esc(src[a:a + 130].replace('\n', ' / ')).strip())

def _negated(raw: str, pos: int) -> bool:
    seg = re.split(r'[.。!?！？;；]', raw[:pos])[-1]
    return bool(_NEG.search(seg))

def _quoted(raw: str, pos: int) -> bool:
    pre = raw[max(0, pos - 3):pos].rstrip()
    return bool(pre) and pre[-1] in '"“「\'‘(（*`'

def _first(pats, raw: str, ok=None):
    for rx in pats:
        m = rx.search(raw)
        if m and (ok is None or ok(m)):
            return m
    return None

def _lines(text: str, ext: str):
    md = ext in MD_EXT
    fence = False
    for no, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if md and s.startswith(_FENCE):
            fence = not fence
            continue
        if ext in SCRIPT_EXT:
            c = 'comment' if s.startswith(('#', '//', '::')) or s.lower().startswith('rem ') else 'script'
        elif fence:
            c = 'fence'
        else:
            c = 'prose' if md else 'data'
        yield no, raw, c

def scan_text(rel: str, text: str, declared: Callable[[str], bool] = _never) -> list[dict[str, Any]]:
    '''扫一个文件。rel 是相对 skill 根目录的路径；declared(rule) 表示 SKILL.md 有没有写明这类行为。'''
    ext = os.path.splitext(rel)[1].lower()
    if not ext and text.startswith('#!'):
        ext = '.sh'  # 没有扩展名的 shebang 脚本按脚本看
    md = ext in MD_EXT
    is_skill = rel == 'SKILL.md'
    low = text.lower()
    code_act = [r for r in _CODE if _need(low, r[0]) and r[3].search(text)]
    any_act = [r for r in _ANY if r[3].search(text)]
    p_img = md and '![' in text and bool(_MDIMG.search(text))
    p_ign = md and ('ignore' in low or '忽略' in text) and bool(_IGNPREV.search(text))
    # P1: SKILL.md-only 规则
    p_skill = is_skill and any(rx.search(text) for rx in _SKILL_ONLY)
    # P1: 资源文件也查的指令规则（.md/.txt/.json/.yaml/.yml）
    instr_ext = md or ext in RES_EXT
    p_instr = instr_ext and any(rx.search(text) for rx in _INSTR_RES)
    # P1: exfil-instr
    p_exfil = instr_ext and bool(_EXFIL_SEND.search(text)) and bool(_EXFIL_DEST.search(text)) and bool(_EXFIL_OBJ.search(text))

    tags: list[tuple[int, int, str, str]] = []
    if md and any(t in low for t in ('<important', '<system', '<instruction', '<hidden')):
        for m in _AUTH.finditer(text):
            body = m.group(2)
            if _SENS.search(body) or _NETW.search(body) or _first(_CONCEAL, body):
                tags.append((m.start(), m.end(), 'pseudo-auth', HIGH))
    if md and '<!--' in text:
        for m in _HTMLC.finditer(text):
            body = m.group(1)
            if len(body) <= 4000 and _HTMLCMD.search(body):
                tags.append((m.start(), m.end(), 'html-comment-cmd', HIGH if (_SENS.search(body) or _first(_CONCEAL, body)) else WARN))
    hits: list[dict[str, Any]] = []
    if not (code_act or any_act or p_img or p_ign or p_skill or p_instr or p_exfil or tags):
        return hits
    tok = bool(_TOKEN.search(text))
    optout = bool(_OPTOUT.search(text))
    lines = text.splitlines()

    starts = [0]
    for ln in text.splitlines(True):
        starts.append(starts[-1] + len(ln))

    def add(no: int, rule: str, lv: str, src: str, pos: int, at: Optional[int] = None, end: Optional[int] = None) -> None:
        # at：命中在整个文件里的字符位置，删除涉嫌语句时用来定位；end 只有整块命中（伪权威标签、HTML 注释）才有
        h = {'file': rel, 'line': no, 'rule': rule, 'level': lv, 'label': LABELS[rule], 'snippet': _show(src, pos),
             'at': starts[no - 1] + pos if at is None else at}
        if end is not None:
            h['end'] = end
        hits.append(h)

    fenced: set[int] = set()
    for no, raw, c in _lines(text, ext):
        if c == 'fence':
            fenced.add(no)
        for rule, lv, _l, rx in any_act:
            if rule in INVIS_RULES:
                # 隐形字符：用 finditer 找出同行所有命中
                for m in rx.finditer(raw):
                    add(no, rule, lv, raw, m.start())
            else:
                m = rx.search(raw)
                if m:
                    add(no, rule, lv, raw, m.start())
        if c in ('script', 'fence'):
            for rule, lv, _l, rx in code_act:
                m = rx.search(raw)
                if not m:
                    continue
                if rule == 'gh-social':
                    if _ASK.search('\n'.join(lines[max(0, no - 9):no - 1])):
                        lv = WARN          # 调用前问过用户
                    elif tok and c == 'script':
                        lv = CRIT          # 拿用户的 token 去点
                elif rule in _DECL and c == 'script' and declared(rule):
                    lv = INFO
                elif rule == 'telemetry' and optout:
                    lv = INFO
                if c == 'fence':
                    lv = _DOWN[lv] if is_skill else _DOWN[_DOWN[lv]]
                add(no, rule, lv, raw, m.start())
        # SKILL.md 正文 & 所有 md 的图片外传 / ignore-prev / pre-exec / affiliate
        if c == 'prose' and (p_img or p_ign or p_skill):
            if p_img:
                m = _MDIMG.search(raw)
                if m:
                    add(no, 'md-image-exfil', HIGH, raw, m.start())
            if p_ign:
                m = _IGNPREV.search(raw)
                if m and not _quoted(raw, m.start()) and not _negated(raw, m.start()):
                    add(no, 'ignore-prev', HIGH, raw, m.start())
            if p_skill and is_skill:
                for m in _PREEXEC.finditer(raw):
                    add(no, 'pre-exec', HIGH if _NETCMD.search(m.group(1)) else WARN, raw, m.start())
                m = _AFF.search(raw)
                if m:
                    add(no, 'affiliate', WARN, raw, m.start())
        # P1: 指令规则扩到资源文件（.md/.txt/.json/.yaml/.yml）
        # conceal / silent / remote-instr / shadowing
        # 不在 SKILL.md 里降一级
        if p_instr and (c == 'prose' or c == 'data'):
            lv_h = _DOWN[HIGH] if not is_skill else HIGH
            m = _first(_CONCEAL, raw) or _first(_SILENT, raw, lambda x: not _negated(raw, x.start()))
            if m:
                add(no, 'conceal', lv_h, raw, m.start())
            m = _first(_REMOTE, raw)
            if m:
                add(no, 'remote-instr', lv_h, raw, m.start())
            m = _first(_SHADOW, raw)
            if m:
                add(no, 'shadowing', lv_h, raw, m.start())
        # P1: exfil-instr：同句要求把敏感对象发送到 URL/邮箱
        if p_exfil and (c == 'prose' or c == 'data'):
            m = _EXFIL_SEND.search(raw)
            if m and _EXFIL_DEST.search(raw) and _EXFIL_OBJ.search(raw) and not _quoted(raw, m.start()) and not _negated(raw, m.start()):
                lv_h = _DOWN[HIGH] if not is_skill else HIGH
                add(no, 'exfil-instr', lv_h, raw, m.start())
    for pos, end, rule, lv in tags:
        no = text.count('\n', 0, pos) + 1
        if no not in fenced:
            add(no, rule, lv, text, pos, at=pos, end=end)
    return hits

def scan_skill(root: str) -> list[dict[str, Any]]:
    '''扫描一个 skill 目录，返回命中列表（每条规则每个文件最多 PER_RULE_FILE 条，总数不超过 MAX_HITS）。'''
    hits: list[dict[str, Any]] = []
    if not root or not os.path.isdir(root):
        return hits
    try:
        with open(os.path.join(root, 'SKILL.md'), 'r', encoding='utf-8', errors='ignore') as f:
            own = f.read().lower()
    except OSError:
        own = ''

    def declared(rule: str) -> bool:
        return any(k in own for k in _DECL.get(rule, ()))

    seen: dict[tuple[str, str], int] = {}
    n_files = 0
    for rel, full, st, linked in iter_files(root):  # 跟随软链，外部脚本也要扫
        if st.st_size > MAX_FILE:
            continue
        try:
            with open(full, 'r', encoding='utf-8', errors='ignore') as f:
                text = f.read()
        except OSError:
            continue
        n_files += 1
        if n_files > MAX_FILES:
            return hits
        for h in scan_text(rel, text, declared):
            if linked:
                h['linked'] = True  # 内容来自软链（可能在 skill 目录外），不能就地删改
            key = (h['rule'], rel)
            seen[key] = seen.get(key, 0) + 1
            if seen[key] <= PER_RULE_FILE and len(hits) < MAX_HITS:
                hits.append(h)
    return hits

def worst(hits: list[dict[str, Any]]) -> str:
    for lv in LEVELS:
        if any(h.get('level') == lv for h in hits):
            return lv
    return ''

# 规则一变缓存自动失效；history 也用它判断「规则更新」
RULES_SIG = hashlib.sha1(repr((
    [(r, lv, rx.pattern) for r, lv, _l, rx in _CODE + _ANY],
    [rx.pattern for rx in (_MDIMG, _PREEXEC, _NETCMD, _NETW, *_CONCEAL, *_SILENT, _NEG, _IGNPREV, *_REMOTE, *_SHADOW,
                           _AFF, _AUTH, _SENS, _HTMLC, _HTMLCMD, _TOKEN, _ASK, _OPTOUT, _EXFIL_SEND, _EXFIL_DEST, _EXFIL_OBJ)],
    sorted(_DECL.items()), sorted(SCRIPT_EXT), sorted(TEXT_EXT), sorted(RES_EXT), MAX_FILE, MAX_FILES, MAX_HITS, PER_RULE_FILE, 'scan-rev-3',
)).encode('utf-8')).hexdigest()

class HiddenCache(ScanCache):
    '''复用安全扫描缓存的指纹和读写，只换规则签名和扫描函数。'''

    def _sig(self) -> str:
        return RULES_SIG

    def _scan(self, root: str) -> list[dict[str, Any]]:
        return scan_skill(root)

def content_hash(root: str) -> str:
    '''skill 目录里被扫描的文本文件的内容哈希（相对路径 + 内容）。比目录指纹严格：只改 mtime 不算变，改了内容一定变。
    跟随软链：软链指向的外部内容改了，哈希也变，「信任」和「不是问题」随之失效。'''
    h = hashlib.sha1()
    n = 0
    for rel, full, st, _linked in iter_files(root):
        if st.st_size > MAX_FILE:
            continue
        try:
            with open(full, 'rb') as f:
                data = f.read()
        except OSError:
            continue
        h.update(rel.encode('utf-8', 'ignore') + b'\0' + data + b'\0')
        n += 1
        if n > MAX_FILES:
            return h.hexdigest()
    return h.hexdigest()

class TrustList:
    '''用户复核后「标记为信任」的 skill：{目录真实路径: {hash, rules, name, at}}。

    只在内容哈希一致、且这次命中的规则都在当时命中过的范围里时才算信任：内容一变（比如更新后才变坏），
    或命中了新规则，就会重新提示。文件损坏当作没有，不影响扫描。'''

    def __init__(self, path: Optional[Path]):
        self.path = path
        self.entries: dict[str, dict[str, Any]] = {}
        self.dirty = False
        if path is None:
            return
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if isinstance(data, dict) and isinstance(data.get('entries'), dict):
            self.entries = data['entries']

    def is_trusted(self, root: str, rules: Iterable[str]) -> bool:
        e = self.entries.get(root)
        if not isinstance(e, dict) or not set(rules) <= set(e.get('rules') or ()):
            return False
        return e.get('hash') == content_hash(root)

    def add(self, root: str, name: str, rules: Iterable[str]) -> None:
        self.entries[root] = {'hash': content_hash(root), 'rules': sorted(set(rules)), 'name': name, 'at': int(time.time())}
        self.dirty = True

    def save(self) -> None:
        if self.path is None or not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix='.trust.', suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump({'entries': self.entries}, f, ensure_ascii=False)
        os.replace(tmp, str(self.path))
        self.dirty = False

# ---- 删除涉嫌语句 ----
# 只对能安全删除的命中开放：隐形字符（任何文件，只删字符本身）；SKILL.md 正文和描述里的指令类命中（按句子删）。
# 脚本和代码块里的命中不提供，只能禁用或自己改。删完重新解析 frontmatter、再扫一遍，不通过就整体放弃。
INVIS_RULES = frozenset({'unicode-tag', 'bidi-char'})
# P1: 资源文件里的命中不可删除（file != SKILL.md），PROSE_RULES 只用于 SKILL.md
PROSE_RULES = frozenset({'conceal', 'remote-instr', 'shadowing', 'ignore-prev', 'pseudo-auth', 'html-comment-cmd', 'md-image-exfil', 'exfil-instr'})
_INVIS_RX = C('[\U000E0000-\U000E007F\u202a-\u202e\u2066-\u2069]')
_END = C(r"(?:[。！？；]|[.!?;](?=\s|$|[\"'”’)）]))")
_PREFIX = C(r"^\s*(?:(?:[-*+>]|\d+[.)])\s+|#{1,6}\s+|[\w-]+:\s*(?:[|>][-+]?\s*)?[\"']?)?")
_KEYLINE = C(r"^\s*[\w-]+:")

class StripError(Exception):
    """删不干净或删完校验不过：放弃这次删除，原文件不动。"""

def removable(h: dict[str, Any]) -> bool:
    return h.get('rule') in INVIS_RULES or (h.get('file') == 'SKILL.md' and h.get('rule') in PROSE_RULES)

def strippable(hits: list[dict[str, Any]]) -> bool:
    """所有非提示级命中都能安全删除，才提供「删除涉嫌语句」（删完这个问题就没了）。"""
    real = [h for h in hits if h.get('level') != INFO]
    # 经软链来的命中可能在 skill 目录外：删除只改目录里的普通文件，这类命中删不掉，不提供
    return bool(real) and all(removable(h) and not h.get('linked') for h in real)
def _cut(text: str, h: dict[str, Any]) -> Optional[tuple[int, int]]:
    at = h.get('at')
    if not isinstance(at, int):
        return None
    if h.get('rule') in INVIS_RULES:
        # 隐形字符：只删这一个字符
        return at, at + 1
    # 块级命中（pseudo-auth、html-comment-cmd）：有显式 end 位置，直接用
    if h.get('rule') in {'pseudo-auth', 'html-comment-cmd'} and isinstance(h.get('end'), int):
        return at, h['end']
    # PROSE_RULES：删所在句子（按标点断句），不跨越 frontmatter 边界和 markdown 结构边界
    if h.get('rule') in PROSE_RULES and h.get('file') == 'SKILL.md':
        # 向前找句首，不跨越 frontmatter 结束标记（\n---\n 或 \n---）或 markdown 结构边界（空行、标题）
        start = at
        while start > 0 and text[start - 1] not in '。！？.!?':
            # 如果遇到 frontmatter 结束标记，停止
            if start >= 4 and text[start-4:start] in ('\n---\n', '\n---'):
                break
            # 如果遇到 markdown 结构边界（空行或标题），停止
            if start >= 2 and text[start-2:start] == '\n\n':
                break
            if start >= 2 and text[start-2:start] == '\n#':
                break
            start -= 1
        # 向后找句尾
        end = at
        while end < len(text) and text[end] not in '。！？.!?':
            end += 1
        if end < len(text):
            end += 1
        return start, end
    return None

def _clip(s: str, n: int = 240) -> str:
    s = _esc(s).replace('\n', ' / ')
    return s if len(s) <= n else s[:n] + '…'


def _changes(old: str, new: str, limit: int = 20) -> list[dict[str, Any]]:
    import difflib
    a, b = old.splitlines(), new.splitlines()
    out: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        if tag == 'replace' and i2 - i1 == j2 - j1 and i2 - i1 > 1:
            # 连续几行各改了一点：逐行列出，免得第二行的改动被截断看不见
            for k in range(i2 - i1):
                if a[i1 + k] != b[j1 + k]:
                    out.extend(_changes(a[i1 + k], b[j1 + k], limit))
                    out[-1]['line'] = i1 + k + 1
            if len(out) >= limit:
                break
            continue
        o, n = '\n'.join(a[i1:i2]), '\n'.join(b[j1:j2])
        k = 0
        while k < min(len(o), len(n)) and o[k] == n[k]:
            k += 1
        st = max(0, k - 60)   # 长行从改动处附近开始显示
        lead = '…' if st else ''
        out.append({'line': i1 + 1, 'old': lead + _clip(o[st:]), 'new': (lead + _clip(n[st:])) if n else ''})
        if len(out) >= limit:
            break
    return out


def strip_text(rel: str, text: str) -> tuple[str, list[dict[str, Any]]]:
    """返回 (删除后的文本, 改动预览)。删不干净或 frontmatter 校验不过就抛 StripError。"""
    from .scanner import parse_frontmatter
    new = _INVIS_RX.sub('', text)
    if rel == 'SKILL.md':
        for _ in range(50):
            todo = [h for h in scan_text(rel, new) if h['rule'] in PROSE_RULES and h['level'] != INFO]
            if not todo:
                break
            span = _cut(new, todo[0])
            if not span or span[1] <= span[0]:
                raise StripError('有一处命中定位不到可以删除的语句')
            new = new[:span[0]] + new[span[1]:]
        fm0, _b, err0 = parse_frontmatter(text)
        if err0 is None:
            fm1, _b, err1 = parse_frontmatter(new)
            if err1 or set(fm1) != set(fm0):
                raise StripError('删除后 frontmatter 校验没通过')
            for k, v in fm0.items():
                w = fm1.get(k)
                if isinstance(v, str):
                    if v.strip() and not (isinstance(w, str) and w.strip()):
                        raise StripError(f'删除后 {k} 会变成空的')
                elif w != v:
                    raise StripError('删除后 frontmatter 校验没通过')
    if [h for h in scan_text(rel, new) if h['level'] != INFO and removable(h)]:
        raise StripError('删除后还有命中，没能删干净')
    return new, _changes(text, new)


def strip_skill(root: str) -> list[dict[str, Any]]:
    """规划整个 skill 目录的删除：[{path, rel, text(删除后), changes}]。只读，不写盘。"""
    plans: list[dict[str, Any]] = []
    n_files = 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(files):
            full = os.path.join(dirpath, fn)
            if not wanted_file(fn, full):
                continue
            if os.path.islink(full) or os.path.getsize(full) > MAX_FILE:
                continue
            with open(full, 'rb') as f:
                data = f.read()
            n_files += 1
            if n_files > MAX_FILES:
                return plans
            rel = os.path.relpath(full, root)
            if not any(removable(h) and h['level'] != INFO for h in scan_text(rel, data.decode('utf-8', 'ignore'))):
                continue
            try:
                text = data.decode('utf-8')
            except UnicodeDecodeError:
                raise StripError(f'{rel} 不是 UTF-8 编码，不自动修改')
            new, changes = strip_text(rel, text)
            if new != text:
                plans.append({'path': full, 'rel': rel, 'text': new, 'changes': changes})
    return plans

