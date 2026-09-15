"""Word (.docx) handler。

點解直接操作 XML 而唔用 python-docx 嘅物件模型
------------------------------------------------
python-docx 嘅 ``document.paragraphs`` / ``document.tables`` **覆蓋唔到**
好多實際會藏住敏感資料嘅位置：文字框（``w:txbxContent``）、批註
（comments.xml）、註腳／尾註、修訂記錄入面已刪除嘅文字（``w:delText``）。

呢個 handler 改為喺 XML 層掃描**所有** WordprocessingML part 入面嘅
``w:p`` 元素。咁樣一個機制就同時涵蓋：正文段落、（巢狀）表格儲存格、
頁眉頁腳、註腳尾註、批註、文字框、超連結顯示文字。

run 剪接（最難嗰部分）
----------------------
Word 將一個段落嘅文字拆散喺多個 ``w:r`` run 入面，格式邊界會喺中文詞
中間任意切開（例如「陳大文」可能係 ``陳``＋``大文`` 兩個 run，因為中間
有拼寫檢查標記）。天真做法係將整段新文字塞入第一個 run、清空其餘——
咁會摧毀粗體、顏色、字型。

正確做法：建立 run 嘅字元 offset 對照表，逐個 run 精準剪接，
``w:rPr``（格式屬性）原封不動。跨越多個 run 嘅替換，將代號放入第一個
run，其餘 run 只刪走被覆蓋嘅部分。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from lxml import etree

from dm.io.base import TextSegment

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

# 需要掃描嘅 part（呢度每漏一個，就係一條洩漏路徑）
_PART_PATTERNS = (
    re.compile(r"^/word/document\d*\.xml$"),
    re.compile(r"^/word/header\d*\.xml$"),
    re.compile(r"^/word/footer\d*\.xml$"),
    re.compile(r"^/word/footnotes\.xml$"),
    re.compile(r"^/word/endnotes\.xml$"),
    re.compile(r"^/word/comments\.xml$"),
)

# 藏住人名嘅 XML **屬性**（唔係文字節點）。
#
# 實測發現：批註嘅 w:author 會原原本本寫住審計員／被審單位嘅真名，
# 修訂記錄嘅 w:ins/w:del 亦一樣。只掃 w:t 文字節點嘅話，
# 文件內容遮到乾乾淨淨，但 XML 屬性仍然大字寫住個名。
_AUTHOR_ATTRS = {
    f"{W}comment": (f"{W}author", f"{W}initials"),
    f"{W}ins": (f"{W}author",),
    f"{W}del": (f"{W}author",),
    f"{W}moveFrom": (f"{W}author",),
    f"{W}moveTo": (f"{W}author",),
}

# 段落文字流入面嘅「分隔元素」：佔一個字元位但唔可以寫入
_SEPARATORS = {
    f"{W}tab": "\t",
    f"{W}br": "\n",
    f"{W}cr": "\n",
    f"{W}noBreakHyphen": "-",
}


@dataclass
class _Piece:
    """段落文字流入面一小段（一個 ``w:t`` 或者一個分隔元素）。"""

    node: etree._Element
    text: str
    start: int
    end: int
    writable: bool


class _XmlParagraph:
    """包住一個 ``w:p``（或者一個 ``w:delText``），提供 text + 區間剪接。"""

    def __init__(self, elem: etree._Element, locator: str, single_node: bool = False) -> None:
        self.elem = elem
        self.locator = locator
        self.pieces: list[_Piece] = []
        pos = 0
        nodes = [(elem, elem.text or "", True)] if single_node else _collect_nodes(elem)
        for node, text, writable in nodes:
            self.pieces.append(_Piece(node, text, pos, pos + len(text), writable))
            pos += len(text)
        self.text = "".join(p.text for p in self.pieces)

    # ------------------------------------------------------------------
    def apply(self, replacements: list[tuple[int, int, str]]) -> None:
        """逐個 run 剪接，保留每個 run 嘅 ``w:rPr``。"""
        if not replacements:
            return
        # 由後向前，令未處理嘅 offset 保持有效
        pending: dict[etree._Element, str] = {p.node: p.text for p in self.pieces}

        for start, end, new in sorted(replacements, key=lambda r: r[0], reverse=True):
            affected = [p for p in self.pieces if p.start < end and start < p.end]
            writable = [p for p in affected if p.writable]
            if not writable:
                # 替換完全落喺分隔元素（tab/換行）上——實務上唔會發生，
                # 保守起見唔郁，等後掃驗證揪出嚟。
                continue

            placed = False
            for piece in affected:
                if not piece.writable:
                    continue  # 分隔元素保持原狀
                current = pending[piece.node]
                local_start = max(start, piece.start) - piece.start
                local_end = min(end, piece.end) - piece.start
                if not placed:
                    pending[piece.node] = (
                        current[:local_start] + new + current[local_end:]
                    )
                    placed = True
                else:
                    pending[piece.node] = current[:local_start] + current[local_end:]

        for node, text in pending.items():
            _set_text(node, text)


def _collect_nodes(
    elem: etree._Element,
) -> list[tuple[etree._Element, str, bool]]:
    """按文件順序收集段落內嘅文字節點。

    * 只取 ``w:t``（可寫）同分隔元素（唔可寫）
    * **唔會**遞迴入巢狀 ``w:p``（例如文字框內嘅段落）——嗰啲會獨立處理
    * **唔會**取 ``w:instrText``（欄位指令碼，唔係文件內容）
    * **唔會**取 ``w:delText``（修訂記錄已刪文字）——獨立成段處理，
      避免同可見文字交錯造成 NER 亂咗
    """
    out: list[tuple[etree._Element, str, bool]] = []

    def walk(node: etree._Element) -> None:
        for child in node:
            tag = child.tag
            if tag == f"{W}p":
                continue  # 巢狀段落獨立處理
            if tag == f"{W}t":
                out.append((child, child.text or "", True))
            elif tag in _SEPARATORS:
                out.append((child, _SEPARATORS[tag], False))
            elif tag in (f"{W}instrText", f"{W}delText"):
                continue
            else:
                walk(child)

    walk(elem)
    return out


def _set_text(node: etree._Element, text: str) -> None:
    node.text = text
    # 有頭尾空白就要明確保留，否則 Word 會食咗佢
    if text != text.strip():
        node.set(XML_SPACE, "preserve")


class _AttrValue:
    """包住一個 XML 屬性，令佢可以當成普通 TextSegment 咁處理。"""

    def __init__(self, elem: etree._Element, attr: str) -> None:
        self.elem = elem
        self.attr = attr
        self.text = elem.get(attr) or ""

    def apply(self, replacements: list[tuple[int, int, str]]) -> None:
        if not replacements:
            return
        result = self.text
        for start, end, new in sorted(replacements, key=lambda r: r[0], reverse=True):
            result = result[:start] + new + result[end:]
        self.elem.set(self.attr, result)
        self.text = result


class DocxHandler:
    """Word 文件讀寫，保留完整格式。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.doc = Document(str(self.path))
        self._paragraphs: list[_XmlParagraph] = []
        self._dirty_parts: dict[object, etree._Element] = {}

    # ------------------------------------------------------------------
    def segments(self) -> list[TextSegment]:
        self._paragraphs = []
        segments: list[TextSegment] = []

        for part, root, label in self._iter_parts():
            # 1) 所有 w:p（正文、表格、文字框、頁眉頁腳、註腳、批註）
            for idx, p_elem in enumerate(root.iter(f"{W}p")):
                para = _XmlParagraph(p_elem, f"docx:{label}.p[{idx}]")
                if not para.text.strip():
                    continue
                self._paragraphs.append(para)
                segments.append(
                    TextSegment(text=para.text, locator=para.locator, write=para.apply)
                )

            # 2) 藏喺 XML 屬性入面嘅人名（批註作者、修訂記錄作者）
            for tag, attrs in _AUTHOR_ATTRS.items():
                for idx, elem in enumerate(root.iter(tag)):
                    for attr in attrs:
                        value = elem.get(attr)
                        if not value or not value.strip():
                            continue
                        holder = _AttrValue(elem, attr)
                        short = attr.rsplit("}", 1)[-1]
                        local = tag.rsplit("}", 1)[-1]
                        segments.append(
                            TextSegment(
                                text=holder.text,
                                locator=f"docx:{label}.{local}[{idx}]@{short}",
                                write=holder.apply,
                            )
                        )

            # 3) 修訂記錄入面已刪除嘅文字——視覺上睇唔到但仍然存喺檔案入面，
            #    係內部審計文件嘅經典洩漏點
            for idx, del_elem in enumerate(root.iter(f"{W}delText")):
                if not (del_elem.text or "").strip():
                    continue
                para = _XmlParagraph(
                    del_elem, f"docx:{label}.delText[{idx}]", single_node=True
                )
                self._paragraphs.append(para)
                segments.append(
                    TextSegment(text=para.text, locator=para.locator, write=para.apply)
                )

        return segments

    # ------------------------------------------------------------------
    def _iter_parts(self):
        """回傳 (part, lxml root, 標籤) — 涵蓋所有帶文字嘅 WordprocessingML part。"""
        for part in self.doc.part.package.iter_parts():
            name = str(part.partname)
            if not any(p.match(name) for p in _PART_PATTERNS):
                continue
            label = name.rsplit("/", 1)[-1].removesuffix(".xml")

            element = getattr(part, "element", None)
            if element is not None:
                # python-docx 有模型嘅 part：改咗 element，save 時自動序列化
                yield part, element, label
            else:
                # python-docx 冇模型嘅 part（footnotes / comments）：
                # 自己 parse blob，改完寫返 _blob
                try:
                    root = etree.fromstring(part.blob)
                except etree.XMLSyntaxError:
                    continue
                self._dirty_parts[part] = root
                yield part, root, label

    # ------------------------------------------------------------------
    def scrub_metadata(self) -> list[str]:
        """清走 docx 嘅 core properties。

        ``作者``／``最後修改者``／``公司`` 係最經典嘅洩漏點——
        文件內容遮得乾乾淨淨，但 metadata 寫住審計員同被審單位嘅真名。
        """
        actions: list[str] = []
        cp = self.doc.core_properties
        for field in ("author", "last_modified_by", "category", "comments",
                      "keywords", "subject", "title", "identifier"):
            value = getattr(cp, field, None)
            if value:
                setattr(cp, field, "")
                actions.append(f"清除 core_properties.{field}（原值已移除）")
        # app.xml 嘅 Company / Manager 唔喺 python-docx 模型入面，直接改 XML
        actions.extend(self._scrub_app_properties())
        return actions

    def _scrub_app_properties(self) -> list[str]:
        actions: list[str] = []
        for part in self.doc.part.package.iter_parts():
            if str(part.partname) != "/docProps/app.xml":
                continue
            try:
                root = etree.fromstring(part.blob)
            except etree.XMLSyntaxError:
                return actions
            changed = False
            for tag in ("Company", "Manager"):
                for node in root.iter():
                    if etree.QName(node).localname == tag and (node.text or "").strip():
                        node.text = ""
                        changed = True
                        actions.append(f"清除 app.xml 嘅 {tag}")
            if changed:
                self._dirty_parts[part] = root
        return actions

    # ------------------------------------------------------------------
    def save(self, path: Path) -> None:
        # 將自己 parse 過嘅 part 寫返去
        for part, root in self._dirty_parts.items():
            part._blob = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8", standalone=True
            )
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(str(path))
