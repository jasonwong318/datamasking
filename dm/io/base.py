"""檔案格式抽象層。

整個設計嘅樞紐：每個 handler 統一吐出 :class:`TextSegment` 清單，
pipeline **完全唔需要知道自己處理緊邊種檔案**。
新增一種格式 = 加一個 handler，主流程零改動。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Protocol


@dataclass
class TextSegment:
    """文件入面一段可以獨立處理嘅文字。"""

    text: str
    """純文字內容，餵俾 Presidio Analyzer。"""

    locator: str
    """人類可讀嘅位置，例如 ``docx:table[2].r3.c1.p0``、``xlsx:Sheet1!C14``、
    ``pptx:slide[3].notes``。會寫入 mapping table 嘅「首次出現位置」，
    亦係後掃驗證報告 pinpoint 問題嘅依據。"""

    write: Callable[[list[tuple[int, int, str]]], None]
    """寫回 callback，收到嘅係 ``[(start, end, 新文字), ...]`` 替換區間清單。

    **點解係區間而唔係最終字串**：docx 一個段落嘅文字散落喺多個 ``w:r`` run
    入面（格式邊界會喺中文詞中間任意切開）。handler 必須知道每個替換
    **落喺邊個字元範圍**，先可以逐個 run 精準剪接而唔破壞 ``w:rPr``
    （粗體／顏色／字型）。如果只收到最終字串，就要靠 diff 去猜，好脆弱。

    純文字 handler 直接呼叫 :func:`apply_replacements` 就得。
    """

    protected_ranges: list[tuple[int, int]] = field(default_factory=list)
    """唔可以替換嘅區間（例如 Markdown code block）。落喺呢啲範圍嘅偵測會被丟棄。"""

    force_entity: Optional[str] = None
    """非 None 時，呢段文字**一定**要遮（例如批註作者名）：偵測唔到就成段當呢個
    entity type 遮蔽。見 :func:`dm.engine.analyzer.force_whole_span`。"""

    def is_protected(self, start: int, end: int) -> bool:
        return any(start < pe and ps < end for ps, pe in self.protected_ranges)


def apply_replacements(text: str, replacements: list[tuple[int, int, str]]) -> str:
    """將 ``(start, end, 新文字)`` 套用落一段文字。

    **由後向前**套用，令前面嘅 offset 唔會因為長度改變而失效。
    """
    result = text
    for start, end, new in sorted(replacements, key=lambda r: r[0], reverse=True):
        result = result[:start] + new + result[end:]
    return result


class DocumentHandler(Protocol):
    """所有格式 handler 嘅介面。"""

    def segments(self) -> list[TextSegment]:
        """抽出所有需要掃描嘅文字段落。"""
        ...

    def save(self, path: Path) -> None:
        """將（可能已修改嘅）文件寫出去。"""
        ...

    def scrub_metadata(self) -> list[str]:
        """清除／遮蔽檔案 metadata（作者、公司等）。回傳做過嘅動作描述。"""
        ...


# ---------------------------------------------------------------------------
# Handler 註冊表
# ---------------------------------------------------------------------------

def get_handler(path: str | Path, mode: str = "keep", options=None) -> DocumentHandler:
    """按副檔名揀 handler。

    ``mode="ai"``：docx / pptx / xlsx 用 AI 版本 handler（輸出全新乾淨檔案），
    其他格式沿用原有 handler。``mode="keep"``：原格式就地替換（凍結）。
    """
    p = Path(path)
    suffix = p.suffix.lower()

    if mode == "ai":
        from dm.export.handlers import get_export_handler
        from dm.export.model import ExportOptions

        handler = get_export_handler(p, options or ExportOptions())
        if handler is not None:
            return handler

    if suffix in {".txt", ".md", ".markdown"}:
        from dm.io.text_io import TextHandler

        return TextHandler(p)
    if suffix == ".docx":
        from dm.io.docx_io import DocxHandler

        return DocxHandler(p)
    if suffix in {".xlsx", ".xlsm"}:
        from dm.io.xlsx_io import XlsxHandler

        return XlsxHandler(p)
    if suffix == ".csv":
        from dm.io.csv_io import CsvHandler

        return CsvHandler(p)
    if suffix == ".pptx":
        from dm.io.pptx_io import PptxHandler

        return PptxHandler(p)

    raise ValueError(
        f"唔支援嘅檔案格式：{suffix!r}（支援：{', '.join(sorted(SUPPORTED_SUFFIXES))}）"
    )


SUPPORTED_SUFFIXES = {
    ".txt", ".md", ".markdown", ".docx", ".xlsx", ".xlsm", ".csv", ".pptx",
}
