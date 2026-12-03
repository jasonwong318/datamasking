"""pptx → :class:`BlockDocument`（AI 版本，白名單抽取）。

每張投影片一個標題（頁碼唔因隱藏頁移位），形狀按位置由上至下、
由左至右排；講者備註放投影片最尾。圖片、圖表數據、內嵌物件、影音
唔輸出；SmartArt 嘅文字由 data part 攞返出嚟。
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import List, Optional

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from dm.export.model import (
    DROP_CHART,
    DROP_EMBEDDED,
    DROP_HIDDEN_SLIDE,
    DROP_IMAGE,
    DROP_MEDIA,
    DROP_PPTX_COMMENT,
    DROP_SMARTART,
    Block,
    BlockDocument,
    ExportOptions,
    Field,
    Heading,
    Paragraph,
    Placeholder,
    Quote,
    Table,
)

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
DGM = "{http://schemas.openxmlformats.org/drawingml/2006/diagram}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_SHAPE_TAGS = {P + "sp", P + "grpSp", P + "graphicFrame", P + "cxnSp", P + "pic"}
_MEDIA_TAGS = {A + "videoFile", A + "audioFile", A + "quickTimeFile", A + "wavAudioFile", A + "audioCd"}


def _clean(text: str) -> str:
    """python-pptx 用 ``\\v`` 表示段內換行。"""
    return (text or "").replace("\v", "\n").strip()


def _sort_key(shape):
    top, left = shape.top, shape.left
    return (top is None, top or 0, left is None, left or 0)


def _is_comment_rel(reltype: str) -> bool:
    return reltype.endswith("/comments")


def _iter_shapes(shapes, dropped: Counter):
    """逐個形狀，唔靠 python-pptx 自己嘅 iteration：

    * ``p:contentPart``（墨跡）—— python-pptx 遇到會爆 AttributeError，成份檔做唔到
    * ``mc:AlternateContent`` —— python-pptx 直接跳過（例如有公式嘅文字框），
      呢度只攞 ``mc:Choice`` 嗰份，唔理 Fallback，避免重複
    """
    for elm in shapes._spTree.iterchildren():
        if elm.tag == MC + "AlternateContent":
            choice = elm.find(MC + "Choice")
            members = list(choice) if choice is not None else []
        else:
            members = [elm]
        for member in members:
            if member.tag == P + "contentPart":
                dropped[DROP_IMAGE] += 1   # 墨跡當圖片計
            elif member.tag in _SHAPE_TAGS:
                yield shapes._shape_factory(member)


class _SlideExtractor:
    def __init__(self, n: int, slide, counters: Counter, dropped: Counter) -> None:
        self.n = n
        self.slide = slide
        self.counters = counters      # 全份文件按類別編號
        self.dropped = dropped
        self.shape_no = 0
        self.smartart_no = 0
        self.blocks: List[Block] = []

    # ------------------------------------------------------------------
    def _placeholder(self, kind: str, label: str) -> None:
        self.dropped[kind] += 1
        self.counters[kind] += 1
        self.blocks.append(Placeholder(f"[{label} {self.counters[kind]} 已移除]"))

    def shapes(self, shapes, title_id: Optional[int]) -> None:
        for shape in sorted(_iter_shapes(shapes, self.dropped), key=_sort_key):
            if title_id is not None and shape.shape_id == title_id:
                continue
            self.shape(shape)

    def shape(self, shape) -> None:
        self.shape_no += 1
        i = self.shape_no
        elem = shape._element
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            self.shapes(shape.shapes, None)
            return
        if elem.tag == P + "pic":
            if any(el.tag in _MEDIA_TAGS for el in elem.iter()):
                self.dropped[DROP_MEDIA] += 1
            else:
                self._placeholder(DROP_IMAGE, "圖片")
            return
        if elem.tag == P + "graphicFrame":
            self.graphic_frame(shape, i)
            return
        if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
            self.text_frame(shape.text_frame, i)

    def text_frame(self, tf, i: int) -> None:
        paras = [(p.level, _clean(p.text), j) for j, p in enumerate(tf.paragraphs)]
        paras = [x for x in paras if x[1]]
        bullets = len(paras) >= 2
        for level, text, j in paras:
            prefix = "  " * level + "- " if bullets else ""
            self.blocks.append(
                Paragraph(Field(text, f"pptx:slide[{self.n}].shape[{i}].p[{j}]"), prefix=prefix)
            )

    def graphic_frame(self, shape, i: int) -> None:
        elem = shape._element
        data = elem.find(f"{A}graphic/{A}graphicData")
        uri = data.get("uri") if data is not None else ""
        if getattr(shape, "has_table", False) and shape.has_table:
            rows: List[List[Optional[Field]]] = []
            for r, row in enumerate(shape.table.rows):
                cells: List[Optional[Field]] = []
                for c, cell in enumerate(row.cells):
                    if cell.is_spanned:
                        cells.append(None)
                    else:
                        cells.append(
                            Field(_clean(cell.text), f"pptx:slide[{self.n}].shape[{i}].table.r{r}c{c}")
                        )
                rows.append(cells)
            if rows:
                self.blocks.append(Table(rows))
            return
        if getattr(shape, "has_chart", False) and shape.has_chart:
            chart = shape.chart
            title = ""
            if chart.has_title and chart.chart_title.has_text_frame:
                title = _clean(chart.chart_title.text_frame.text)
            self.dropped[DROP_CHART] += 1
            self.counters[DROP_CHART] += 1
            label = f"[圖表 {self.counters[DROP_CHART]} 已移除]"
            if title:
                self.blocks.append(
                    Quote(f"{label} 標題", Field(title, f"pptx:slide[{self.n}].shape[{i}].chart"))
                )
            else:
                self.blocks.append(Placeholder(label))
            return
        if uri and uri.endswith("/diagram"):
            self.smartart(elem)
            return
        if elem.find(f".//{P}oleObj") is not None:
            self._placeholder(DROP_EMBEDDED, "內嵌物件")

    def smartart(self, elem) -> None:
        self.smartart_no += 1
        k = self.smartart_no
        rel_ids = elem.find(f".//{DGM}relIds")
        rid = rel_ids.get(R + "dm") if rel_ids is not None else None
        part = None
        if rid:
            rel = self.slide.part.rels.get(rid)
            part = rel.target_part if rel is not None and not rel.is_external else None
        if part is None:
            self._placeholder(DROP_SMARTART, "SmartArt")
            return
        root = etree.fromstring(part.blob)
        for p in root.iter(A + "p"):
            text = "".join(t.text or "" for t in p.iter(A + "t")).strip()
            if text:
                self.blocks.append(
                    Paragraph(Field(text, f"pptx:slide[{self.n}].smartart[{k}]"), prefix="- ")
                )

    # ------------------------------------------------------------------
    def extract(self, hidden: bool) -> List[Block]:
        slide = self.slide
        title_shape = slide.shapes.title
        title_text = _clean(title_shape.text_frame.text) if title_shape is not None else ""
        mark = "（隱藏投影片）" if hidden else ""
        if title_text:
            heading = Heading(2, Field(title_text, f"pptx:slide[{self.n}].title"),
                              prefix=f"第 {self.n} 頁{mark}：")
        else:
            heading = Heading(2, Field("", f"pptx:slide[{self.n}].title"), prefix=f"第 {self.n} 頁{mark}")
        self.blocks.append(heading)
        self.shapes(slide.shapes, title_shape.shape_id if title_shape is not None else None)

        if slide.has_notes_slide:
            tf = slide.notes_slide.notes_text_frame
            notes = _clean(tf.text) if tf is not None else ""
            if notes:
                self.blocks.append(Quote("講者備註", Field(notes, f"pptx:slide[{self.n}].notes")))

        for rel in slide.part.rels.values():
            if _is_comment_rel(rel.reltype) and not rel.is_external:
                self.dropped[DROP_PPTX_COMMENT] += _comment_count(rel.target_part)
        return self.blocks


def _comment_count(part) -> int:
    """批註 part 入面有幾多條批註（新舊格式都係 ``cm``）；讀唔到當 1。"""
    try:
        root = etree.fromstring(part.blob)
    except etree.XMLSyntaxError:
        return 1
    n = sum(1 for el in root.iter() if isinstance(el.tag, str) and etree.QName(el).localname == "cm")
    return n or 1


def extract_pptx(path: Path, options: ExportOptions) -> BlockDocument:
    """將一份 pptx 抽成 AI 版本嘅文件模型。"""
    prs = Presentation(str(path))
    dropped: Counter = Counter()
    counters: Counter = Counter()
    body: List[Block] = []
    for n, slide in enumerate(prs.slides, start=1):
        hidden = slide._element.get("show") in ("0", "false")
        if hidden and not options.include_hidden:
            dropped[DROP_HIDDEN_SLIDE] += 1
            continue
        body.extend(_SlideExtractor(n, slide, counters, dropped).extract(hidden))
    return BlockDocument(body=body, appendix=[], dropped=dropped)
