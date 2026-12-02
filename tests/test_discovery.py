"""Discovery 测试：归类矩阵、剪枝、分类子目录并入、软链去重、缓存。"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from skillmanager.discovery import classify, discover, render_discovery


def _mk(root: Path, rel: str) -> Path:
    d = root / rel
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: x\n---\nbody\n", encoding="utf-8")
    return d


def _build_home(home: Path) -> Path:
    claude_skill = _mk(home, ".claude/skills/a")
    _mk(home, ".qoder/plugins/cache/x/lark/0.1.0/skills/b")
    _mk(home, ".trae-cn/builtin_skills/c")
    _mk(home, "Desktop/proj/.cursor/skills/d")
    _mk(home, "Desktop/proj2/skills/e")
    _mk(home, "Desktop/proj3/.qoder/docs/f")
    _mk(home, "Library/Application Support/DoubaoWork/x/.skills/g")
    _mk(home, "node_modules/foo/skills/h")
    _mk(home, ".Trash/skills/i")
    _mk(home, ".hermes/skills/s0")
    _mk(home, ".hermes/skills/apple/s1")
    _mk(home, ".hermes/skills/creative/s2")
    _mk(home, ".hermes/profiles/mimi/skills/research/r")
    _mk(home, "autowonder_workspaces_1/conversations/c1/.qoder/skills/w")
    _mk(home, ".workbuddy/connectors-marketplace/connectors/canva/m")
    _mk(home, ".cursor/skills-cursor/z")
    _mk(home, ".config/alma/scratch/pytest-of-u/t1/skills/p")
    agents = home / ".agents" / "skills"
    agents.mkdir(parents=True)
    (agents / "a1").symlink_to(claude_skill)
    (agents / "a2").symlink_to(claude_skill)
    return home


def test_classify_pure_paths():
    assert classify("/h/.claude/skills", "/h") == ("claude-code", "user")
    assert classify("/h/.config/alma/skills", "/h") == ("alma", "user")
    assert classify("/h/.trae-cn/skills", "/h") == ("trae", "user")
    assert classify("/h/Desktop/app/.cursor/skills", "/h") == ("cursor", "project")
    assert classify("/h/Desktop/app/skills", "/h") == ("unknown", "project")
    assert classify("/Applications/Alma.app/Contents/Resources/bundled-skills", "/h")[1] == "builtin"
    assert classify("/h/OpenBot/Agents/a1/.claude/skills", "/h") == ("claude-code", "runtime")
    assert classify("/h/.hermes/profiles/mimi/skills", "/h") == ("hermes", "user")
    assert classify("/h/.cursor/skills-cursor", "/h") == ("cursor", "builtin")
    assert classify("/h/.codebuddy/skills-marketplace/skills", "/h") == ("codebuddy", "plugin")
    assert classify("/h/.local/lib/qwen-code/lib/examples/skills", "/h") == ("local", "builtin")
    assert classify("/h/.orca/bots/x/skills", "/h")[1] == "runtime"
    assert classify("/h/Library/Application Support/Cindy/codex-home/skills", "/h") == ("cindy", "runtime")


def test_discover_classification_matrix(tmp_path):
    home = _build_home(tmp_path)
    locs, meta = discover(home=str(home), refresh=True)
    by_rel = {os.path.relpath(l.path, home): l for l in locs}

    expect = {
        ".claude/skills": ("claude-code", "user"),
        ".qoder/plugins/cache/x/lark/0.1.0/skills": ("qoder", "plugin"),
        ".trae-cn/builtin_skills": ("trae", "builtin"),
        "Desktop/proj/.cursor/skills": ("cursor", "project"),
        "Desktop/proj2/skills": ("unknown", "project"),
        "Desktop/proj3/.qoder/docs": ("qoder", "suspect"),
        "Library/Application Support/DoubaoWork/x/.skills": ("doubao", "runtime"),
        ".agents/skills": ("agents", "user"),
        ".hermes/skills": ("hermes", "user"),
        ".hermes/profiles/mimi/skills": ("hermes", "user"),
        "autowonder_workspaces_1/conversations/c1/.qoder/skills": ("qoder", "runtime"),
        ".workbuddy/connectors-marketplace/connectors/canva": ("workbuddy", "plugin"),
        ".cursor/skills-cursor": ("cursor", "builtin"),
    }
    for rel, (agent, scope) in expect.items():
        assert rel in by_rel, rel
        assert (by_rel[rel].agent, by_rel[rel].scope) == (agent, scope), rel
    assert meta["total_dirs"] == len(expect) == len(locs)


def test_prunes_noise(tmp_path):
    locs, _ = discover(home=str(_build_home(tmp_path)), refresh=True)
    rels = [os.path.relpath(l.path, tmp_path) for l in locs]
    assert not any("node_modules" in r or ".Trash" in r or "scratch" in r or "pytest-of-" in r for r in rels)


def test_category_subdirs_merge_into_skills_root(tmp_path):
    locs, _ = discover(home=str(_build_home(tmp_path)), refresh=True)
    hermes = next(l for l in locs if l.path.endswith(os.path.join(".hermes", "skills")))
    assert hermes.count == 3 and hermes.unique == 3
    # 分类子目录不会再单独成条
    assert not any(l.path.endswith("apple") or l.path.endswith("creative") for l in locs)
    prof = next(l for l in locs if l.path.endswith(os.path.join("mimi", "skills")))
    assert prof.unique == 1


def test_defaults_and_readonly(tmp_path):
    locs, _ = discover(home=str(_build_home(tmp_path)), refresh=True)
    for l in locs:
        assert l.include_default == (l.scope in ("user", "project"))
        assert l.readonly == (l.scope in ("plugin", "builtin", "runtime", "trash"))


def test_symlinks_counted_once_by_realpath(tmp_path):
    locs, _ = discover(home=str(_build_home(tmp_path)), refresh=True)
    agents = next(l for l in locs if l.path.endswith(os.path.join(".agents", "skills")))
    assert agents.count == 2 and agents.unique == 1


def test_cache_roundtrip_and_refresh(tmp_path):
    home = _build_home(tmp_path)
    first, meta1 = discover(home=str(home), refresh=True)
    assert meta1["cached"] is False

    shutil.rmtree(home / ".claude" / "skills" / "a")
    cached, meta2 = discover(home=str(home))
    assert meta2["cached"] is True
    assert [l.to_dict() for l in cached] == [l.to_dict() for l in first]

    fresh, meta3 = discover(home=str(home), refresh=True)
    assert meta3["cached"] is False
    assert not any(l.path.endswith(os.path.join(".claude", "skills")) for l in fresh)


def test_cache_ignored_for_other_home(tmp_path):
    a = _build_home(tmp_path / "a")
    discover(home=str(a), refresh=True)
    b = tmp_path / "b"
    _mk(b, ".claude/skills/z")
    _, meta = discover(home=str(b))
    assert meta["cached"] is False


def test_render_default_collapses_readonly_groups(tmp_path):
    locs, meta = discover(home=str(_build_home(tmp_path)), refresh=True)
    text = render_discovery(locs, meta)
    for label in ("用户级", "项目级", "插件", "内置", "运行态", "疑似非 skill"):
        assert label in text
    assert "☑" in text and "☐" in text
    assert "含 1 个软链/重复路径" in text
    assert "plugins/cache" not in text           # 默认不逐条展开只读分组
    assert "plugins/cache" in render_discovery(locs, meta, verbose=True)


def test_backup_dirs_are_suspect():
    assert classify("/h/.workbuddy/skill-backups", "/h") == ("workbuddy", "suspect")
    assert classify("/h/skill-backup-20261104", "/h")[1] == "suspect"


def test_runtime_workspace_agent_inferred_from_dirname():
    assert classify("/h/autowonder_workspaces_qoder_10052/t/1/workspace/skills", "/h") == ("qoder", "runtime")
    assert classify("/h/Coze/.Plugins/1/releases/2/skills", "/h") == ("coze", "runtime")


def test_backup_dirname_is_not_an_agent():
    agent, scope = classify("/h/skill-backup-20261104-174613", "/h")
    assert scope == "suspect" and agent == "unknown"
