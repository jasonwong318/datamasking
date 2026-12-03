"""pptx → Markdown 抽取器。"""

from __future__ import annotations

import pytest

from dm.export.markdown import render_markdown
from dm.export.model import DROP_CHART, DROP_HIDDEN_SLIDE, DROP_IMAGE, ExportOptions
from dm.export.pptx_extract import extract_pptx
from tests.make_rich_pptx import build


@pytest.fixture
def pptx(tmp_path):
    return build(tmp_path / "p.pptx")


def md(path, **opt):
    return render_markdown(extract_pptx(path, ExportOptions(**opt)))


def test_slide_headings_and_bullets(pptx):
    out = md(pptx)
    assert "## 第 1 頁：鴻運電子盡調" in out
    assert "- 負責人：陳大文\n\n- 覆核：黃美儀" in out


def test_group_children_sorted_by_position(pptx):
    out = md(pptx)
    assert out.index("群組乙：何嘉欣") < out.index("群組甲：李小明")


def test_table_notes_placeholders(pptx):
    doc = extract_pptx(pptx, ExportOptions())
    out = render_markdown(doc)
    assert "| 供應商 | 聯絡人 |" in out and "| 順昌精密 | 周志強 |" in out
    assert "> 講者備註：備註：EMP-10234" in out
    assert "[圖片 1 已移除]" in out
    assert "> [圖表 1 已移除] 標題：順昌精密採購額" in out
    assert doc.dropped[DROP_IMAGE] == 1 and doc.dropped[DROP_CHART] == 1
    # 圖表數據（類別、系列名）唔出
    assert "金額" not in out and "Q1" not in out


def test_notes_at_end_of_slide(pptx):
    out = md(pptx)
    assert out.index("群組甲：李小明") < out.index("> 講者備註") < out.index("## 第 4 頁")


def test_hidden_slide_skipped_and_counted(pptx):
    doc = extract_pptx(pptx, ExportOptions())
    out = render_markdown(doc)
    assert "恒基五金" not in out
    assert doc.dropped[DROP_HIDDEN_SLIDE] == 1
    assert "## 第 4 頁" in out  # 頁碼唔會因為隱藏頁而移位


def test_include_hidden(pptx):
    out = md(pptx, include_hidden=True)
    assert "恒基五金" in out and "（隱藏投影片）" in out


def test_smartart_text_extracted(pptx):
    out = md(pptx)
    assert "- SmartArt：Kathy Ho" in out and "- 覆核" in out


def test_ai_mode_end_to_end_no_leak(ai_masker, tmp_path):
    r = ai_masker.mask_file(build(tmp_path / "p.pptx"))
    assert r.ok, r.leaks
    assert r.output.suffix == ".md"
    text = r.output.read_text(encoding="utf-8")
    for s in ("陳大文", "黃美儀", "周志強", "李小明", "何嘉欣", "鴻運電子", "順昌精密",
              "EMP-10234", "Kathy Ho"):
        assert s not in text


def _deck_with(tmp_path, xml: str):
    from lxml import etree
    from pptx import Presentation

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "測試"
    slide.shapes._spTree.append(etree.fromstring(xml))
    dest = tmp_path / "x.pptx"
    prs.save(str(dest))
    return dest


_NS = (
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
)


def _sp(text: str, sid: int) -> str:
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="TB{sid}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="0" y="3000000"/><a:ext cx="100" cy="100"/></a:xfrm></p:spPr>'
        f'<p:txBody><a:bodyPr/><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>'
    )


def test_ink_content_part_does_not_crash(tmp_path):
    from dm.export.model import DROP_IMAGE

    doc = extract_pptx(_deck_with(tmp_path, f'<p:contentPart {_NS} r:id="rIdInk"/>'), ExportOptions())
    assert "## 第 1 頁：測試" in render_markdown(doc)
    assert doc.dropped[DROP_IMAGE] == 1


def test_alternate_content_shape_extracted_once(tmp_path):
    xml = (
        f'<mc:AlternateContent {_NS}><mc:Choice Requires="a14">{_sp("公式框：周志強", 50)}</mc:Choice>'
        f'<mc:Fallback>{_sp("公式框：周志強", 51)}</mc:Fallback></mc:AlternateContent>'
    )
    out = render_markdown(extract_pptx(_deck_with(tmp_path, xml), ExportOptions()))
    assert out.count("公式框：周志強") == 1
