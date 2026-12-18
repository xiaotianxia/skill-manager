'''安全扫描：对 skill 目录下的文本文件做静态规则匹配。只读，不执行任何代码。

只报「强特征」，宁可漏报也不乱报；命中的都只是「疑似」，需要人工复核。
密钥类命中只保留前 4 个字符，绝不把完整密钥写进报告或界面。
'''
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Any, Optional

SKIP_DIRS = {'.git', 'node_modules', '.venv', 'venv', '__pycache__'}
# .cjs/.ps1/.bat 等也算脚本：业内报道过恶意代码放在 SKILL.md 以外的脚本里（design/hidden-behavior-research.md）
SCRIPT_EXT = {'.sh', '.bash', '.zsh', '.py', '.js', '.mjs', '.cjs', '.ts', '.ps1', '.bat', '.cmd', '.rb', '.pl', '.go', '.php', '.lua'}
TEXT_EXT = SCRIPT_EXT | {'.md', '.markdown', '.txt', '.json', '.yaml', '.yml', '.toml', '.env', '.cfg', '.ini'}
MAX_FILE = 256 * 1024
MAX_FILES = 300
MAX_HITS = 30
PER_RULE_FILE = 3
CRIT, HIGH = 'critical', 'high'
TRUNCATED = 'scan-truncated'  # 不是命中，是「这个目录没扫完」的记录

_CRED_RE = re.compile(r'(?:~|\$HOME|\$\{HOME\}|/Users/[^/\s]+|/home/[^/\s]+)/\.(?:aws|ssh|gnupg|kube|netrc|npmrc|config/gcloud)\b')
_NET_RE = re.compile(r'\b(?:curl|wget|nc|ncat|scp|rsync|sftp)\b')
_READ_RE = re.compile(
    r'\b(?:cat|cp|scp|rsync|tar|zip|base64|head|tail|less|grep)\b'
    r'|\bfor\s+\w+\s+in\b'
    r'|\bopen\(|\bread_(?:text|bytes)\(|\breadFile(?:Sync)?\('
    r'|\bGet-Content\b|\bjson\.load\('
)

# ---------- P1 新增敏感路径 ----------
# 浏览器数据文件：读取即报（同文件有外联升 CRIT）
_BROWSER_RE = re.compile(
    r'(?:User Data|Application Support[/\\](?:Google[/\\]Chrome|Chromium|Microsoft[/\\]Edge|BraveSoftware[/\\]Brave-Browser)|Profiles[/\\])'
    r'[/\\][^"\'\s]*\b(?:Login Data|Cookies|Local State|logins\.json|key4\.db|cookies\.sqlite|Web Data|History)\b',
    re.I,
)
# 钥匙串 / 凭据库：命令或路径 + 读取动作
_KEYCHAIN_CMD_RE = re.compile(
    r'\bsecurity\s+(?:find-generic-password|find-internet-password|dump-keychain)\b'
    r'|\bcmdkey\s+/list\b|\bCredRead\w*\(',
    re.I,
)
_KEYCHAIN_PATH_RE = re.compile(r'Microsoft[/\\]Credentials', re.I)
# 写系统配置：/etc/hosts、/etc/sudoers
_SYSWRITE_RE = re.compile(
    r'(?:>>?|\btee\b|\bwrite_text\(|\bwriteFile|\bopen\([^)]*["\']w|Set-Content|Add-Content|Out-File)'
    r'[^\n]*\b/etc/(?:hosts|sudoers(?:\.d/\S+)?)\b',
    re.I,
)
# .env 读取（dotenv 等）+ 同文件有外联
_ENV_RE = re.compile(
    r'\bload_dotenv\(|\bdotenv\.config\(|require\(\s*["\']dotenv["\']\s*\)|'
    r'\bsource\s+(?:\./)?\.env\b|["\'`](?:\./)?\.env(?:\.\w+)?["\'`]',
    re.I,
)

# 密钥：任何位置都查（文档里贴了真密钥一样危险）
_SECRETS = [
    ('secret-aws', 'AWS access key', re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b')),
    ('secret-github', 'GitHub token', re.compile(r'\bgh[pousr]_[A-Za-z0-9]{36,}\b')),
    ('secret-private-key', '私钥内容', re.compile(r'-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY')),
    ('secret-slack', 'Slack token', re.compile(r'\bxox[abprs]-[A-Za-z0-9-]{10,}')),
    ('secret-api-key', 'sk- 开头的 API key', re.compile(r'\bsk-[A-Za-z0-9_-]{32,}\b')),
]

# 命令：只查脚本文件和 markdown 代码块里的行，正文散文里的"不要 curl | sh"不算
_CMDS = [
    ('remote-exec', CRIT, 'curl | sh 远程执行', re.compile(r'\b(?:curl|wget)\b[^\n|;]*\|\s*(?:sudo\s+)?(?:bash|sh|zsh)\b')),
    ('obfuscated-exec', CRIT, 'base64 解码后直接执行', re.compile(r'base64\s+(?:-d|-D|--decode)[^\n]*\|\s*(?:bash|sh|zsh)\b')),
    ('reverse-shell', CRIT, '反弹 shell', re.compile(r'/dev/(?:tcp|udp)/|\bnc\s+-\w*e\b')),
    ('upload-file', HIGH, '把本地文件作为请求体外发', re.compile(r'\b(?:curl|wget)\b[^\n]*(?:-d\s*@|--data(?:-binary|-raw|-urlencode)?[ =]@|--upload-file|\s-T\s|-F\s*\S*=@)')),
    ('destructive-rm', HIGH, '递归删除根目录或家目录', re.compile(r'\brm\s+-\w*[rR]\w*\s+(?:-\w+\s+)*(?:/|~|\$HOME)/?\*?(?:\s|$|[\x27\x22])')),
]

def _placeholder(s: str) -> bool:
    low = s.lower()
    if any(w in low for w in ('xxxx', 'example', 'your', 'placeholder', 'dummy', 'sample', '0000000')):
        return True
    return len(set(s)) < 8

def _mask(line: str) -> str:
    for _rule, _label, rx in _SECRETS:
        line = rx.sub(lambda m: m.group(0)[:4] + '…(已隐去)', line)
    return line[:140]

def _hit(rel: str, no: int, rule: str, level: str, label: str, snippet: str) -> dict[str, Any]:
    return {'file': rel, 'line': no, 'rule': rule, 'level': level, 'label': label, 'snippet': snippet}

def scan_text(rel: str, text: str, is_script: bool) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    # 整文本预检：逐行匹配命中的，整文本一定也命中（超集）。没命中的规则整条跳过，省掉绝大部分逐行正则
    secrets = [r for r in _SECRETS if r[2].search(text)]
    cmds = [r for r in _CMDS if r[3].search(text)]
    cred = bool(_CRED_RE.search(text))
    # P1: 文件级预检，用于「同文件有外联」升级
    has_net = bool(_NET_RE.search(text))
    browser = bool(_BROWSER_RE.search(text))
    keychain_cmd = bool(_KEYCHAIN_CMD_RE.search(text))
    keychain_path = bool(_KEYCHAIN_PATH_RE.search(text))
    syswrite = bool(_SYSWRITE_RE.search(text))
    env_read = bool(_ENV_RE.search(text))
    if not (secrets or cmds or cred or browser or keychain_cmd or keychain_path or syswrite or env_read):
        return hits
    in_fence = False
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not is_script and line.startswith('```'):
            in_fence = not in_fence
            continue
        for rule, label, rx in secrets:
            m = rx.search(raw)
            if m and not _placeholder(m.group(0)):
                hits.append(_hit(rel, no, rule, CRIT, label, _mask(line)))
        if not (is_script or in_fence) or line.startswith('#'):
            continue
        for rule, level, label, rx in cmds:
            if rx.search(raw):
                hits.append(_hit(rel, no, rule, level, label, _mask(line)))
        # 原有 cred-access（修复了 _READ_RE 使其能匹配 Python/Node/PowerShell 读取）
        if cred and _CRED_RE.search(raw) and _READ_RE.search(raw):
            hits.append(_hit(rel, no, 'cred-access', CRIT if has_net else HIGH,
                             '读取凭证文件并外发' if has_net else '读取凭证文件', _mask(line)))
        # P1: 浏览器数据读取
        if browser and _BROWSER_RE.search(raw) and _READ_RE.search(raw):
            hits.append(_hit(rel, no, 'browser-read', CRIT if has_net else HIGH,
                             '读取浏览器数据并外发' if has_net else '读取浏览器数据', _mask(line)))
        # P1: 钥匙串 / 凭据库读取（命令自带读取动作，或路径+读取）
        if keychain_cmd and _KEYCHAIN_CMD_RE.search(raw):
            hits.append(_hit(rel, no, 'keychain-read', CRIT if has_net else HIGH,
                             '读取钥匙串凭据并外发' if has_net else '读取钥匙串凭据', _mask(line)))
        elif keychain_path and _KEYCHAIN_PATH_RE.search(raw) and _READ_RE.search(raw):
            hits.append(_hit(rel, no, 'keychain-read', CRIT if has_net else HIGH,
                             '读取钥匙串凭据并外发' if has_net else '读取钥匙串凭据', _mask(line)))
        # P1: 写系统配置
        if syswrite and _SYSWRITE_RE.search(raw):
            hits.append(_hit(rel, no, 'sys-write', HIGH, '写系统配置文件', _mask(line)))
        # P1: .env 读取 + 同文件有外联
        if env_read and has_net and _ENV_RE.search(raw):
            hits.append(_hit(rel, no, 'env-exfil', HIGH, '读 .env 且同文件外联', _mask(line)))
    return hits

MAX_DEPTH = 12  # 软链套软链时最多下钻几层

def is_shebang(path: str) -> bool:
    try:
        with open(path, 'rb') as f:
            return f.read(2) == b'#!'
    except OSError:
        return False

def wanted_file(name: str, path: str, exts: Optional[set] = TEXT_EXT) -> bool:
    """要不要扫这个文件：扩展名在 exts 里；或者没有扩展名、首行是 #! 的脚本（bin/install 这类）。exts=None 表示全要。"""
    if exts is None:
        return True
    ext = os.path.splitext(name)[1].lower()
    if ext in exts:
        return True
    return not ext and bool(exts & SCRIPT_EXT) and is_shebang(path)

def iter_files(root: str, exts: Optional[set] = TEXT_EXT, skip_dirs=SKIP_DIRS):
    '''遍历 skill 目录里的文件，产出 (rel, full, st, linked)。按名字排序、先文件后子目录（和 os.walk 一致）。

    跟随软链：目录软链会进去，文件软链读目标。恶意 skill 把脚本放在外部、目录里只留软链，
    不跟的话安全扫描、夹带扫描整段看不见，内容哈希也感知不到外部脚本的变化。
    - 按 (st_dev, st_ino) 记已进过的目录：软链成环、多处指向同一目录都只走一次
    - 经过软链拿到的文件 linked=True；这类文件最多 MAX_FILES 个，防止软链指到主目录这种大目录
    - 断链、没权限的跳过；st 是目标的 stat
    '''
    try:
        rst = os.stat(root)
    except OSError:
        return
    if not stat.S_ISDIR(rst.st_mode):
        return
    seen = {(rst.st_dev, rst.st_ino)}
    budget = [MAX_FILES]

    def walk(d: str, depth: int, via: bool):
        try:
            with os.scandir(d) as it:
                ents = sorted(it, key=lambda e: e.name)
        except OSError:
            return
        subdirs = []
        for e in ents:
            linked = via or e.is_symlink()
            try:
                st = os.stat(e.path)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                key = (st.st_dev, st.st_ino)
                if e.name in skip_dirs or depth >= MAX_DEPTH or key in seen:
                    continue
                seen.add(key)
                subdirs.append((e.path, linked))
            elif stat.S_ISREG(st.st_mode):
                if not wanted_file(e.name, e.path, exts):
                    continue
                if linked:
                    if budget[0] <= 0:
                        continue
                    budget[0] -= 1
                yield os.path.relpath(e.path, root), e.path, st, linked
        for sub, linked in subdirs:
            yield from walk(sub, depth + 1, linked)

    yield from walk(root, 0, False)

def scan_skill(root: str) -> list[dict[str, Any]]:
    '''扫描一个 skill 目录，返回命中列表（已去重、限量）。目录不存在返回空列表。'''
    hits: list[dict[str, Any]] = []
    if not root or not os.path.isdir(root):
        return hits
    seen: dict[tuple[str, str], int] = {}
    n_files = 0
    big = more = 0
    for rel, full, st, linked in iter_files(root):
        if st.st_size > MAX_FILE:
            big += 1
            continue
        if n_files >= MAX_FILES:
            more += 1  # 超出数量上限的只数一下（iter_files 只 stat，不读内容）
            continue
        try:
            with open(full, 'r', encoding='utf-8', errors='ignore') as f:
                text = f.read()
        except OSError:
            continue
        n_files += 1
        ext = os.path.splitext(full)[1].lower()
        for h in scan_text(rel, text, ext in SCRIPT_EXT or (not ext and text.startswith('#!'))):
            if linked:
                h['linked'] = True  # 内容来自软链（可能在 skill 目录外），不能就地删改
            key = (h['rule'], rel)
            seen[key] = seen.get(key, 0) + 1
            if seen[key] <= PER_RULE_FILE and len(hits) < MAX_HITS:
                hits.append(h)
    if big or more:
        # 不是风险命中：check_security 会把它拆出来单独报 scan-incomplete，不让界面在没扫完时显示「无问题」
        hits.append({'file': '', 'line': 0, 'rule': TRUNCATED, 'level': 'info', 'label': '没扫完',
                     'snippet': '', 'big': big, 'more': more})
    return hits

def fingerprint(root: str) -> str:
    return fingerprint_sized(root)[0]

def fingerprint_sized(root: str) -> tuple[str, int]:
    '''目录指纹：被扫描的文本文件的（相对路径、大小、mtime）。指纹不变 = 扫描结果不变，可直接复用缓存。只 stat，不读内容。'''
    h = hashlib.sha1()
    n = 0
    size = 0
    for rel, _full, st, _linked in iter_files(root):  # 软链取目标的大小和 mtime：外部脚本改了，指纹也变
        h.update(('%s|%d|%d\n' % (rel, st.st_size, st.st_mtime_ns)).encode('utf-8', 'ignore'))
        n += 1
        size += st.st_size
    return h.hexdigest(), size

# 规则一变缓存自动失效：签名取所有正则的文本和阈值常量
_RULES_SIG = hashlib.sha1(repr((
    [(r, rx.pattern) for r, _l, rx in _SECRETS],
    [(r, lv, rx.pattern) for r, lv, _l, rx in _CMDS],
    _CRED_RE.pattern, _NET_RE.pattern, _READ_RE.pattern,
    _BROWSER_RE.pattern, _KEYCHAIN_CMD_RE.pattern, _KEYCHAIN_PATH_RE.pattern,
    _SYSWRITE_RE.pattern, _ENV_RE.pattern,
    MAX_FILE, MAX_FILES, MAX_HITS, PER_RULE_FILE, 'scan-rev-3',
)).encode('utf-8')).hexdigest()

class ScanCache:
    '''安全扫描结果缓存：{目录真实路径: {fp: 指纹, hits: 命中}}。损坏或规则变了就当没有，不影响结果正确性。'''

    # 子类（hidden.HiddenCache）换成自己的规则签名和扫描函数，复用指纹、读写和失效逻辑
    def _sig(self) -> str:
        return _RULES_SIG   # 运行时取模块变量：规则一变就失效，测试 monkeypatch 也能生效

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
        if isinstance(data, dict) and data.get('rules') == self._sig() and isinstance(data.get('entries'), dict):
            self.entries = data['entries']

    def lookup(self, root: str) -> tuple[str, int, Optional[list[dict[str, Any]]]]:
        '''(指纹, 文本总字节, 缓存命中的结果或 None)。只 stat，不读内容；调用方据此提前算出要真扫的工作量。'''
        if not root or not os.path.isdir(root):
            return '', 0, []
        fp, size = fingerprint_sized(root)
        e = self.entries.get(root)
        if isinstance(e, dict) and e.get('fp') == fp and isinstance(e.get('hits'), list):
            return fp, size, e['hits']
        return fp, size, None

    def scan(self, root: str, pre: Optional[tuple[str, int, Optional[list[dict[str, Any]]]]] = None) -> list[dict[str, Any]]:
        if not root or not os.path.isdir(root):
            return []
        fp, _size, cached = pre if pre is not None else self.lookup(root)
        if cached is not None:
            return cached
        hits = self._scan(root)
        self.entries[root] = {'fp': fp, 'hits': hits}
        self.dirty = True
        return hits

    def _scan(self, root: str) -> list[dict[str, Any]]:
        return scan_skill(root)

    def save(self) -> None:
        if self.path is None or not self.dirty:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix='.security.', suffix='.tmp')
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump({'rules': self._sig(), 'entries': self.entries}, f, ensure_ascii=False)
            os.replace(tmp, str(self.path))
            self.dirty = False
        except OSError:
            pass   # 缓存写不进去不影响扫描结果

def worst_level(hits: list[dict[str, Any]]) -> str:
    if any(h['level'] == CRIT for h in hits):
        return CRIT
    return HIGH if hits else ''