"""Scanner 测试：frontmatter 解析、依赖提取、目录扫描。"""
from __future__ import annotations

from pathlib import Path

from skillmanager.scanner import (
    _extract_deps,
    _parse_frontmatter,
    parse_frontmatter,
    scan_skill_dir,
    scan_sources,
)


def _mk(root: Path, name: str, content: str) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(content, encoding="utf-8")
    return d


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


def test_parse_frontmatter_reports_error_reason():
    _fm, _b, err = parse_frontmatter("---\nname: [unclosed\n---\nbody")
    assert err and "YAML" in err
    _fm, _b, err = parse_frontmatter("# just markdown\n")
    assert err and "没有 frontmatter" in err
    _fm, _b, err = parse_frontmatter("---\nname: x\nno closing\n")
    assert err and "未闭合" in err
    _fm, _b, err = parse_frontmatter("---\n- a\n- b\n---\n")
    assert err and "映射" in err


def test_frontmatter_must_start_at_file_beginning():
    # 正文里的 --- 分割线不能被当成 frontmatter
    text = "# Title\n\nintro\n---\nname: x\n---\nmore\n"
    fm, body, err = parse_frontmatter(text)
    assert fm == {} and body == text and err


def test_frontmatter_crlf_and_bom():
    fm, body, err = parse_frontmatter("---\r\nname: foo\r\n---\r\nbody")
    assert err is None and fm["name"] == "foo" and body == "body"
    fm, _b, err = parse_frontmatter("\ufeff---\nname: bar\n---\n")
    assert err is None and fm["name"] == "bar"


def test_frontmatter_empty_block():
    fm, body, err = parse_frontmatter("---\n---\nbody\n")
    assert fm == {} and err is None and body == "body\n"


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


def test_extract_deps_tolerates_bad_metadata():
    assert _extract_deps({"metadata": "oops"}) == ([], [])
    assert _extract_deps({"metadata": {"requires": ["x"]}}) == ([], [])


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
    assert skills[0].id == "test:skill-a"
    assert skills[0].load_error is None


def test_version_normalized_to_str(tmp_path):
    _mk(tmp_path, "f", "---\nname: f\nversion: 1.5\n---\n")
    _mk(tmp_path, "z", "---\nname: z\nversion: 0\n---\n")
    _mk(tmp_path, "e", "---\nname: e\nversion:\n---\n")
    by = {s.name: s for s in scan_skill_dir(tmp_path, "t")}
    assert by["f"].version == "1.5"
    assert by["z"].version == "0"      # 0 不再被当成缺失
    assert by["e"].version is None


def test_broken_frontmatter_is_kept_with_error(tmp_path):
    _mk(tmp_path, "bad", "---\nname: [unclosed\n---\n")
    _mk(tmp_path, "plain", "# no frontmatter\n")
    skills = {s.name: s for s in scan_skill_dir(tmp_path, "t")}
    assert skills["bad"].load_error and skills["plain"].load_error  # 没有凭空消失


def test_symlinked_skill_deduped_across_sources(tmp_path):
    real = _mk(tmp_path / "a", "foo", "---\nname: foo\n---\n")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "foo").symlink_to(real)
    skills = scan_sources({"a": str(tmp_path / "a"), "b": str(tmp_path / "b")})
    assert len(skills) == 1
    assert skills[0].source == "a"
    assert len(skills[0].aliases) == 1


def test_file_count_skips_heavy_dirs(tmp_path):
    d = _mk(tmp_path, "foo", "---\nname: foo\n---\n")
    (d / "a.txt").write_text("x")
    for junk in ("node_modules", ".venv", ".git"):
        (d / junk).mkdir()
        (d / junk / "big.js").write_text("x")
    skills = scan_skill_dir(tmp_path, "t")
    assert skills[0].file_count == 2  # SKILL.md + a.txt
