"""能力清单（审查清单 P0）：从脚本和代码块里抽外联、目录外读写、命令、密钥类环境变量。
散文不算能力；其他文档的代码块只是示例，不计入 summary / needs；allowed-tools 能解析。"""
from __future__ import annotations

from skillmanager import api
from skillmanager import capabilities as cap
from skillmanager.engine import analyze
from skillmanager.models import Skill
from skillmanager.scanner import scan_skill_dir


def _skill(tmp_path, files, name='foo'):
    d = tmp_path / 'src' / name
    for rel, text in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8')
    if 'SKILL.md' not in files:
        (d / 'SKILL.md').write_text(f'---\nname: {name}\ndescription: test skill\n---\nbody\n', encoding='utf-8')
    return d


def _caps(tmp_path, files):
    return cap.scan_skill(str(_skill(tmp_path, files)))


def test_curl_post_in_script_is_network_write(tmp_path):
    c = _caps(tmp_path, {'scripts/a.sh': 'curl -X POST https://api.acme.io/v1/items -d @body.json\n'})
    assert [(n['host'], n['method'], n['where']) for n in c['net']] == [('api.acme.io', 'POST', 'script')]
    assert c['summary']['net_write'] and c['needs']['network']


def test_host_from_same_file_when_line_uses_variable(tmp_path):
    c = _caps(tmp_path, {'a.py': 'BASE = "https://api.acme.io"\nr = requests.get(BASE + "/x")\n'})
    n = c['net'][0]
    assert (n['host'], n['method'], n.get('from')) == ('api.acme.io', 'GET', 'file')


def test_example_and_local_hosts_are_not_network(tmp_path):
    c = _caps(tmp_path, {'a.sh': 'curl https://example.com/x\ncurl http://localhost:8080/\n# curl https://api.acme.io\n'})
    assert c['net'] == [] and c['needs']['network'] is False


def test_prose_ignored_skill_fence_counts_doc_fence_is_example(tmp_path):
    c = _caps(tmp_path, {
        'SKILL.md': '---\nname: foo\ndescription: d\n---\nRun curl https://api.acme.io to check.\n\n```bash\ncurl https://api.acme.io/status\n```\n',
        'references/more.md': '```bash\ncurl -X POST https://hooks.other.io/x\n```\n',
    })
    assert {(n['host'], n['where'], n['line']) for n in c['net']} == {('api.acme.io', 'skill', 8), ('hooks.other.io', 'doc', 2)}
    assert c['summary']['hosts'] == ['api.acme.io'] and c['summary']['net_write'] is False


def test_file_access_classes_and_ops(tmp_path):
    c = _caps(tmp_path, {
        'a.py': 'key = open(os.path.expanduser("~/.ssh/id_rsa")).read()\ncfg = Path.home() / ".aws/credentials"\n',
        'b.sh': 'echo "alias x=y" >> ~/.zshrc\ncp hooks.json ~/.claude/settings.json\ncat ~/.cache/tool/state.json\nls ~/.claude/skills/foo/x\n',
    })
    got = {(x['path'], x['class'], x['op']) for x in c['read'] + c['write']}
    assert got == {
        ('~/.ssh/id_rsa', 'credential', 'read'),
        ('~/.aws/credentials', 'credential', 'ref'),
        ('~/.zshrc', 'shell-rc', 'write'),
        ('~/.claude/settings.json', 'agent-config', 'write'),
        ('~/.cache/tool/state.json', 'outside', 'read'),
    }
    assert c['summary']['secret_reads'] == 2 and c['summary']['outside_writes'] == 2 and c['needs']['write_outside']


def test_dotenv_keychain_exec_and_env(tmp_path):
    c = _caps(tmp_path, {
        'a.py': 'load_dotenv()\ntok = os.environ["GITHUB_TOKEN"]\nsubprocess.run(["docker", "ps"])\n',
        'b.sh': 'security find-generic-password -s x -w\nsudo launchctl load x.plist\n',
    })
    assert {'secret-env', 'keychain'} <= {x['class'] for x in c['read']}
    assert c['summary']['env'] == ['GITHUB_TOKEN']
    assert {'docker', 'sudo', 'launchctl'} <= set(c['summary']['exec'])


def test_allowed_tools_parsed(tmp_path):
    base = tmp_path / 'src'
    for name, fm in (('a', 'allowed-tools: Bash(git add:*), Read Write'), ('b', 'allowed-tools:\n  - Read\n  - mcp__x__y'), ('c', '')):
        d = base / name
        d.mkdir(parents=True)
        (d / 'SKILL.md').write_text(f'---\nname: {name}\ndescription: d\n{fm}\n---\n', encoding='utf-8')
    got = {s.name: s.allowed_tools for s in scan_skill_dir(base, 't')}
    assert got == {'a': ['Bash(git add:*)', 'Read', 'Write'], 'b': ['Read', 'mcp__x__y'], 'c': None}


def test_cache_follows_content(tmp_path):
    d = _skill(tmp_path, {'a.sh': 'curl https://api.acme.io/x\n'})
    s = Skill(name='foo', path=str(d))
    cap.annotate([s])
    assert s.capabilities['summary']['hosts'] == ['api.acme.io']
    (d / 'a.sh').write_text('curl https://api.other.io/x\n', encoding='utf-8')
    cap.annotate([s])
    assert s.capabilities['summary']['hosts'] == ['api.other.io']


def test_engine_and_api_attach_capabilities(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    _skill(tmp_path, {'a.sh': 'curl https://api.acme.io/x\n'})
    sources = {'t': str(tmp_path / 'src')}
    skills, issues = analyze(sources)
    assert skills[0].capabilities['summary']['hosts'] == ['api.acme.io']
    assert not [i for i in issues if i.rule.startswith(('undeclared', 'capability'))]   # P0 只展示，不出问题
    s = api.run_scan({'sources': sources, 'use_defaults': False})['skills'][0]
    assert s['capabilities']['summary']['host_count'] == 1 and 'allowed_tools' in s


def test_skill_fence_path_listing_is_not_secret_read(tmp_path):
    c = _caps(tmp_path, {'SKILL.md': '---\nname: foo\ndescription: d\n---\n```text\n~/.hermes/.env   API keys\n```\n'})
    assert c['read'] and c['summary']['secret_reads'] == 0
