"""Scanner 测试：frontmatter 解析、依赖提取、目录扫描。"""
from __future__ import annotations

from skillmanager.scanner import _parse_frontmatter, _extract_deps, scan_skill_dir


def test_parse_frontmatter_basic():
    text = "---\nname: foo\ndescription: does a thing\n---\n\n# Body\n"
    fm, body = _parse_frontmatter(text)
    assert fm["name"] == "foo"
    assert fm["description"] == "does a thing"
    assert "# Body" in body


def test_parse_frontmatter_missing():
    text = "no frontmatter here"
    fm, body = _parse_frontmatter(text)
    assert fm == {}
    assert body == text


def test_parse_frontmatter_invalid_yaml():
    text = "---\nname: [unclosed\n---\nbody"
    fm, _ = _parse_frontmatter(text)
    assert fm == {}


def test_extract_deps():
    fm = {"metadata": {"requires": {"skills": ["a", "b"], "bins": ["cli"]}}}
    skills, bins = _extract_deps(fm)
    assert skills == ["a", "b"]
    assert bins == ["cli"]


def test_extract_deps_empty():
    fm = {"name": "foo"}
    skills, bins = _extract_deps(fm)
    assert skills == []
    assert bins == []


def test_scan_skill_dir(tmp_path):
    (tmp_path / "skill-a").mkdir()
    (tmp_path / "skill-a" / "SKILL.md").write_text(
        "---\nname: skill-a\nversion: 1.0.0\ndescription: hello world\n---\n",
        encoding="utf-8",
    )
    (tmp_path / "not-a-skill").mkdir()  # 无 SKILL.md，应被忽略
    skills = scan_skill_dir(tmp_path, source="test")
    assert len(skills) == 1
    assert skills[0].name == "skill-a"
    assert skills[0].version == "1.0.0"
