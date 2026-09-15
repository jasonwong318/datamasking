"""PowerPoint (.pptx) handler。

易漏位置
--------
* 文字方塊 —— 最明顯嗰個
* **群組圖形（group shapes）** —— 要**遞迴**落去，好多工具喺呢度漏
* 表格
* **講者備註（speaker notes）** —— 內部審計簡報最常喺呢度寫真實個案
* **SmartArt** —— python-pptx 冇 API，要直接改 ``ppt/diagrams/data*.xml``
* 圖表嘅類別／系列名稱
* 投影片母片／版面配置嘅預留位置文字

同 docx 一樣，文字係散落喺多個 run 入面，所以用 offset 對照表逐個 run
剪接，保留每個 run 嘅字型／顏色設定。
"""

from __future__ import annotations

import re
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from dm.io.base import TextSegment

# DrawingML 文字元素（SmartArt 嘅文字就係用呢個）
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
A_T = f"{{{A_NS}}}t"

_DIAGRAM_PART = re.compile(r"^/ppt/diagrams/(data|drawing)\d*\.xml$")


class _RunParagraph:
    """包住一個 python-pptx paragraph，提供 text + run 級剪接。"""

    def __init__(self, paragraph) -> None:
        self.runs = list(paragraph.runs)
        self.offsets: list[tuple[int, int]] = []
        pos = 0
        for run in self.runs:
            length = len(run.text or "")
            self.offsets.append((pos, pos + length))
            pos += length
        self.text = "".join(r.text or "" for r in self.runs)

    def apply(self, replacements: list[tuple[int, int, str]]) -> None:
        if not replacements or not self.runs:
            return
        pending = [r.text or "" for r in self.runs]

        for start, end, new in sorted(replacements, key=lambda r: r[0], reverse=True):
            placed = False
            for i, (run_start, run_end) in enumerate(self.offsets):
                if run_end <= start or run_start >= end:
                    continue
                local_start = max(start, run_start) - run_start
                local_end = min(end, run_end) - run_start
                current = pending[i]
                if not placed:
                    pending[i] = current[:local_start] + new + current[local_end:]
                    placed = True
                else:
                    pending[i] = current[:local_start] + current[local_end:]

        for run, text in zip(self.runs, pending):
            run.text = text


class _XmlText:
    """包住一個 DrawingML ``a:t``（SmartArt 用）。"""

    def __init__(self, node: etree._Element) -> None:
        self.node = node
        self.text = node.text or ""

    def apply(self, replacements: list[tuple[int, int, str]]) -> None:
        result = self.text
        for start, end, new in sorted(replacements, key=lambda r: r[0], reverse=True):
            result = result[:start] + new + result[end:]
        self.node.text = result
        self.text = result


class PptxHandler:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.prs = Presentation(str(self.path))
        self._dirty_parts: dict[object, etree._Element] = {}

    # ------------------------------------------------------------------
    def segments(self) -> list[TextSegment]:
        segments: list[TextSegment] = []

        for idx, slide in enumerate(self.prs.slides, start=1):
            prefix = f"pptx:slide[{idx}]"
            segments.extend(self._shape_segments(slide.shapes, prefix))

            # 講者備註——內部審計簡報最容易喺呢度漏
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame
                if notes is not None:
                    segments.extend(
                        self._frame_segments(notes, f"{prefix}.notes")
                    )

        # 母片／版面配置：只掃**非預留位置**嘅圖形。
        #
        # 預留位置入面淨係範本提示文字（「按一下以編輯母片標題樣式」），
        # 掃佢會產生大量誤報噪音（實測一個空白範本就出咗 27 個假
        # ORGANIZATION）。公司自己加落母片嘅嘢（頁尾公司名、機密標示、
        # 部門名）全部係非預留位置圖形，所以呢個過濾唔會漏真嘢。
        for m_idx, master in enumerate(self.prs.slide_masters, start=1):
            segments.extend(
                self._shape_segments(
                    master.shapes, f"pptx:master[{m_idx}]", skip_placeholders=True
                )
            )
            for l_idx, layout in enumerate(master.slide_layouts, start=1):
                segments.extend(
                    self._shape_segments(
                        layout.shapes,
                        f"pptx:master[{m_idx}].layout[{l_idx}]",
                        skip_placeholders=True,
                    )
                )

        # SmartArt（python-pptx 冇 API，直接改 XML）
        segments.extend(self._diagram_segments())
        return segments

    # ------------------------------------------------------------------
    def _shape_segments(
        self, shapes, prefix: str, skip_placeholders: bool = False
    ) -> list[TextSegment]:
        out: list[TextSegment] = []
        for s_idx, shape in enumerate(shapes):
            loc = f"{prefix}.shape[{s_idx}]"

            # 群組圖形要遞迴——呢個係最常見嘅遺漏點
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                out.extend(
                    self._shape_segments(
                        shape.shapes, f"{loc}.group", skip_placeholders
                    )
                )
                continue

            if skip_placeholders and getattr(shape, "is_placeholder", False):
                continue

            if getattr(shape, "has_table", False):
                table = shape.table
                for r, row in enumerate(table.rows):
                    for c, cell in enumerate(row.cells):
                        out.extend(
                            self._frame_segments(
                                cell.text_frame, f"{loc}.table.r{r}c{c}"
                            )
                        )
                continue

            if getattr(shape, "has_chart", False):
                out.extend(self._chart_segments(shape.chart, f"{loc}.chart"))

            if shape.has_text_frame:
                out.extend(self._frame_segments(shape.text_frame, loc))
        return out

    @staticmethod
    def _frame_segments(text_frame, prefix: str) -> list[TextSegment]:
        out: list[TextSegment] = []
        for p_idx, paragraph in enumerate(text_frame.paragraphs):
            para = _RunParagraph(paragraph)
            if not para.text.strip():
                continue
            out.append(
                TextSegment(
                    text=para.text,
                    locator=f"{prefix}.p[{p_idx}]",
                    write=para.apply,
                )
            )
        return out

    @staticmethod
    def _chart_segments(chart, prefix: str) -> list[TextSegment]:
        out: list[TextSegment] = []
        try:
            if chart.has_title and chart.chart_title.has_text_frame:
                para = _RunParagraph(chart.chart_title.text_frame.paragraphs[0])
                if para.text.strip():
                    out.append(
                        TextSegment(
                            text=para.text,
                            locator=f"{prefix}.title",
                            write=para.apply,
                        )
                    )
        except Exception:
            pass
        return out

    # ------------------------------------------------------------------
    def _diagram_segments(self) -> list[TextSegment]:
        """SmartArt：直接掃 ``ppt/diagrams/data*.xml`` 入面嘅 ``a:t``。"""
        out: list[TextSegment] = []
        for part in self.prs.part.package.iter_parts():
            name = str(part.partname)
            if not _DIAGRAM_PART.match(name):
                continue
            element = getattr(part, "element", None)
            if element is not None:
                root = element
            else:
                try:
                    root = etree.fromstring(part.blob)
                except etree.XMLSyntaxError:
                    continue
                self._dirty_parts[part] = root

            label = name.rsplit("/", 1)[-1].removesuffix(".xml")
            for idx, node in enumerate(root.iter(A_T)):
                if not (node.text or "").strip():
                    continue
                holder = _XmlText(node)
                out.append(
                    TextSegment(
                        text=holder.text,
                        locator=f"pptx:smartart[{label}].t[{idx}]",
                        write=holder.apply,
                    )
                )
        return out

    # ------------------------------------------------------------------
    def scrub_metadata(self) -> list[str]:
        actions: list[str] = []
        cp = self.prs.core_properties
        for field in ("author", "last_modified_by", "title", "subject",
                      "comments", "keywords", "category"):
            if getattr(cp, field, None):
                setattr(cp, field, "")
                actions.append(f"清除 core_properties.{field}")
        return actions

    def save(self, path: Path) -> None:
        for part, root in self._dirty_parts.items():
            part._blob = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8", standalone=True
            )
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.prs.save(str(path))
