"""建立一份包含圖片、圖表、內嵌物件、AlternateContent 文字框、隱藏文字、
移動修訂、超連結、欄位同合併儲存格嘅 docx（測試 AI 版本嘅白名單抽取）。"""

from __future__ import annotations

import io
from pathlib import Path

from docx import Document
from docx.oxml import parse_xml
from PIL import Image

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NSDECL = (
    f'xmlns:w="{W}" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:o="urn:schemas-microsoft-com:office:office"'
)

CHART_P = f"""<w:p {NSDECL}><w:r><w:drawing><wp:inline><wp:docPr id="20" name="Chart" descr="鴻運電子採購額"/>
<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">
<c:chart r:id="rIdChartX"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"""

OBJECT_P = f"""<w:p {NSDECL}><w:r><w:object><v:shape id="ole1"><v:imagedata r:id="rIdPrev" o:title=""/></v:shape>
<o:OLEObject Type="Embed" ProgID="Excel.Sheet.12" ShapeID="ole1" r:id="rIdOle"/></w:object></w:r></w:p>"""

TXBX = '<w:txbxContent><w:p><w:r><w:t>文字框：周志強跟進</w:t></w:r></w:p></w:txbxContent>'
ALT_P = f"""<w:p {NSDECL}><w:r><mc:AlternateContent>
<mc:Choice Requires="wps"><w:drawing><wp:anchor><wp:docPr id="21" name="TB"/><a:graphic>
<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
<wps:wsp><wps:txbx>{TXBX}</wps:txbx></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice>
<mc:Fallback><w:pict><v:shape><v:textbox>{TXBX}</v:textbox></v:shape></w:pict></mc:Fallback>
</mc:AlternateContent></w:r></w:p>"""

HIDDEN_P = f"""<w:p {NSDECL}><w:r><w:t xml:space="preserve">可見文字。</w:t></w:r>
<w:r><w:rPr><w:vanish/></w:rPr><w:t>隱藏：何嘉欣</w:t></w:r></w:p>"""

MOVE_P = f"""<w:p {NSDECL}><w:r><w:t>移動修訂：</w:t></w:r>
<w:moveFrom w:id="31" w:author="X"><w:r><w:t>搬走：李小明</w:t></w:r></w:moveFrom></w:p>"""

LINK_P = """<w:p {ns}><w:hyperlink r:id="{rid}"><w:r><w:t>鴻運電子網站</w:t></w:r></w:hyperlink></w:p>"""

FIELD_P = f"""<w:p {NSDECL}><w:r><w:fldChar w:fldCharType="begin"/></w:r>
<w:r><w:instrText xml:space="preserve"> MERGEFIELD 黃美儀 </w:instrText></w:r>
<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>（合併欄位）</w:t></w:r>
<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>"""


def _tc(text: str, props: str = "") -> str:
    return f"<w:tc><w:tcPr>{props}</w:tcPr><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc>"


TABLE = f"""<w:tbl {NSDECL}><w:tblGrid><w:gridCol/><w:gridCol/><w:gridCol/></w:tblGrid>
<w:tr>{_tc("項目", '<w:gridSpan w:val="2"/>')}{_tc("狀態")}</w:tr>
<w:tr>{_tc("付款", '<w:vMerge w:val="restart"/>')}{_tc("鴻運")}{_tc("完成")}</w:tr>
<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc>{_tc("順昌")}{_tc("待定")}</w:tr>
</w:tbl>"""


def _png() -> io.BytesIO:
    buf = io.BytesIO()
    Image.new("RGB", (1, 1), (255, 0, 0)).save(buf, format="PNG")
    buf.seek(0)
    return buf


def build(dest: Path) -> Path:
    doc = Document()
    doc.add_paragraph("本段由陳大文撰寫")
    doc.add_picture(_png())
    rid = doc.part.relate_to(
        "https://hongwan.example/陳大文",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    link_p = LINK_P.format(ns=NSDECL, rid=rid)
    body = doc.element.body
    sect = body[-1]
    for xml in (CHART_P, OBJECT_P, ALT_P, HIDDEN_P, MOVE_P, link_p, FIELD_P, TABLE):
        sect.addprevious(parse_xml(xml))
    doc.save(str(dest))
    return dest
