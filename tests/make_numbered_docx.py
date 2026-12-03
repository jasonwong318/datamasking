"""建立一份用自動編號嘅合同式 docx（測試 Word 編號還原）。

python-docx 冇 API 定義多層編號，所以直接替換 ``word/numbering.xml``，
再喺段落／樣式注入 ``w:numPr``。
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import parse_xml

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = f'xmlns:w="{W}"'


def _lvl(ilvl, fmt, text, start=1, extra=""):
    return (
        f'<w:lvl w:ilvl="{ilvl}"><w:start w:val="{start}"/><w:numFmt w:val="{fmt}"/>'
        f'{extra}<w:lvlText w:val="{text}"/></w:lvl>'
    )


NUMBERING_XML = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering {NS}>
  <w:abstractNum w:abstractNumId="0">
    {_lvl(0, "chineseCounting", "第%1條")}
    {_lvl(1, "decimal", "%1.%2", extra='<w:isLgl/>')}
    {_lvl(2, "lowerLetter", "(%3)")}
  </w:abstractNum>
  <w:abstractNum w:abstractNumId="1">
    {_lvl(0, "ideographTraditional", "%1、")}
  </w:abstractNum>
  <w:abstractNum w:abstractNumId="2">
    {_lvl(0, "decimal", "%1.")}
  </w:abstractNum>
  <w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>
  <w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>
  <w:num w:numId="3"><w:abstractNumId w:val="2"/>
    <w:lvlOverride w:ilvl="0"><w:startOverride w:val="5"/></w:lvlOverride>
  </w:num>
</w:numbering>"""

# (numId, ilvl, 文字)；numId None = 冇直接編號
PARAGRAPHS = [
    (1, 0, "定義"),
    (1, 1, "本合同所指甲方為鴻運電子有限公司。"),
    (1, 2, "甲方聯絡人陳大文。"),
    (1, 2, "乙方聯絡人李小明。"),
    (1, 1, "其他定義。"),
    (1, 0, "付款"),
    (1, 1, "付款期限為三十日。"),
    (2, 0, "附件一"),
    (2, 0, "附件二"),
    (3, 0, "由第五項開始。"),
    (None, None, "普通段落，冇編號。"),
]
STYLED_PARAGRAPH = "違約責任"   # 用 ClauseHeading 樣式，繼承 numId=1 ilvl=0


def _num_pr(num_id: int, ilvl: int):
    return parse_xml(
        f'<w:numPr {NS}><w:ilvl w:val="{ilvl}"/><w:numId w:val="{num_id}"/></w:numPr>'
    )


def build(dest: Path) -> Path:
    doc = Document()
    style = doc.styles.add_style("ClauseHeading", WD_STYLE_TYPE.PARAGRAPH)
    style.base_style = doc.styles["Normal"]
    style.element.get_or_add_pPr().append(_num_pr(1, 0))

    for num_id, ilvl, text in PARAGRAPHS:
        p = doc.add_paragraph(text)
        if num_id is not None:
            p._p.get_or_add_pPr().append(_num_pr(num_id, ilvl))
    doc.add_paragraph(STYLED_PARAGRAPH, style="ClauseHeading")

    doc.save(str(dest))
    _replace_part(dest, "word/numbering.xml", NUMBERING_XML)
    return dest


def _replace_part(path: Path, name: str, content: str) -> None:
    tmp = path.with_suffix(".tmp.docx")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = content.encode("utf-8") if item.filename == name else zin.read(item.filename)
            zout.writestr(item, data)
    shutil.move(str(tmp), str(path))
