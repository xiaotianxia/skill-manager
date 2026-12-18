"""全局模式：递归扫描、同内容归并、只读范围、按发现结果生成扫描源。"""
from __future__ import annotations

from pathlib import Path

from skillmanager import config, engine
from skillmanager.installs import merge_installs
from skillmanager.models import Skill
from skillmanager.scanner import scan_sources

SAME = "---\nname: foo\ndescription: same content everywhere\n---\nbody\n"
OTHER = "---\nname: foo\ndescription: a different one\n---\nother\n"


def _mk(root: Path, rel: str, content: str = SAME) -> Path:
    d = root / rel
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(content, encoding="utf-8")
    return d


def _scan(tmp_path):
    _mk(tmp_path, "a/skills/foo")
    _mk(tmp_path, "b/skills/cat/foo")          # 分类子目录里的同内容副本
    _mk(tmp_path, "c/skills/foo", OTHER)       # 同名但内容不同
    sources = {"A": str(tmp_path / "a/skills"), "B": str(tmp_path / "b/skills"), "C": str(tmp_path / "c/skills")}
    meta = {
        "A": {"agent": "claude-code", "scope": "user"},
        "B": {"agent": "qoder", "scope": "plugin"},
        "C": {"agent": "trae", "scope": "runtime"},
    }
    return scan_sources(sources, meta)


def test_recursive_scan_sets_agent_scope_and_unique_ids(tmp_path):
    skills = _scan(tmp_path)
    assert {s.id for s in skills} == {"A:foo", "B:cat/foo", "C:foo"}
    b = next(s for s in skills if s.source == "B")
    assert (b.agent, b.scope) == ("qoder", "plugin")


def test_merge_same_content_keeps_best_scope_as_representative(tmp_path):
    merged = merge_installs(_scan(tmp_path))
    assert len(merged) == 2                      # A、B 内容相同合并；C 内容不同单独留
    rep = next(s for s in merged if s.source == "A")
    assert [i["scope"] for i in rep.installs] == ["user", "plugin"]
    assert [i["agent"] for i in rep.installs] == ["claude-code", "qoder"]
    other = next(s for s in merged if s.source == "C")
    assert other.installs == []


def test_legacy_mode_without_meta_is_untouched(tmp_path):
    _mk(tmp_path, "a/skills/foo")
    _mk(tmp_path, "b/skills/foo")
    skills = scan_sources({"A": str(tmp_path / "a/skills"), "B": str(tmp_path / "b/skills")})
    assert len(merge_installs(skills)) == 2
    assert all(s.scope == "" and s.installs == [] for s in skills)


def test_readonly_scopes_are_protected():
    for scope in ("plugin", "builtin", "runtime"):
        assert config.protect_reason(Skill(name="x", path="/tmp/x", source="s", scope=scope))
    assert config.protect_reason(Skill(name="x", path="/tmp/x", source="s", scope="user")) is None
    assert config.protect_reason(Skill(name="x", path="/tmp/x", source="s", scope="project")) is None


def test_build_sources_from_discovery(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMANAGER_HOME", str(tmp_path / "data"))
    home = tmp_path / "home"
    _mk(home, ".claude/skills/a")
    _mk(home, ".qoder/plugins/cache/x/skills/b")
    _mk(home, "Desktop/p/.cursor/skills/c")
    _mk(home, ".trae-cn/builtin_skills/d")
    sources, meta = engine.build_sources_from_discovery(refresh=True, home=str(home))
    scopes = {m["scope"] for m in meta.values()}
    assert scopes == {"user", "project"}                  # 默认只扫用户能治理的两类；插件、运行态、内置都不纳入
    _s, wide = engine.build_sources_from_discovery(scopes=("user", "project", "plugin"), home=str(home))
    assert {m["scope"] for m in wide.values()} == {"user", "project", "plugin"}   # 显式指定仍可扫插件
    assert "~/.claude/skills" in sources
    assert sources["~/.claude/skills"] == str(home / ".claude/skills")
    assert meta["~/.claude/skills"] == {"agent": "claude-code", "scope": "user"}
    narrowed, _ = engine.build_sources_from_discovery(scopes=("user",), home=str(home))
    assert list(narrowed) == ["~/.claude/skills"]


def test_same_name_only_within_same_agent_and_scope(tmp_path):
    _mk(tmp_path, "a/skills/foo", SAME)
    _mk(tmp_path, "b/skills/foo", OTHER)
    _mk(tmp_path, "c/skills/foo", "---\nname: foo\ndescription: third variant here\n---\nz\n")
    sources = {"A": str(tmp_path / "a/skills"), "B": str(tmp_path / "b/skills"), "C": str(tmp_path / "c/skills")}

    # 三份内容各不相同：不同 agent -> 不报；A、B 同 agent 同范围 -> 只报这一对
    meta = {
        "A": {"agent": "qoder", "scope": "user"},
        "B": {"agent": "qoder", "scope": "user"},
        "C": {"agent": "trae", "scope": "user"},
    }
    _skills, issues = engine.analyze(sources, meta=meta)
    same = [i for i in issues if i.rule in ("same-name", "version-conflict")]
    assert len(same) == 1 and set(same[0].skill_ids) == {"A:foo", "B:foo"}

    meta["B"] = {"agent": "qoder", "scope": "plugin"}   # 同 agent 不同范围 -> 也不报
    _skills, issues = engine.analyze(sources, meta=meta)
    assert not [i for i in issues if i.rule in ("same-name", "version-conflict")]


def test_script_difference_conflicts_with_non_representative_install(tmp_path):
    sources = {}
    for key in 'ABC':
        path = _mk(tmp_path, key + '/foo')
        (path / 'run').write_text('echo foo')
        (path / 'run').chmod(0o755 if key == 'C' else 0o644)
        sources[key] = str(path.parent)
    meta = {key: {'agent': 'codex' if key == 'A' else 'qoder', 'scope': 'user'} for key in sources}
    skills, issues = engine.analyze(sources, meta=meta)
    assert len(skills) == 2
    assert [item.rule for item in issues if item.rule == 'same-name'] == ['same-name']
    meta['B']['scope'] = meta['C']['scope'] = 'project'
    _, issues = engine.analyze(sources, meta=meta)
    assert not any(item.rule == 'same-name' for item in issues)


def test_no_nonstandard_location_issue_in_global_mode(tmp_path):
    _mk(tmp_path, "p/.cursor/skills/foo")
    _skills, issues = engine.analyze({"P": str(tmp_path / "p/.cursor/skills")}, meta={"P": {"agent": "cursor", "scope": "project"}})
    assert not [i for i in issues if i.rule == "nonstandard-location"]
