"""文件模型同 Markdown 渲染。"""

from __future__ import annotations

from collections import Counter

from dm.export.markdown import render_markdown
from dm.export.model import (
    BlockDocument,
    Field,
    Heading,
    Note,
    Paragraph,
    Placeholder,
    Quote,
    Table,
)


def F(text, **kw):
    return Field(text, "t", **kw)


def test_heading_paragraph_and_codes_not_escaped():
    doc = BlockDocument(
        [Heading(2, F("定義"), prefix="第一條 "), Paragraph(F("由 PERSON_001 負責"))],
        [],
        Counter(),
    )
    assert render_markdown(doc) == "## 第一條 定義\n\n由 PERSON_001 負責\n"


def test_table_escapes_pipe_newline_and_pads():
    doc = BlockDocument(
        [Table([[F("供應商"), F("備註")], [F("A|B"), None], [F("x\ny")]])],
        [],
        Counter(),
    )
    out = render_markdown(doc)
    assert "| 供應商 | 備註 |\n| --- | --- |\n| A\\|B |  |\n| x<br>y |  |" in out


def test_quote_multiline_and_note_with_author():
    doc = BlockDocument(
        [Quote("講者備註", F("一\n二"))],
        [("批註", [Note("[批註1]", F("請跟進"), author=F("PERSON_002"))])],
        Counter(),
    )
    out = render_markdown(doc)
    assert "> 講者備註：一\n> 二" in out
    assert "---\n\n## 批註\n\n[批註1] PERSON_002：請跟進" in out


def test_note_without_author():
    doc = BlockDocument([], [("註腳", [Note("[^1]:", F("見附件"))])], Counter())
    assert "[^1]: 見附件" in render_markdown(doc)


def test_placeholder_verbatim():
    doc = BlockDocument([Placeholder("[圖片 1 已移除]")], [], Counter())
    assert "[圖片 1 已移除]" in render_markdown(doc)


def test_empty_appendix_section_has_no_rule():
    doc = BlockDocument([Paragraph(F("正文"))], [], Counter())
    assert "---" not in render_markdown(doc)


def test_segments_write_back_and_carry_force_entity():
    author = F("Keith", force_entity="PERSON")
    doc = BlockDocument(
        [Paragraph(F("陳大文到場")), Paragraph(F("   "))],
        [("批註", [Note("[批註1]", F("ok"), author=author)])],
        Counter(),
    )
    segs = doc.segments()
    # 空白 Field 唔出 segment；Note 嘅 author 行先過 text
    assert [s.text for s in segs] == ["陳大文到場", "Keith", "ok"]
    assert segs[1].force_entity == "PERSON"
    assert segs[0].force_entity is None
    segs[0].write([(0, 3, "EMPLOYEE_001")])
    assert doc.body[0].text.text == "EMPLOYEE_001到場"


def test_table_fields_in_row_order():
    doc = BlockDocument([Table([[F("a"), None], [F("b"), F("c")]])], [], Counter())
    assert [f.text for f in doc.fields()] == ["a", "b", "c"]
