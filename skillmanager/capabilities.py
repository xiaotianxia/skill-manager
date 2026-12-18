'''能力清单：从 skill 的脚本和代码块里静态抽出它实际会做的事。

抽四类：联网、读写 skill 目录外的文件、执行命令、密钥类环境变量。
这是审查清单第 1、2、3、6 条的公共底座（docs/audit-checklist-plan.md §1）。
P0 只抽取、只展示，不出任何问题，也不参与扣分，所以没有并进 history.rules_signature()。

- 只读静态匹配，不执行代码、不联网。结果是近似的：用变量拼出来的地址和路径会漏掉，
  所以界面写「没有检测到」，不写「没有」。
- 只看脚本里的非注释行和 markdown 代码块，正文散文不算能力（复用 hidden._lines 的行分类）。
- 位置分三种：script（脚本）、skill（SKILL.md 代码块）、doc（其他文档的代码块）。
  doc 只算示例，不计入 summary 和 needs。
- 按目录指纹缓存，和安全扫描同口径（只 stat 不读内容）。
'''
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Optional

from . import config
from .hidden import MD_EXT, _lines
from .security import MAX_FILE, MAX_FILES, SCRIPT_EXT, _mask, fingerprint_sized, iter_files

MAX_ITEMS = 40   # 每类最多带多少条证据给界面；summary 按全部条目算
CATS = ('net', 'read', 'write', 'exec', 'env')
C = re.compile
I = re.I
_SEP = r'[^\s"\'`()<>|;,{}\[\]]'

# ---------- 外联 ----------
_NET = [
    ('curl', C(r'\b(?:curl|wget)\b')),
    ('powershell', C(r'(?i:\bInvoke-(?:WebRequest|RestMethod)\b)|\b(?:iwr|irm)\s+\S')),
    ('requests', C(r'\brequests\.(?:get|post|put|patch|delete|head|request|Session)\b')),
    ('httpx', C(r'\bhttpx\.(?:get|post|put|patch|delete|head|request|Client|AsyncClient)\b')),
    ('urllib', C(r'\burlopen\(|\burllib\.request\.Request\(|\bhttp\.client\.HTTPS?Connection\(')),
    ('fetch', C(r'(?<![\w.])fetch\(')),
    ('axios', C(r'\baxios(?:\.(?:get|post|put|patch|delete|request|create))?\(')),
    ('gh', C(r'\bgh\s+(?:api|pr|issue|release|repo|gist|workflow|run)\b')),
    ('git', C(r'\bgit\s+(?:clone|fetch|pull|push|ls-remote)\b')),
]
_URL = C(r'https?://([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*)')
_METHOD = C(r'(?:-X\s*|--request[ =])["\']?(POST|PUT|PATCH|DELETE)\b|(?i:-Method\s+["\']?(post|put|patch|delete)\b)'
            r'|\bmethod\s*[:=]\s*["\'](POST|PUT|PATCH|DELETE|post|put|patch|delete)["\']|\.(post|put|patch|delete)\(')
_BODY = C(r'(?:^|\s)(?:-d|--data(?:-binary|-raw|-urlencode)?|-F|--form|-T|--upload-file|--json)(?=[\s=@"\'])|(?i:\s-Body\s)'
          r'|\bgh\s+(?:pr|issue|release|gist|repo)\s+(?:create|edit|comment|merge|close|delete|upload|fork)\b'
          r'|\bgh\s+api\b.*\s(?:-f|-F|--field|--raw-field|--input)\s')
_PUSH = C(r'\bgit\s+push\b')
_LOCAL_HOSTS = frozenset({'localhost', '0.0.0.0', 'json-schema.org', 'w3.org', 'www.w3.org', 'schema.org', 'www.schema.org',
                          'schemas.xmlsoap.org'})
_PLACEHOLDER_TLD = frozenset({'test', 'invalid', 'local', 'localhost', 'example', 'internal'})


def ignored_host(host: str) -> bool:
    '''本地、示例、占位的地址不算外联。'''
    h = host.lower().rstrip('.')
    if h in _LOCAL_HOSTS or h.startswith('127.'):
        return True
    parts = h.split('.')
    if len(parts) < 2 or parts[-1] in _PLACEHOLDER_TLD or parts[-2] == 'example':
        return True
    return any(w in h for w in ('your-', 'your_', 'yourdomain', 'xxx', 'placeholder'))


# ---------- 文件 ----------
_HOME = (r'(?:~|\$HOME|\$\{HOME\}|%USERPROFILE%|%APPDATA%|%LOCALAPPDATA%|\$env:(?:USERPROFILE|APPDATA|LOCALAPPDATA|HOME)'
         r'|/Users/[\w.-]+|/home/[\w.-]+|[Cc]:[\\/]+Users[\\/]+[\w.-]+)')
_PATH = C(r'(?<![\w.$%-])(' + _HOME + r'[\\/]' + _SEP + r'*|/etc/' + _SEP + r'+|/Library/' + _SEP + r'+|[Cc]:[\\/]+Windows[\\/]' + _SEP + r'+)')
_BARE_HOME = C(_HOME + r'[\\/]*')
_HOMEJOIN = [
    C(r'Path\.home\(\)\s*/\s*["\']([^"\']+)["\']'),
    C(r'expanduser\(\s*["\']~["\']\s*\)\s*,\s*["\']([^"\']+)["\']'),
    C(r'homedir\(\)\s*,\s*["\'`]([^"\'`]+)["\'`]'),
]
_DOTENV = C(r'["\'`](?:\./)?(\.env(?:\.\w+)?)["\'`]|\bload_dotenv\(|\bdotenv\.config\(|require\(\s*["\']dotenv["\']\s*\)|\bsource\s+(?:\./)?\.env\b')
_KEYCMD = C(r'\bsecurity\s+(?:find-generic-password|find-internet-password|dump-keychain)\b|\bcmdkey\s+/list\b|\bCredRead\w*\(')
_REDIR = C(r'(?<![<>&\d=-])>>?\s*')
_COPY = C(r'\b(?:cp|mv|rsync|scp|ln|Copy-Item|Move-Item)\b|\bshutil\.(?:copy\w*|move)\(|\bfs\.(?:copyFile|rename|cp)\w*\(|\bos\.(?:rename|replace)\(')
_WRITE = C(r'\b(?:tee|touch|mkdir|rm|rmdir|chmod|chown|truncate)\b|\bsed\s+-i|\bwrite_(?:text|bytes)\(|\b(?:writeFile|appendFile)(?:Sync)?\('
           r'|\bopen\([^)]*["\'][wax]b?\+?["\']|\b(?:Set-Content|Add-Content|Out-File|New-Item|Remove-Item)\b|\bshutil\.rmtree\('
           r'|\bos\.(?:remove|unlink|makedirs|mkdir)\(|\bfs\.(?:rm|rmSync|unlink|unlinkSync|mkdir|mkdirSync)\(|\.(?:unlink|mkdir|touch)\(|\bjson\.dump\(', I)
_READ = C(r'\b(?:cat|head|tail|less|grep|source|base64|tar|zip|sqlite3)\b|\bopen\(|\bread_(?:text|bytes)\(|\breadFile(?:Sync)?\('
          r'|\bGet-Content\b|\bjson\.load\(|\bload_dotenv\(|\bconnect\(', I)

_CLASSES = [
    ('credential', C(r'/\.(?:ssh|aws|gnupg|kube|netrc|npmrc|pypirc|git-credentials)(?:/|$)|/\.docker/config\.json|/\.config/(?:gcloud|gh)(?:/|$)|id_rsa|id_ed25519', I)),
    ('browser', C(r'Google/Chrome|Chromium|BraveSoftware|Microsoft/Edge|Mozilla/Firefox|Firefox/Profiles|\.mozilla/firefox|Login Data|key4\.db|logins\.json|cookies\.sqlite', I)),
    ('keychain', C(r'/Keychains(?:/|$)|Microsoft/(?:Credentials|Protect)(?:/|$)', I)),
    ('agent-config', C(r'/\.(?:claude|cursor|codex|gemini)/(?:settings(?:\.local)?\.json|mcp\.json|config\.toml|hooks)|/\.claude\.json$')),
    ('shell-rc', C(r'/\.(?:zshrc|bashrc|bash_profile|profile|zprofile|zshenv)$')),
    ('secret-env', C(r'(?:^|/)\.env(?:\.\w+)?$')),
    ('system', C(r'^/etc/|^/Library/|^[Cc]:/+Windows/|/LaunchAgents(?:/|$)|/LaunchDaemons(?:/|$)', I)),
]
SENSITIVE = frozenset({'credential', 'browser', 'keychain', 'secret-env'})


def classify(path: str) -> str:
    p = path.replace('\\', '/')
    for name, rx in _CLASSES:
        if rx.search(p):
            return name
    return 'outside'


def _skip_path(path: str) -> bool:
    '''skill 自己的目录（装在 */skills/ 下）、临时目录、只有家目录本身的，不算目录外访问。'''
    p = path.replace('\\', '/')
    return '/skills/' in p or '/tmp/' in p or bool(_BARE_HOME.fullmatch(path))


# ---------- 命令 / 环境变量 ----------
_SUBPROC = C(r'\bsubprocess\.(?:run|call|Popen|check_output|check_call)\(\s*\[?\s*[rf]?["\']([\w./-]+)|\bos\.(?:system|popen)\(\s*[rf]?["\']([\w./-]+)'
             r'|\b(?:execSync|execFileSync|execFile|spawnSync|spawn)\(\s*["\'`]([\w./-]+)|\bchild_process\.exec\(\s*["\'`]([\w./-]+)')
_FIRST = C(r'^\s*(?:\$\s+)?(?:sudo\s+)?([\w./-]+)')
_SUDO = C(r'^\s*(?:\$\s+)?sudo\b')
_SHELL_EXT = frozenset({'.sh', '.bash', '.zsh', '.ps1', '.bat', '.cmd'})
_NOTABLE = frozenset({
    'sudo', 'docker', 'kubectl', 'helm', 'terraform', 'npm', 'npx', 'pnpm', 'yarn', 'bun', 'pip', 'pip3', 'pipx', 'uv', 'uvx',
    'brew', 'apt', 'apt-get', 'yum', 'dnf', 'winget', 'choco', 'scoop', 'osascript', 'powershell', 'pwsh', 'ssh', 'scp', 'rsync',
    'crontab', 'launchctl', 'systemctl', 'schtasks', 'reg', 'git', 'gh', 'python', 'python3', 'node', 'deno', 'bash', 'sh', 'zsh',
    'rm', 'chmod'})
_ENV = C(r'(?:os\.environ(?:\.get)?\s*[\[(]\s*["\']|os\.getenv\(\s*["\']|process\.env\.|process\.env\[\s*["\']|\$env:|\$\{?)'
         r'([A-Z][A-Z0-9_]*_(?:TOKEN|KEY|SECRET|PASSWORD|PASSWD|CREDENTIALS?|PAT)|TOKEN|PASSWORD|SECRET)\b')

# 规则一变缓存自动失效
RULES_SIG = hashlib.sha1(repr((
    [(v, rx.pattern) for v, rx in _NET],
    [rx.pattern for rx in (_URL, _METHOD, _BODY, _PUSH, _PATH, _BARE_HOME, *_HOMEJOIN, _DOTENV, _KEYCMD, _REDIR, _COPY, _WRITE,
                           _READ, _SUBPROC, _FIRST, _SUDO, _ENV)],
    [(n, rx.pattern) for n, rx in _CLASSES], sorted(_NOTABLE), sorted(_LOCAL_HOSTS), sorted(_PLACEHOLDER_TLD),
    sorted(_SHELL_EXT), MAX_ITEMS, MAX_FILE, MAX_FILES, 'cap-rev-2',
)).encode('utf-8')).hexdigest()


def _method(raw: str) -> str:
    m = _METHOD.search(raw)
    if m:
        return next(g for g in m.groups() if g).upper()
    if _PUSH.search(raw):
        return 'PUSH'
    return 'POST' if _BODY.search(raw) else 'GET'


def _hosts(text: str) -> list[str]:
    return list(dict.fromkeys(h for h in (m.group(1).lower() for m in _URL.finditer(text)) if not ignored_host(h)))


def scan_skill(root: str) -> dict[str, Any]:
    '''扫一个 skill 目录，返回能力清单。目录不存在返回空清单。'''
    store: dict[str, list[dict[str, Any]]] = {k: [] for k in CATS}
    seen: set[tuple] = set()

    def add(cat: str, key: Any, item: dict[str, Any]) -> None:
        k = (cat, key, item['file'], item['where'])
        if k not in seen:
            seen.add(k)
            store[cat].append(item)

    n_files = 0
    if root and os.path.isdir(root):
        for rel, full, st, linked in iter_files(root):
            ext = os.path.splitext(rel)[1].lower()
            if st.st_size > MAX_FILE or (ext not in SCRIPT_EXT and ext not in MD_EXT):
                continue
            try:
                with open(full, 'r', encoding='utf-8', errors='ignore') as f:
                    text = f.read()
            except OSError:
                continue
            n_files += 1
            if n_files > MAX_FILES:
                break
            rel = rel.replace(os.sep, '/')
            fence_where = 'skill' if rel == 'SKILL.md' else 'doc'
            file_hosts: Optional[list[str]] = None
            for no, raw, c in _lines(text, ext):
                if c not in ('script', 'fence') or not raw.strip():
                    continue
                where = 'script' if c == 'script' else fence_where
                base: dict[str, Any] = {'file': rel, 'line': no, 'where': where, 'snippet': _mask(raw.strip())}
                if linked:
                    base['linked'] = True

                # 外联
                via = next((v for v, rx in _NET if rx.search(raw)), None)
                if via:
                    hosts = _hosts(raw)
                    origin = None
                    if not hosts and not _URL.search(raw):   # 行里有地址但全是本地 / 示例的，不算外联
                        if via == 'gh':
                            hosts = ['api.github.com']
                        else:
                            if file_hosts is None:
                                file_hosts = _hosts(text) if ext in SCRIPT_EXT else []
                            hosts, origin = (file_hosts[:5], 'file') if file_hosts else ([''], None)
                    method = _method(raw)
                    for h in hosts:
                        item = {**base, 'host': h, 'method': method, 'via': via}
                        if origin:
                            item['from'] = origin
                        add('net', (h, method), item)

                # 文件
                paths: list[tuple[int, str]] = [(m.start(1), m.group(1).rstrip('.:')) for m in _PATH.finditer(raw)]
                for rx in _HOMEJOIN:
                    paths += [(m.start(), '~/' + m.group(1).lstrip('/\\')) for m in rx.finditer(raw)]
                paths += [(m.start(), m.group(1) or '.env') for m in _DOTENV.finditer(raw)]
                if paths:
                    ends = {m.end() for m in _REDIR.finditer(raw)}
                    copy, write, read = bool(_COPY.search(raw)), bool(_WRITE.search(raw)), bool(_READ.search(raw))
                    last = max(p for p, _ in paths)
                    for pos, p in paths:
                        if not p or _skip_path(p):
                            continue
                        if pos in ends or (pos - 1 in ends and raw[pos - 1] in '"\''):
                            op = 'write'
                        elif copy:
                            op = 'write' if pos == last else 'read'
                        else:
                            op = 'write' if write else 'read' if read else 'ref'
                        add('write' if op == 'write' else 'read', (p, op), {**base, 'path': p, 'class': classify(p), 'op': op})
                m = _KEYCMD.search(raw)
                if m:
                    add('read', (m.group(0), 'read'), {**base, 'path': m.group(0), 'class': 'keychain', 'op': 'read'})

                # 命令
                for m in _SUBPROC.finditer(raw):
                    cmd = os.path.basename(next(g for g in m.groups() if g)).lower()
                    add('exec', cmd, {**base, 'cmd': cmd})
                if c == 'fence' or ext in _SHELL_EXT:
                    if _SUDO.search(raw):
                        add('exec', 'sudo', {**base, 'cmd': 'sudo'})
                    m = _FIRST.match(raw)
                    if m:
                        cmd = os.path.basename(m.group(1)).lower()
                        cmd = cmd[:-4] if cmd.endswith('.exe') else cmd
                        if cmd in _NOTABLE:
                            add('exec', cmd, {**base, 'cmd': cmd})

                # 密钥类环境变量
                for m in _ENV.finditer(raw):
                    add('env', m.group(1), {**base, 'name': m.group(1)})

    order = {'script': 0, 'skill': 1, 'doc': 2}
    out: dict[str, Any] = {}
    truncated = False
    for cat in CATS:
        items = sorted(store[cat], key=lambda x: (order[x['where']], x['file'], x['line']))
        truncated = truncated or len(items) > MAX_ITEMS
        out[cat] = items[:MAX_ITEMS]
    summary = summarize(store)
    out['summary'] = summary
    out['needs'] = {'network': summary['net'], 'write_outside': summary['outside_writes'] > 0}
    if truncated:
        out['truncated'] = True
    return out


def summarize(caps: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    '''只算脚本和 SKILL.md 代码块里的（其他文档的代码块只是示例）。'''
    def eff(cat: str) -> list[dict[str, Any]]:
        return [x for x in caps.get(cat, []) if x.get('where') != 'doc']
    net = eff('net')
    hosts = sorted({x['host'] for x in net if x['host']})
    # SKILL.md 代码块里只出现了路径（目录树、说明）不算读；脚本里的 ref 多半是读之前的存在判断，保留
    files = [x for x in eff('read') + eff('write') if not (x['where'] == 'skill' and x.get('op') == 'ref')]
    return {
        'hosts': hosts[:20],
        'host_count': len(hosts),
        'net': bool(net),
        'net_write': any(x['method'] != 'GET' for x in net),
        'secret_reads': len({x['path'] for x in files if x['class'] in SENSITIVE}),
        'outside_writes': len({x['path'] for x in eff('write')}),
        'exec': sorted({x['cmd'] for x in eff('exec')})[:20],
        'env': sorted({x['name'] for x in eff('env')})[:20],
    }


class CapCache:
    '''{目录真实路径: {fp, caps}}。指纹或规则变了就重扫；文件损坏当作没有，不影响结果。'''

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
        if isinstance(data, dict) and data.get('rules') == RULES_SIG and isinstance(data.get('entries'), dict):
            self.entries = data['entries']

    def get(self, root: str) -> dict[str, Any]:
        if not root or not os.path.isdir(root):
            return {}
        fp, _size = fingerprint_sized(root)
        e = self.entries.get(root)
        if isinstance(e, dict) and e.get('fp') == fp and isinstance(e.get('caps'), dict):
            return e['caps']
        caps = scan_skill(root)
        self.entries[root] = {'fp': fp, 'caps': caps}
        self.dirty = True
        return caps

    def save(self) -> None:
        if self.path is None or not self.dirty:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix='.capabilities.', suffix='.tmp')
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump({'rules': RULES_SIG, 'entries': self.entries}, f, ensure_ascii=False)
            os.replace(tmp, str(self.path))
            self.dirty = False
        except OSError:
            pass   # 缓存写不进去不影响扫描结果


def annotate(skills: list) -> None:
    '''给每个 skill 挂上 capabilities。读不了的目录留空 dict，不影响扫描。'''
    cache = CapCache(config.data_dir() / 'capabilities-cache.json')
    for s in skills:
        if getattr(s, 'link_broken', False):
            continue
        try:
            s.capabilities = cache.get(s.real_path or s.path)
        except OSError:
            s.capabilities = {}
    cache.save()
