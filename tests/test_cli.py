"""命令列：AI 版本預設、逐檔錯誤處理、restore --text、執行紀錄。"""

from __future__ import annotations

import io

import pytest

from dm.cli import main
from tests.make_media_docx import build as build_media
from tests.make_rich_docx import build as build_rich


def _common(tmp_path):
    return ["--project", "t", "--output-dir", str(tmp_path / "out"),
            "--vault-dir", str(tmp_path / "v")]


def _log(tmp_path) -> str:
    return (tmp_path / "out" / "processing_log.txt").read_text(encoding="utf-8")


def test_mask_default_ai_mode_outputs_md_and_brief(tmp_path, capsys):
    (tmp_path / "in").mkdir()
    src = build_rich(tmp_path / "in" / "r.docx")
    assert main(["mask", "-i", str(src), *_common(tmp_path)]) == 0
    assert list((tmp_path / "out").glob("*_masked.md"))
    brief = tmp_path / "out" / "AI使用說明.txt"
    assert brief.exists() and "EMPLOYEE" in brief.read_text(encoding="utf-8")
    assert "輸出模式         : AI 版本" in _log(tmp_path)
    assert "AI 使用說明" in capsys.readouterr().out


def test_keep_format_flag(tmp_path, capsys):
    (tmp_path / "in").mkdir()
    src = build_rich(tmp_path / "in" / "r.docx")
    assert main(["mask", "-i", str(src), "--keep-format", *_common(tmp_path)]) == 0
    assert list((tmp_path / "out").glob("*_masked.docx"))
    assert "原格式（--keep-format，唔建議上載俾 AI）" in _log(tmp_path)
    assert "唔建議將呢個輸出上載俾 AI" in capsys.readouterr().out


def test_no_comments_flag(tmp_path):
    (tmp_path / "in").mkdir()
    src = build_rich(tmp_path / "in" / "r.docx")
    assert main(["mask", "-i", str(src), "--no-comments", *_common(tmp_path)]) == 0
    (md,) = (tmp_path / "out").glob("*_masked.md")
    assert "## 批註" not in md.read_text(encoding="utf-8")
    assert "批註（--no-comments）" in _log(tmp_path)


def test_include_hidden_flag(tmp_path):
    (tmp_path / "in").mkdir()
    src = build_media(tmp_path / "in" / "m.docx")
    assert main(["mask", "-i", str(src), "--include-hidden", *_common(tmp_path)]) == 0
    (md,) = (tmp_path / "out").glob("*_masked.md")
    assert "隱藏：" in md.read_text(encoding="utf-8")


def test_corrupt_office_file_in_batch(tmp_path, capsys):  # Review Focus 4
    d = tmp_path / "in"
    d.mkdir()
    (d / "bad.docx").write_bytes(b"not a zip")
    (d / "ok.txt").write_text("陳大文", encoding="utf-8")
    code = main(["mask", "-i", str(d), *_common(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "bad.docx — 處理失敗：檔案有密碼保護或已損壞" in out
    assert list((tmp_path / "out").glob("*_masked.txt"))


def test_dropped_section_in_log(tmp_path):
    (tmp_path / "in").mkdir()
    src = build_media(tmp_path / "in" / "m.docx")
    assert main(["mask", "-i", str(src), *_common(tmp_path)]) == 0
    log = _log(tmp_path)
    assert "冇輸出俾 AI 嘅內容（AI 睇唔到）:" in log
    assert "    圖片  1" in log


def test_restore_text_from_stdin(tmp_path, monkeypatch, capsys):
    (tmp_path / "in").mkdir()
    src = tmp_path / "in" / "a.txt"
    src.write_text("陳大文負責。", encoding="utf-8")
    assert main(["mask", "-i", str(src), *_common(tmp_path)]) == 0
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin", io.StringIO("EMPLOYEE\\_001 跟進，EMPLOYEE_999 待查"))
    assert main(["restore", "--text", *_common(tmp_path)]) == 0
    captured = capsys.readouterr()
    assert "陳大文 跟進" in captured.out
    assert "EMPLOYEE_999" in captured.err


def test_restore_requires_input_or_text():
    with pytest.raises(SystemExit):
        main(["restore", "--project", "t"])


def test_restore_input_and_text_mutually_exclusive(tmp_path):
    with pytest.raises(SystemExit):
        main(["restore", "--project", "t", "--text", "-i", str(tmp_path)])


def test_restore_text_reads_utf8_even_with_legacy_locale_stdin(tmp_path, monkeypatch, capsys):
    """Windows 管道 stdin 預設用 cp950／cp936；AI 回覆檔通常係 UTF-8。"""
    (tmp_path / "in").mkdir()
    src = tmp_path / "in" / "a.txt"
    src.write_text("陳大文負責。", encoding="utf-8")
    assert main(["mask", "-i", str(src), *_common(tmp_path)]) == 0
    capsys.readouterr()
    raw = "﻿EMPLOYEE_001 跟進：「覆核」".encode("utf-8")
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(raw), encoding="cp950", errors="replace"))
    assert main(["restore", "--text", *_common(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out == "陳大文 跟進：「覆核」"


def test_collect_inputs_skips_office_lock_files(tmp_path):  # review M7
    """Word／Excel 開住個檔會留低 ``~$合約.docx``（唔係真檔），唔好當輸入。"""
    from dm.cli import _collect_inputs

    (tmp_path / "合約.docx").write_bytes(b"x")
    (tmp_path / "~$合約.docx").write_bytes(b"lock")
    names = [p.name for p, _rel in _collect_inputs([str(tmp_path)], for_mask=True)]
    assert names == ["合約.docx"]


# ---------------------------------------------------------------------------
# 日期預設唔遮（spec §6.6 第 3 點、§11 第 4 點）
# ---------------------------------------------------------------------------
_DATED = "合約於2025年3月12日生效，付款期為簽約後30日。"


def test_dates_kept_by_default(tmp_path):
    (tmp_path / "in").mkdir()
    src = tmp_path / "in" / "d.txt"
    src.write_text(_DATED, encoding="utf-8")
    assert main(["mask", "-i", str(src), *_common(tmp_path)]) == 0
    (out,) = (tmp_path / "out").glob("*_masked.txt")
    text = out.read_text(encoding="utf-8")
    assert "2025年3月12日" in text and "DATE_TIME" not in text
    assert "日期脫敏         : 關閉（預設）" in _log(tmp_path)


def test_mask_dates_flag(tmp_path):
    (tmp_path / "in").mkdir()
    src = tmp_path / "in" / "d.txt"
    src.write_text(_DATED, encoding="utf-8")
    assert main(["mask", "-i", str(src), "--mask-dates", *_common(tmp_path)]) == 0
    (out,) = (tmp_path / "out").glob("*_masked.txt")
    text = out.read_text(encoding="utf-8")
    assert "2025年3月12日" not in text and "DATE_TIME_" in text
    assert "日期脫敏         : 開啟" in _log(tmp_path)


def test_missing_english_model_is_reported(tmp_path, capsys, monkeypatch):
    import dm.config

    monkeypatch.setitem(dm.config.PROFILE_EN_MODELS, "light", "zz_not_installed_en")
    (tmp_path / "in").mkdir()
    src = build_rich(tmp_path / "in" / "r.docx")
    assert main(["mask", "-i", str(src), *_common(tmp_path)]) == 0
    assert "未安裝英文模型 zz_not_installed_en" in capsys.readouterr().out
    assert "英文 NER         : 未安裝（zz_not_installed_en）" in _log(tmp_path)


def test_english_model_status_in_log(tmp_path):
    import spacy.util

    if not spacy.util.is_package("en_core_web_md"):
        pytest.skip("en_core_web_md 未安裝")
    (tmp_path / "in").mkdir()
    src = build_rich(tmp_path / "in" / "r.docx")
    assert main(["mask", "-i", str(src), *_common(tmp_path)]) == 0
    assert "英文 NER         : 開啟（en_core_web_md）" in _log(tmp_path)


def test_selfcheck_lists_english_models(capsys):
    main(["selfcheck"])
    out = capsys.readouterr().out
    assert "en_core_web_md" in out
