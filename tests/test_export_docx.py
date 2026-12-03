"""docx → Markdown 抽取器。"""

from __future__ import annotations

from dm.export.docx_extract import extract_docx
from dm.export.markdown import render_markdown
from dm.export.model import (
    DROP_CHART,
    DROP_COMMENTS,
    DROP_DELETED_REVISION,
    DROP_EMBEDDED,
    DROP_HIDDEN_TEXT,
    DROP_IMAGE,
    ExportOptions,
)
from tests.make_media_docx import build as build_media
from tests.make_numbered_docx import build as build_numbered
from tests.make_rich_docx import build as build_rich


def md(path, **opt):
    return render_markdown(extract_docx(path, ExportOptions(**opt)))


def test_rich_docx_structure(tmp_path):
    out = md(build_rich(tmp_path / "r.docx"))
    assert "# 內部審計底稿" in out
    assert "> [文字框]：文字框內：周志強負責跟進鴻運電子有限公司嘅付款。" in out
    assert "已刪除" not in out
    assert "## 頁眉／頁腳" in out and "## 註腳" in out and "## 批註" in out
    assert "[批註1] 陳大文：批註內容" in out
    assert "巢狀表格：周志強" in out
    assert "機密 — 負責人：陳大文" in out
    assert "[^1]: 註腳：本項目由黃美儀覆核" in out


def test_rich_docx_split_runs_joined(tmp_path):
    out = md(build_rich(tmp_path / "r.docx"))
    assert "本次審計由陳大文主任負責" in out


def test_media_placeholders_and_counts(tmp_path):
    doc = extract_docx(build_media(tmp_path / "m.docx"), ExportOptions())
    out = render_markdown(doc)
    for s in ("[圖片 1 已移除]", "[圖表 1 已移除]", "[內嵌物件 1 已移除]"):
        assert s in out
    assert doc.dropped[DROP_IMAGE] == 1
    assert doc.dropped[DROP_CHART] == 1
    assert doc.dropped[DROP_EMBEDDED] == 1
    assert out.count("文字框：周志強跟進") == 1
    assert "何嘉欣" not in out and "可見文字。" in out
    assert doc.dropped[DROP_HIDDEN_TEXT] == 1
    assert "李小明" not in out and doc.dropped[DROP_DELETED_REVISION] >= 1
    assert "hongwan.example" not in out and "鴻運電子網站" in out
    assert "MERGEFIELD" not in out and "（合併欄位）" in out
    assert "鴻運電子採購額" not in out  # alt text 唔出


def test_include_hidden_option(tmp_path):
    assert "何嘉欣" in md(build_media(tmp_path / "m.docx"), include_hidden=True)


def test_no_comments_option(tmp_path):
    doc = extract_docx(build_rich(tmp_path / "r.docx"), ExportOptions(include_comments=False))
    out = render_markdown(doc)
    assert "批註" not in out.split("---")[0]
    assert "## 批註" not in out
    assert doc.dropped[DROP_COMMENTS] == 1


def test_merged_cells(tmp_path):
    out = md(build_media(tmp_path / "m.docx"))
    assert (
        "| 項目 |  | 狀態 |\n| --- | --- | --- |\n| 付款 | 鴻運 | 完成 |\n|  | 順昌 | 待定 |"
        in out
    )


def test_numbered_contract(tmp_path):
    out = md(build_numbered(tmp_path / "n.docx"))
    assert "第一條 定義" in out
    assert "\n1.1 本合同" in out
    assert "\n(a) 甲方" in out
    assert "\n甲、 附件一" in out
    assert "\n第三條 違約責任" in out


def test_ai_mode_end_to_end_no_leak(ai_masker, tmp_path):
    r = ai_masker.mask_file(build_rich(tmp_path / "r.docx"))
    assert r.ok, r.leaks
    assert r.output.suffix == ".md"
    text = r.output.read_text(encoding="utf-8")
    for name in ("陳大文", "李小明", "黃美儀", "周志強", "鴻運電子", "順昌精密",
                 "A123456", "91234567", "EMP-10234", "PO-2025-00147"):
        assert name not in text
    assert "[批註1] EMPLOYEE_" in text


def test_ai_mode_media_no_leak(ai_masker, tmp_path):
    r = ai_masker.mask_file(build_media(tmp_path / "m.docx"))
    assert r.ok, r.leaks
    text = r.output.read_text(encoding="utf-8")
    for name in ("陳大文", "周志強", "何嘉欣", "李小明", "黃美儀", "鴻運電子"):
        assert name not in text
