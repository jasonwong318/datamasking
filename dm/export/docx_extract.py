"""docx → :class:`BlockDocument`（AI 版本，白名單抽取）。

只抽讀者睇得到嘅文字：正文段落、表格、文字框、註腳、尾註、批註、頁眉頁腳。
圖片、圖表、SmartArt、內嵌物件變做佔位字；修訂已刪內容、隱藏文字、
欄位指令、超連結 URL、圖片 alt text 一律唔輸出。
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from docx import Document
from lxml import etree

from dm.export.model import (
    DROP_CHART,
    DROP_COMMENTS,
    DROP_DELETED_REVISION,
    DROP_EMBEDDED,
    DROP_HIDDEN_TEXT,
    DROP_IMAGE,
    DROP_NUMBERING_FALLBACK,
    DROP_SMARTART,
    Block,
    BlockDocument,
    ExportOptions,
    Field,
    Heading,
    Note,
    Paragraph,
    Placeholder,
    Quote,
    Table,
)
from dm.export.numbering import NumberingResolver

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PIC = "{http://schemas.openxmlformats.org/drawingml/2006/picture}"
V = "{urn:schemas-microsoft-com:vml}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml."
_HEADING_RE = re.compile(r"^(heading|標題|标题)\s*(\d)$", re.IGNORECASE)
_FALSE = {"0", "false", "off"}

# 佔位字：類別 → (dropped 標籤, 佔位字名)
_GRAPHIC_LABEL = {
    DROP_IMAGE: "圖片",
    DROP_CHART: "圖表",
    DROP_SMARTART: "SmartArt",
    DROP_EMBEDDED: "內嵌物件",
}
# 段落內照遞迴嘅容器（修訂插入、超連結、smartTag、簡單欄位、行內 sdt 等）
_INLINE_CONTAINERS = {
    W + "ins", W + "moveTo", W + "hyperlink", W + "smartTag", W + "fldSimple",
    W + "customXml", W + "dir", W + "bdo", W + "sdtContent",
}
_SKIP_NOTE_TYPES = {"separator", "continuationSeparator", "continuationNotice"}


def _on(elem: Optional[etree._Element]) -> bool:
    """``<w:vanish/>`` 呢類開關：冇 ``w:val`` 或者 val 唔係 false 即係開。"""
    return elem is not None and (elem.get(W + "val") or "true").lower() not in _FALSE


def _has_text(elem: etree._Element) -> bool:
    return any(
        (t.text or "").strip()
        for t in elem.iter(W + "t", W + "delText", W + "instrText")
    )


def _iter_no_txbx(elem: etree._Element):
    """逐個 descendant，但唔入 ``w:txbxContent``（文字框另外處理）。"""
    for child in elem:
        if not isinstance(child.tag, str):
            continue
        yield child
        if child.tag != W + "txbxContent":
            yield from _iter_no_txbx(child)


def _graphic_kinds(drawing: etree._Element) -> List[str]:
    """一個 ``w:drawing``／``w:pict`` 入面有咩圖形（按文件次序）。"""
    kinds: List[str] = []
    for el in _iter_no_txbx(drawing):
        if el.tag == PIC + "pic" or el.tag == V + "imagedata":
            kinds.append(DROP_IMAGE)
        elif el.tag == A + "graphicData":
            uri = el.get("uri") or ""
            if uri.endswith("/chart") or "chartex" in uri:
                kinds.append(DROP_CHART)
            elif uri.endswith("/diagram"):
                kinds.append(DROP_SMARTART)
    return kinds


class _Para:
    """一個段落抽出嚟嘅嘢：文字、文字框、圖形。"""

    def __init__(self) -> None:
        self.parts: List[str] = []
        self.textboxes: List[etree._Element] = []
        self.after: List[Tuple[str, object]] = []   # ("textbox", elem) / ("graphic", kind)
        self.hidden = False

    @property
    def text(self) -> str:
        return "".join(self.parts).strip()


class _Extractor:
    def __init__(self, path: Path, options: ExportOptions) -> None:
        self.options = options
        self.doc = Document(str(path))
        self.dropped: Counter = Counter()
        self.graphic_no: Counter = Counter()
        self.textbox_no = 0
        self.footnote_no: Dict[str, int] = {}
        self.endnote_no: Dict[str, int] = {}
        self.comment_no: Dict[str, int] = {}

        parts = {}
        for part in self.doc.part.package.iter_parts():
            parts.setdefault(part.content_type, []).append(part)
        self._parts = parts
        self.styles = self._load_styles(self._root(_CT + "styles+xml"))
        self.resolver = NumberingResolver(
            self._root(_CT + "numbering+xml"), self._root(_CT + "styles+xml")
        )

    # ------------------------------------------------------------------ parts
    def _roots(self, content_type: str) -> List[etree._Element]:
        out = []
        for part in sorted(self._parts.get(content_type, []), key=lambda p: str(p.partname)):
            out.append(etree.fromstring(part.blob))
        return out

    def _root(self, content_type: str) -> Optional[etree._Element]:
        roots = self._roots(content_type)
        return roots[0] if roots else None

    @staticmethod
    def _load_styles(root: Optional[etree._Element]) -> Dict[str, Tuple[str, Optional[str], Optional[int]]]:
        """styleId → (name, basedOn, outlineLvl)"""
        out: Dict[str, Tuple[str, Optional[str], Optional[int]]] = {}
        if root is None:
            return out
        for st in root.iter(W + "style"):
            if st.get(W + "type") != "paragraph":
                continue
            name = st.find(W + "name")
            based = st.find(W + "basedOn")
            lvl = st.find(f"{W}pPr/{W}outlineLvl")
            try:
                outline = int(lvl.get(W + "val")) if lvl is not None else None
            except (TypeError, ValueError):
                outline = None
            out[st.get(W + "styleId")] = (
                (name.get(W + "val") if name is not None else "") or "",
                based.get(W + "val") if based is not None else None,
                outline,
            )
        return out

    # -------------------------------------------------------------- headings
    def _heading_level(self, p: etree._Element) -> Optional[int]:
        ppr = p.find(W + "pPr")
        style_el = ppr.find(W + "pStyle") if ppr is not None else None
        style_id = style_el.get(W + "val") if style_el is not None else None
        if style_id in self.styles:
            name = self.styles[style_id][0].strip()
            m = _HEADING_RE.match(name)
            if m:
                return max(1, min(int(m.group(2)), 6))
            if name.lower() == "title":
                return 1
        lvl_el = ppr.find(W + "outlineLvl") if ppr is not None else None
        outline: Optional[int] = None
        if lvl_el is not None:
            try:
                outline = int(lvl_el.get(W + "val"))
            except (TypeError, ValueError):
                outline = None
        seen = set()
        while outline is None and style_id and style_id not in seen:
            seen.add(style_id)
            _name, based, outline = self.styles.get(style_id, ("", None, None))
            style_id = based
        if outline is not None and 0 <= outline <= 8:
            return min(outline + 1, 6)
        return None

    # ------------------------------------------------------------ paragraphs
    def _paragraph(self, p: etree._Element) -> _Para:
        para = _Para()
        self._inline(p, para)
        if para.hidden:
            self.dropped[DROP_HIDDEN_TEXT] += 1
        return para

    def _inline(self, node: etree._Element, para: _Para) -> None:
        for child in node:
            tag = child.tag
            if not isinstance(tag, str):
                continue
            if tag == W + "r":
                self._run(child, para)
            elif tag in (W + "del", W + "moveFrom"):
                if _has_text(child):
                    self.dropped[DROP_DELETED_REVISION] += 1
            elif tag == W + "pPr":
                continue
            elif tag == W + "sdt":
                content = child.find(W + "sdtContent")
                if content is not None:
                    self._inline(content, para)
            elif tag == MC + "AlternateContent":
                choice = child.find(MC + "Choice")
                if choice is not None:
                    self._inline(choice, para)
            elif tag in _INLINE_CONTAINERS:
                self._inline(child, para)

    def _run(self, r: etree._Element, para: _Para) -> None:
        rpr = r.find(W + "rPr")
        if rpr is not None and _on(rpr.find(W + "vanish")) and not self.options.include_hidden:
            if _has_text(r) or r.find(f".//{W}txbxContent") is not None:
                para.hidden = True
            return
        self._run_content(r, para)

    def _run_content(self, node: etree._Element, para: _Para) -> None:
        for child in node:
            tag = child.tag
            if not isinstance(tag, str):
                continue
            if tag == W + "t":
                para.parts.append(child.text or "")
            elif tag == W + "tab":
                para.parts.append("\t")
            elif tag in (W + "br", W + "cr"):
                if child.get(W + "type") != "page":
                    para.parts.append("\n")
            elif tag == W + "noBreakHyphen":
                para.parts.append("-")
            elif tag == W + "footnoteReference":
                para.parts.append(f"[^{self._number(self.footnote_no, child)}]")
            elif tag == W + "endnoteReference":
                para.parts.append(f"[^e{self._number(self.endnote_no, child)}]")
            elif tag == W + "commentReference":
                if self.options.include_comments:
                    para.parts.append(f"[批註{self._number(self.comment_no, child)}]")
            elif tag in (W + "drawing", W + "pict"):
                self._drawing(child, para)
            elif tag == W + "object":
                para.after.append(("graphic", DROP_EMBEDDED))
            elif tag == MC + "AlternateContent":
                choice = child.find(MC + "Choice")
                if choice is not None:
                    self._run_content(choice, para)
            elif tag == W + "ruby":
                base = child.find(W + "rubyBase")
                if base is not None:
                    self._inline(base, para)

    @staticmethod
    def _number(table: Dict[str, int], ref: etree._Element) -> int:
        key = ref.get(W + "id") or ""
        if key not in table:
            table[key] = len(table) + 1
        return table[key]

    def _drawing(self, drawing: etree._Element, para: _Para) -> None:
        for kind in _graphic_kinds(drawing):
            para.after.append(("graphic", kind))
        for el in _iter_no_txbx(drawing):
            if el.tag == W + "txbxContent":
                para.after.append(("textbox", el))

    # ---------------------------------------------------------- after-blocks
    def _after_blocks(self, para: _Para, *, placeholders: bool = True) -> List[Block]:
        blocks: List[Block] = []
        for kind, value in para.after:
            if kind == "textbox":
                text, nested = self._container_text(value)
                self.textbox_no += 1
                if text:
                    blocks.append(
                        Quote("[文字框]", Field(text, f"docx:textbox[{self.textbox_no}]"))
                    )
                blocks.extend(nested if placeholders else [])
            else:
                self.dropped[value] += 1
                if placeholders:
                    self.graphic_no[value] += 1
                    label = _GRAPHIC_LABEL[value]
                    blocks.append(Placeholder(f"[{label} {self.graphic_no[value]} 已移除]"))
        return blocks

    def _container_text(self, container: etree._Element) -> Tuple[str, List[Block]]:
        """文字框／註腳／批註等容器：段落用 ``"\\n"`` 連埋；入面嘅圖形另外回傳。"""
        lines: List[str] = []
        extra: List[Block] = []
        for kind, elem in self._blocks_of(container):
            if kind == "p":
                para = self._paragraph(elem)
                label = self.resolver.label_for(elem) if container.tag == W + "txbxContent" else None
                if para.text:
                    lines.append(f"{label} {para.text}" if label else para.text)
                extra.extend(self._after_blocks(para))
            else:
                text, nested = self._nested_table_text(elem)
                if text:
                    lines.append(text)
                extra.extend(nested)
        return "\n".join(lines), extra

    # ----------------------------------------------------------------- blocks
    def _blocks_of(self, container: etree._Element):
        """容器入面嘅段落／表格（拆開 sdt、customXml、AlternateContent）。"""
        for child in container:
            tag = child.tag
            if tag == W + "p":
                yield "p", child
            elif tag == W + "tbl":
                yield "tbl", child
            elif tag == W + "sdt":
                content = child.find(W + "sdtContent")
                if content is not None:
                    yield from self._blocks_of(content)
            elif tag == W + "customXml":
                yield from self._blocks_of(child)
            elif tag == MC + "AlternateContent":
                choice = child.find(MC + "Choice")
                if choice is not None:
                    yield from self._blocks_of(choice)
            elif tag == W + "altChunk":
                yield "altChunk", child

    def body(self) -> List[Block]:
        out: List[Block] = []
        p_no = 0
        t_no = 0
        body = self.doc.element.body
        for kind, elem in self._blocks_of(body):
            if kind == "p":
                p_no += 1
                out.extend(self._body_paragraph(elem, f"docx:body.p[{p_no}]"))
            elif kind == "tbl":
                t_no += 1
                out.extend(self._table(elem, t_no))
            else:
                self.dropped[DROP_EMBEDDED] += 1
                self.graphic_no[DROP_EMBEDDED] += 1
                out.append(Placeholder(f"[內嵌物件 {self.graphic_no[DROP_EMBEDDED]} 已移除]"))
        return out

    def _body_paragraph(self, p: etree._Element, locator: str) -> List[Block]:
        label = self.resolver.label_for(p)
        para = self._paragraph(p)
        blocks: List[Block] = []
        text = para.text
        if text:
            prefix = f"{label} " if label else ""
            level = self._heading_level(p)
            if level is not None:
                blocks.append(Heading(level, Field(text, locator), prefix=prefix))
            else:
                blocks.append(Paragraph(Field(text, locator), prefix=prefix))
        blocks.extend(self._after_blocks(para))
        return blocks

    # ----------------------------------------------------------------- tables
    @staticmethod
    def _rows(tbl: etree._Element):
        for child in tbl:
            if child.tag == W + "tr":
                yield child
            elif child.tag in (W + "sdt", W + "customXml"):
                inner = child.find(W + "sdtContent") if child.tag == W + "sdt" else child
                if inner is not None:
                    yield from _Extractor._rows(inner)

    @staticmethod
    def _cells(tr: etree._Element):
        for child in tr:
            if child.tag == W + "tc":
                yield child
            elif child.tag in (W + "sdt", W + "customXml"):
                inner = child.find(W + "sdtContent") if child.tag == W + "sdt" else child
                if inner is not None:
                    yield from _Extractor._cells(inner)

    @staticmethod
    def _int_val(parent: Optional[etree._Element], tag: str, default: int) -> int:
        el = parent.find(W + tag) if parent is not None else None
        try:
            return int(el.get(W + "val")) if el is not None else default
        except (TypeError, ValueError):
            return default

    def _row_deleted(self, tr: etree._Element) -> bool:
        trpr = tr.find(W + "trPr")
        if trpr is not None and trpr.find(W + "del") is not None:
            self.dropped[DROP_DELETED_REVISION] += 1
            return True
        return False

    def _table(self, tbl: etree._Element, t_no: int) -> List[Block]:
        rows: List[List[Optional[Field]]] = []
        after: List[Block] = []
        for tr in self._rows(tbl):
            if self._row_deleted(tr):
                continue
            r_i = len(rows)
            trpr = tr.find(W + "trPr")
            row: List[Optional[Field]] = [None] * self._int_val(trpr, "gridBefore", 0)
            for tc in self._cells(tr):
                tcpr = tc.find(W + "tcPr")
                span = max(1, self._int_val(tcpr, "gridSpan", 1))
                vmerge = tcpr.find(W + "vMerge") if tcpr is not None else None
                if vmerge is not None and vmerge.get(W + "val") in (None, "continue"):
                    row.extend([None] * span)
                    continue
                text, extra = self._cell_text(tc)
                after.extend(extra)
                row.append(Field(text, f"docx:body.tbl[{t_no}].r{r_i}c{len(row)}"))
                row.extend([None] * (span - 1))
            rows.append(row)
        if not rows:
            return after
        return [Table(rows)] + after

    def _cell_text(self, tc: etree._Element) -> Tuple[str, List[Block]]:
        lines: List[str] = []
        after: List[Block] = []
        for kind, elem in self._blocks_of(tc):
            if kind == "p":
                label = self.resolver.label_for(elem)
                para = self._paragraph(elem)
                if para.text:
                    lines.append(f"{label} {para.text}" if label else para.text)
                after.extend(self._after_blocks(para))
            elif kind == "tbl":
                text, nested = self._nested_table_text(elem)
                if text:
                    lines.append(text)
                after.extend(nested)
        return "\n".join(lines), after

    def _nested_table_text(self, tbl: etree._Element) -> Tuple[str, List[Block]]:
        lines: List[str] = []
        after: List[Block] = []
        for tr in self._rows(tbl):
            if self._row_deleted(tr):
                continue
            cells: List[str] = []
            for tc in self._cells(tr):
                tcpr = tc.find(W + "tcPr")
                vmerge = tcpr.find(W + "vMerge") if tcpr is not None else None
                if vmerge is not None and vmerge.get(W + "val") in (None, "continue"):
                    continue
                text, extra = self._cell_text(tc)
                after.extend(extra)
                if text:
                    cells.append(text)
            if cells:
                lines.append(" / ".join(cells))
        return "\n".join(lines), after

    # --------------------------------------------------------------- appendix
    def _flat_texts(self, root: etree._Element) -> List[str]:
        """頁眉頁腳：每段（連文字框）一行；表格每行一行；圖形淨係計數。"""
        out: List[str] = []
        for kind, elem in self._blocks_of(root):
            if kind == "p":
                para = self._paragraph(elem)
                if para.text:
                    out.append(para.text)
                for block in self._after_blocks(para, placeholders=False):
                    if isinstance(block, Quote):
                        out.append(block.text.text)
            elif kind == "tbl":
                text, _nested = self._nested_table_text(elem)
                out.extend(line for line in text.split("\n") if line)
        return out

    def headers_footers(self) -> List[Block]:
        roots: List[etree._Element] = []
        seen_parts = set()
        for sect in self.doc.element.body.iter(W + "sectPr"):
            for ref in sect:
                if ref.tag not in (W + "headerReference", W + "footerReference"):
                    continue
                rid = ref.get(R + "id")
                part = self.doc.part.related_parts.get(rid) if rid else None
                if part is None or id(part) in seen_parts:
                    continue
                seen_parts.add(id(part))
                roots.append(etree.fromstring(part.blob))
        blocks: List[Block] = []
        seen_text = set()
        for root in roots:
            for text in self._flat_texts(root):
                if text in seen_text:
                    continue
                seen_text.add(text)
                blocks.append(Paragraph(Field(text, f"docx:header[{len(blocks) + 1}]")))
        return blocks

    def _notes(self, content_type: str, tag: str, numbers: Dict[str, int], fmt: str, kind: str) -> List[Block]:
        root = self._root(content_type)
        if root is None:
            return []
        notes = []
        for note in root.iter(W + tag):
            if note.get(W + "type") in _SKIP_NOTE_TYPES:
                continue
            notes.append(note)
        # 未被引用嘅都照列，排喺有引用嘅後面
        for note in notes:
            key = note.get(W + "id") or ""
            if key not in numbers:
                numbers[key] = len(numbers) + 1
        blocks: List[Block] = []
        for note in sorted(notes, key=lambda n: numbers[n.get(W + "id") or ""]):
            n = numbers[note.get(W + "id") or ""]
            text, _extra = self._container_text(note)
            if not text:
                continue
            blocks.append(Note(fmt.format(n), Field(text, f"docx:{kind}[{n}]")))
        return blocks

    def comments(self) -> List[Block]:
        root = self._root(_CT + "comments+xml")
        if root is None:
            return []
        comments = list(root.iter(W + "comment"))
        if not self.options.include_comments:
            if comments:
                self.dropped[DROP_COMMENTS] += len(comments)
            return []
        for c in comments:
            key = c.get(W + "id") or ""
            if key not in self.comment_no:
                self.comment_no[key] = len(self.comment_no) + 1
        blocks: List[Block] = []
        for c in sorted(comments, key=lambda c: self.comment_no[c.get(W + "id") or ""]):
            n = self.comment_no[c.get(W + "id") or ""]
            text, _extra = self._container_text(c)
            author = (c.get(W + "author") or "").strip()
            blocks.append(
                Note(
                    f"[批註{n}]",
                    Field(text, f"docx:comment[{n}]"),
                    author=Field(author, f"docx:comment[{n}]@author", force_entity="PERSON")
                    if author
                    else None,
                )
            )
        return blocks

    # ------------------------------------------------------------------- run
    def extract(self) -> BlockDocument:
        body = self.body()
        appendix: List[Tuple[str, List[Block]]] = []
        sections = (
            ("頁眉／頁腳", self.headers_footers()),
            ("註腳", self._notes(_CT + "footnotes+xml", "footnote", self.footnote_no, "[^{}]:", "footnote")),
            ("尾註", self._notes(_CT + "endnotes+xml", "endnote", self.endnote_no, "[^e{}]:", "endnote")),
            ("批註", self.comments()),
        )
        for title, blocks in sections:
            if blocks:
                appendix.append((title, blocks))
        if self.resolver.unsupported > 0:
            self.dropped[DROP_NUMBERING_FALLBACK] = self.resolver.unsupported
        return BlockDocument(body=body, appendix=appendix, dropped=self.dropped)


def extract_docx(path: Path, options: ExportOptions) -> BlockDocument:
    """將一份 docx 抽成 AI 版本嘅文件模型。"""
    return _Extractor(Path(path), options).extract()
