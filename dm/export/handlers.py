"""AI 版本 handler：實作同 ``dm.io.base.DocumentHandler`` 一樣嘅介面。"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Optional

from dm.export.markdown import render_markdown
from dm.export.model import BlockDocument, ExportOptions
from dm.io.base import TextSegment


class MarkdownExportHandler:
    """docx / pptx（之後仲有 pdf）→ 脫敏 Markdown。"""

    output_suffix = ".md"
    allowed_parts = None

    def __init__(self, doc: BlockDocument) -> None:
        self.doc = doc

    @property
    def dropped(self) -> Counter:
        return self.doc.dropped

    def segments(self) -> list[TextSegment]:
        return self.doc.segments()

    def scrub_metadata(self) -> list[str]:
        return []  # 全新檔案，冇繼承任何 metadata

    def save(self, path: Path) -> None:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_markdown(self.doc), encoding="utf-8")

    @staticmethod
    def readback(path: Path) -> list[TextSegment]:
        """後掃驗證用：成份檔一段，**唔套用** code block 保護——
        內容係我哋自己生成，冇「程式碼範例」呢回事。"""
        text = Path(path).read_text(encoding="utf-8")
        return [TextSegment(text=text, locator="md:body", write=lambda _r: None)]


def get_export_handler(path: Path, options: ExportOptions):
    """AI 版本支援嘅格式回傳 handler；其他格式回傳 ``None``（沿用原有 handler）。"""
    suffix = Path(path).suffix.lower()
    if suffix == ".docx":
        from dm.export.docx_extract import extract_docx

        return MarkdownExportHandler(extract_docx(Path(path), options))
    if suffix == ".pptx":
        from dm.export.pptx_extract import extract_pptx

        return MarkdownExportHandler(extract_pptx(Path(path), options))
    if suffix in {".xlsx", ".xlsm"}:
        from dm.export.xlsx_export import CleanXlsxHandler

        return CleanXlsxHandler(Path(path), options)
    return None
