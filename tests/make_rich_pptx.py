"""建立一份測試 AI 版本 pptx 抽取嘅簡報（全部虛構資料）。

1. 標題 + 兩段文字框 + 圖片 + 有標題嘅棒形圖
2. 表格 + 群組（兩個文字框，位置倒轉）+ 講者備註
3. 隱藏投影片
4. 注入嘅 SmartArt（data part 入面有人名）
"""

from __future__ import annotations

import io
from pathlib import Path

from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.opc.constants import CONTENT_TYPE as CT
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.util import Inches

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
DGM_NS = "http://schemas.openxmlformats.org/drawingml/2006/diagram"

DATA_XML = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<dgm:dataModel xmlns:dgm="{DGM_NS}" xmlns:a="{A_NS}">
  <dgm:ptLst>
    <dgm:pt modelId="1" type="doc"><dgm:t><a:bodyPr/><a:p><a:endParaRPr/></a:p></dgm:t></dgm:pt>
    <dgm:pt modelId="2"><dgm:t><a:bodyPr/><a:p><a:r><a:t>SmartArt：Kathy Ho</a:t></a:r></a:p></dgm:t></dgm:pt>
    <dgm:pt modelId="3"><dgm:t><a:bodyPr/><a:p><a:r><a:t>覆核</a:t></a:r></a:p></dgm:t></dgm:pt>
  </dgm:ptLst>
</dgm:dataModel>"""


def _frame_xml(rid: str) -> str:
    return f"""<p:graphicFrame xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}">
  <p:nvGraphicFramePr><p:cNvPr id="40" name="Diagram 1"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>
  <p:xfrm><a:off x="914400" y="914400"/><a:ext cx="4572000" cy="2286000"/></p:xfrm>
  <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/diagram">
    <dgm:relIds xmlns:dgm="{DGM_NS}" r:dm="{rid}" r:lo="" r:qs="" r:cs=""/>
  </a:graphicData></a:graphic>
</p:graphicFrame>"""


def _png() -> io.BytesIO:
    buf = io.BytesIO()
    Image.new("RGB", (1, 1), (0, 0, 255)).save(buf, format="PNG")
    buf.seek(0)
    return buf


def build(dest: Path) -> Path:
    prs = Presentation()
    title_only = prs.slide_layouts[5]
    blank = prs.slide_layouts[6]

    # 1 -------------------------------------------------------------------
    s1 = prs.slides.add_slide(title_only)
    s1.shapes.title.text = "鴻運電子盡調"
    tf = s1.shapes.add_textbox(Inches(0.5), Inches(1.5), Inches(4), Inches(1)).text_frame
    tf.text = "負責人：陳大文"
    tf.add_paragraph().text = "覆核：黃美儀"
    s1.shapes.add_picture(_png(), Inches(5), Inches(1.5), Inches(1), Inches(1))
    data = CategoryChartData()
    data.categories = ["Q1", "Q2"]
    data.add_series("金額", (10, 20))
    chart = s1.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.5), Inches(3), Inches(6), Inches(3), data
    ).chart
    chart.has_title = True
    chart.chart_title.text_frame.text = "順昌精密採購額"

    # 2 -------------------------------------------------------------------
    s2 = prs.slides.add_slide(title_only)
    s2.shapes.title.text = "明細"
    table = s2.shapes.add_table(2, 2, Inches(0.5), Inches(1.5), Inches(5), Inches(1)).table
    for (r, c), text in {
        (0, 0): "供應商", (0, 1): "聯絡人", (1, 0): "順昌精密", (1, 1): "周志強",
    }.items():
        table.cell(r, c).text = text
    group = s2.shapes.add_group_shape()
    group.shapes.add_textbox(Inches(0.5), Inches(5), Inches(3), Inches(0.5)).text_frame.text = "群組甲：李小明"
    group.shapes.add_textbox(Inches(0.5), Inches(3.5), Inches(3), Inches(0.5)).text_frame.text = "群組乙：何嘉欣"
    s2.notes_slide.notes_text_frame.text = "備註：EMP-10234"

    # 3 -------------------------------------------------------------------
    s3 = prs.slides.add_slide(title_only)
    s3.shapes.title.text = "隱藏頁：恒基五金貿易行"
    s3._element.set("show", "0")

    # 4 -------------------------------------------------------------------
    s4 = prs.slides.add_slide(blank)
    part = Part(
        PackURI("/ppt/diagrams/data1.xml"), CT.DML_DIAGRAM_DATA, s4.part.package,
        DATA_XML.encode("utf-8"),
    )
    rid = s4.part.relate_to(part, RT.DIAGRAM_DATA)
    s4.shapes._spTree.append(etree.fromstring(_frame_xml(rid)))

    prs.save(str(dest))
    return dest
