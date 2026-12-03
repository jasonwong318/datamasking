"""輸出檔名同資料夾名脫敏。"""

from __future__ import annotations

from pathlib import Path

from dm.naming import OutputNamer


def test_stem_with_dictionary_name_is_masked(analyzer, vault, tmp_path):
    p = OutputNamer(analyzer, vault, tmp_path).path_for(Path("陳大文訪談記錄.docx"), ".md")
    assert "陳大文" not in str(p)
    assert p.name.endswith("_masked.md")
    assert "EMPLOYEE_" in p.name


def test_rel_dir_components_masked(analyzer, vault, tmp_path):
    p = OutputNamer(analyzer, vault, tmp_path).path_for(
        Path("合同.docx"), ".md", rel_dir=Path("鴻運電子/附件")
    )
    rel = p.relative_to(tmp_path)
    assert "鴻運電子" not in str(rel)
    assert rel.parts[0].startswith("VENDOR_")
    assert rel.parts[1] == "附件"


def test_collision_within_run_gets_suffix(analyzer, vault, tmp_path):
    n = OutputNamer(analyzer, vault, tmp_path)
    a = n.path_for(Path("x/陳大文.docx"), ".md")
    b = n.path_for(Path("y/陳大文.docx"), ".md")
    c = n.path_for(Path("z/陳大文.docx"), ".md")
    assert len({a, b, c}) == 3
    assert b.name.endswith("_masked_2.md") and c.name.endswith("_masked_3.md")


def test_same_namer_does_not_care_about_files_on_disk(analyzer, vault, tmp_path):
    (tmp_path / "x_masked.md").write_text("old", encoding="utf-8")
    p = OutputNamer(analyzer, vault, tmp_path).path_for(Path("x.docx"), ".md")
    assert p.name == "x_masked.md"  # 重跑覆蓋上次輸出


def test_windows_forbidden_chars_replaced(analyzer, vault, tmp_path):
    p = OutputNamer(analyzer, vault, tmp_path).path_for(Path('a:b?c<d>e"f|g*.docx'), ".md")
    assert not any(ch in p.name for ch in '<>:"/\\|?*')


def test_long_component_truncated(analyzer, vault, tmp_path):
    p = OutputNamer(analyzer, vault, tmp_path).path_for(Path("甲" * 300 + ".docx"), ".md")
    assert len(p.name) <= 100 + len("_masked.md")


def test_masker_uses_namer(ai_masker, tmp_path):
    src = tmp_path / "陳大文筆記.txt"
    src.write_text("ok", encoding="utf-8")
    assert "陳大文" not in ai_masker.mask_file(src).output.name


def test_masker_rel_dir(ai_masker, tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("ok", encoding="utf-8")
    out = ai_masker.mask_file(src, rel_dir=Path("鴻運電子")).output
    assert out.parent.name.startswith("VENDOR_")
    assert out.parent.parent == ai_masker.settings.output_dir


def test_cli_collect_inputs_returns_rel_dir(tmp_path):
    from dm.cli import _collect_inputs

    (tmp_path / "in" / "sub").mkdir(parents=True)
    (tmp_path / "in" / "top.txt").write_text("x", encoding="utf-8")
    (tmp_path / "in" / "sub" / "deep.txt").write_text("x", encoding="utf-8")
    (tmp_path / "in" / "AI使用說明.txt").write_text("x", encoding="utf-8")
    got = {p.name: rel for p, rel in _collect_inputs([str(tmp_path / "in")], for_mask=True)}
    assert got == {"top.txt": None, "deep.txt": Path("sub")}
    single = _collect_inputs([str(tmp_path / "in" / "top.txt")], for_mask=True)
    assert single == [(tmp_path / "in" / "top.txt", None)]
