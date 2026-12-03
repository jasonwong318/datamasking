"""Word 自動編號還原。"""

from __future__ import annotations

import pytest
from docx import Document
from lxml import etree

from dm.export.numbering import NumberingResolver, format_number
from tests.make_numbered_docx import build

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


@pytest.mark.parametrize(
    "n,fmt,exp",
    [
        (1, "decimal", "1"), (10, "decimal", "10"),
        (1, "chineseCounting", "一"), (10, "chineseCounting", "十"),
        (11, "chineseCounting", "十一"), (20, "chineseCounting", "二十"),
        (21, "chineseCounting", "二十一"), (100, "chineseCounting", "一百"),
        (101, "chineseCounting", "一百零一"), (110, "chineseCounting", "一百一十"),
        (11, "chineseCountingThousand", "十一"), (21, "taiwaneseCounting", "二十一"),
        (3, "ideographTraditional", "丙"), (10, "ideographTraditional", "癸"),
        (11, "ideographTraditional", None),
        (1, "lowerLetter", "a"), (26, "lowerLetter", "z"), (27, "lowerLetter", "aa"),
        (28, "upperLetter", "BB"),
        (4, "lowerRoman", "iv"), (9, "lowerRoman", "ix"), (14, "upperRoman", "XIV"),
        (9, "decimalZero", "09"), (10, "decimalZero", "10"),
        (1, "decimalFullWidth", "１"), (12, "decimalFullWidth", "１２"),
        (3, "decimalEnclosedCircle", "③"), (20, "decimalEnclosedCircle", "⑳"),
        (21, "decimalEnclosedCircle", None),
        (5, "bullet", "-"), (2, "none", ""),
        (2, "cardinalText", None), (2, "ordinal", None),
    ],
)
def test_format_number(n, fmt, exp):
    assert format_number(n, fmt) == exp


def _resolver_and_paragraphs(path):
    doc = Document(str(path))
    resolver = NumberingResolver(doc.part.numbering_part.element, doc.styles.element)
    return resolver, list(doc.element.body.iter(f"{W}p"))


def test_contract_numbering_matches_word(tmp_path):
    resolver, paragraphs = _resolver_and_paragraphs(build(tmp_path / "n.docx"))
    labels = [resolver.label_for(p) for p in paragraphs]
    assert labels == [
        "第一條", "1.1", "(a)", "(b)", "1.2", "第二條", "2.1",
        "甲、", "乙、", "5.", None, "第三條",
    ]
    assert resolver.unsupported == 0


def _numbering(abstract_lvls: str, num_extra: str = "") -> etree._Element:
    return etree.fromstring(
        f'<w:numbering {NS}><w:abstractNum w:abstractNumId="0">{abstract_lvls}'
        f'</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/>{num_extra}'
        f"</w:num></w:numbering>"
    )


def _p(ilvl: int) -> etree._Element:
    return etree.fromstring(
        f'<w:p {NS}><w:pPr><w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="1"/>'
        f"</w:numPr></w:pPr></w:p>"
    )


def test_lvl_restart_zero_keeps_counting():
    root = _numbering(
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
        '<w:lvlText w:val="%1"/></w:lvl>'
        '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
        '<w:lvlRestart w:val="0"/><w:lvlText w:val="%1.%2"/></w:lvl>'
    )
    r = NumberingResolver(root, None)
    assert [r.label_for(_p(i)) for i in (0, 1, 0, 1)] == ["1", "1.1", "2", "2.2"]


def test_unsupported_format_falls_back_to_decimal_and_counts():
    root = _numbering(
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="cardinalText"/>'
        '<w:lvlText w:val="Item %1"/></w:lvl>'
    )
    r = NumberingResolver(root, None)
    assert [r.label_for(_p(0)) for _ in range(2)] == ["Item 1", "Item 2"]
    assert r.unsupported == 2


def test_bullet_level_returns_dash():
    root = _numbering(
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/>'
        '<w:lvlText w:val=""/></w:lvl>'
    )
    assert NumberingResolver(root, None).label_for(_p(0)) == "-"


def test_no_numbering_part_means_no_labels():
    assert NumberingResolver(None, None).label_for(_p(0)) is None
