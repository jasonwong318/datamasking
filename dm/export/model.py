"""AI 版本嘅文件模型。

抽取器將 docx / pptx 轉成一串有序 Block；每個帶文字嘅欄位係一個
:class:`Field`，會變成一個 :class:`~dm.io.base.TextSegment` 交俾 ``Masker``
遮蔽，遮完再由渲染器寫出去。輸出檔入面只會有呢度列出嘅內容（白名單）。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Union

from dm.io.base import TextSegment, apply_replacements

# ---------------------------------------------------------------------------
# 「冇輸出俾 AI」報告嘅標籤（固定文字，報告同 GUI 都用）
# ---------------------------------------------------------------------------
DROP_IMAGE = "圖片"
DROP_CHART = "圖表"
DROP_SMARTART = "SmartArt"
DROP_EMBEDDED = "內嵌物件"
DROP_MEDIA = "影音"
DROP_HIDDEN_TEXT = "隱藏文字（段）"
DROP_HIDDEN_SLIDE = "隱藏投影片"
DROP_HIDDEN_SHEET = "隱藏工作表"
DROP_DELETED_REVISION = "已刪修訂"
DROP_COMMENTS = "批註（--no-comments）"
DROP_PPTX_COMMENT = "PPT 批註"
DROP_FORMULA_NO_CACHE = "冇快取值嘅公式格"
DROP_NUMBERING_FALLBACK = "唔支援嘅編號格式（已退回 1, 2, 3）"
DROP_DATA_VALIDATION = "資料驗證清單"
DROP_PIVOT = "樞紐分析表"
DROP_HYPERLINK = "超連結網址"
DROP_DEFINED_NAME = "已定義名稱"
DROP_TEXT_SHAPE = "有文字嘅圖形／文字方塊"
DROP_NUMBER_FORMAT = "含文字嘅數字格式（已改用一般格式）"
NOTE_HIDDEN_ROWCOL = "隱藏行／列（已照輸出）"


@dataclass(frozen=True)
class ExportOptions:
    include_hidden: bool = False
    include_comments: bool = True


@dataclass
class Field:
    """一個要遮蔽嘅文字欄位。"""

    text: str
    locator: str
    force_entity: Optional[str] = None


@dataclass
class Heading:
    level: int
    text: Field
    prefix: str = ""


@dataclass
class Paragraph:
    text: Field
    prefix: str = ""


@dataclass
class Table:
    rows: List[List[Optional[Field]]]


@dataclass
class Quote:
    label: str
    text: Field


@dataclass
class Placeholder:
    """固定文字（例如「[圖片 1 已移除]」），唔經遮蔽。"""

    text: str


@dataclass
class Note:
    label: str
    text: Field
    author: Optional[Field] = None


Block = Union[Heading, Paragraph, Table, Quote, Placeholder, Note]


@dataclass
class BlockDocument:
    body: List[Block] = field(default_factory=list)
    appendix: List[Tuple[str, List[Block]]] = field(default_factory=list)
    dropped: Counter = field(default_factory=Counter)

    def fields(self) -> list[Field]:
        """文件次序：正文先、附錄後；Note 嘅 author 行先過 text。"""
        out: list[Field] = []
        blocks: list[Block] = list(self.body)
        for _title, section in self.appendix:
            blocks.extend(section)
        for block in blocks:
            out.extend(_block_fields(block))
        return out

    def segments(self) -> list[TextSegment]:
        return [
            TextSegment(
                text=f.text,
                locator=f.locator,
                write=_writer(f),
                force_entity=f.force_entity,
            )
            for f in self.fields()
            if f.text.strip()
        ]


def _block_fields(block: Block) -> list[Field]:
    if isinstance(block, (Heading, Paragraph, Quote)):
        return [block.text]
    if isinstance(block, Note):
        return ([block.author] if block.author is not None else []) + [block.text]
    if isinstance(block, Table):
        return [cell for row in block.rows for cell in row if cell is not None]
    return []


def _writer(f: Field):
    def _write(replacements: list[tuple[int, int, str]]) -> None:
        f.text = apply_replacements(f.text, replacements)

    return _write
