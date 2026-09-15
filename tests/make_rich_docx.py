"""建立一個包含所有「易漏位置」嘅 docx 測試檔。

python-docx 冇 API 整文字框／批註／註腳，所以呢度直接注入 XML，
順便證明本工具嘅 XML 層掃描真係涵蓋得到呢啲位置。
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from docx import Document
from docx.shared import RGBColor
from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = f'xmlns:w="{W}"'

COMMENTS_XML = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:comments {NS}>
  <w:comment w:id="1" w:author="陳大文" w:date="2025-03-12T00:00:00Z" w:initials="CDM">
    <w:p><w:r><w:t>批註內容：李小明話呢張單係順昌精密開嘅，聯絡 91234567</w:t></w:r></w:p>
  </w:comment>
</w:comments>"""

FOOTNOTES_XML = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:footnotes {NS}>
  <w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>
  <w:footnote w:id="1">
    <w:p><w:r><w:t>註腳：本項目由黃美儀覆核，廠區 V8，身份證 A123456(7)。</w:t></w:r></w:p>
  </w:footnote>
</w:footnotes>"""

TEXTBOX_XML = f"""<w:p {NS}>
  <w:r>
    <w:pict xmlns:v="urn:schemas-microsoft-com:vml">
      <v:shape style="width:400pt;height:60pt">
        <v:textbox>
          <w:txbxContent>
            <w:p><w:r><w:t>文字框內：周志強負責跟進鴻運電子有限公司嘅付款。</w:t></w:r></w:p>
          </w:txbxContent>
        </v:textbox>
      </v:shape>
    </w:pict>
  </w:r>
</w:p>"""

DELTEXT_XML = f"""<w:p {NS}>
  <w:r><w:t>修訂前原文：</w:t></w:r>
  <w:del w:id="9" w:author="A" w:date="2025-03-12T00:00:00Z">
    <w:r><w:delText>（已刪除）供應商其實係恒基五金貿易行，經辦人何嘉欣。</w:delText></w:r>
  </w:del>
  <w:r><w:t>修訂後內容。</w:t></w:r>
</w:p>"""


def build(dest: Path) -> Path:
    doc = Document()
    doc.core_properties.author = "陳大文"
    doc.core_properties.last_modified_by = "李小明"
    doc.core_properties.title = "鴻運電子盡職調查底稿"

    doc.add_heading("內部審計底稿", 0)

    # 故意將「陳大文」拆散喺三個唔同格式嘅 run
    p = doc.add_paragraph()
    p.add_run("本次審計由")
    p.add_run("陳").bold = True
    p.add_run("大").italic = True
    r = p.add_run("文")
    r.font.color.rgb = RGBColor(0xFF, 0, 0)
    tail = p.add_run("主任負責，訪談鴻運電子有限公司，電話 9123 4567。")
    tail.underline = True

    # 表格 + 巢狀表格
    t = doc.add_table(rows=2, cols=2)
    t.style = "Table Grid"
    t.cell(0, 0).text = "供應商"
    t.cell(0, 1).text = "聯絡人"
    t.cell(1, 0).text = "順昌精密"
    t.cell(1, 1).text = "黃美儀"
    inner = t.cell(1, 1).add_table(rows=1, cols=1)
    inner.cell(0, 0).text = "巢狀表格：周志強，身份證 A123456(7)，工號 EMP-10234"

    # 頁眉頁腳
    doc.sections[0].header.paragraphs[0].text = "機密 — 負責人：陳大文"
    doc.sections[0].footer.paragraphs[0].text = "V1廠區 / 合約 PO-2025-00147"

    # 文字框 + 修訂已刪文字（注入 XML）
    body = doc.element.body
    for xml in (TEXTBOX_XML, DELTEXT_XML):
        body.insert(len(body) - 1, etree.fromstring(xml))

    doc.save(str(dest))
    _inject_parts(dest)
    return dest


def _inject_parts(path: Path) -> None:
    """將 comments.xml / footnotes.xml 直接寫入 zip（連埋 relationship）。"""
    tmp = path.with_suffix(".tmp.docx")
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    ct_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    base = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(
        tmp, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/_rels/document.xml.rels":
                root = etree.fromstring(data)
                for rid, target, kind in (
                    ("rIdCmt", "comments.xml", "comments"),
                    ("rIdFtn", "footnotes.xml", "footnotes"),
                ):
                    el = etree.SubElement(root, f"{{{rel_ns}}}Relationship")
                    el.set("Id", rid)
                    el.set("Type", f"{base}/{kind}")
                    el.set("Target", target)
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
            elif item.filename == "[Content_Types].xml":
                root = etree.fromstring(data)
                for part, ct in (
                    ("/word/comments.xml", "comments"),
                    ("/word/footnotes.xml", "footnotes"),
                ):
                    el = etree.SubElement(root, f"{{{ct_ns}}}Override")
                    el.set("PartName", part)
                    el.set(
                        "ContentType",
                        "application/vnd.openxmlformats-officedocument."
                        f"wordprocessingml.{ct}+xml",
                    )
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
            zout.writestr(item, data)
        zout.writestr("word/comments.xml", COMMENTS_XML)
        zout.writestr("word/footnotes.xml", FOOTNOTES_XML)

    shutil.move(str(tmp), str(path))


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "rich.docx")
    print(build(out))
