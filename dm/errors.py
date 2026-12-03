"""將處理失敗嘅 exception 轉做人睇得明嘅原因（CLI 同 GUI 共用）。"""

from __future__ import annotations

import zipfile

UNREADABLE = "檔案有密碼保護或已損壞"


def failure_reason(exc: Exception) -> str:
    """Office 檔開唔到（加密檔其實唔係 zip）就講人話。"""
    unreadable: tuple = (zipfile.BadZipFile, KeyError)
    try:
        from docx.opc.exceptions import PackageNotFoundError as DocxMissing
        from openpyxl.utils.exceptions import InvalidFileException
        from pptx.exc import PackageNotFoundError as PptxMissing

        unreadable += (DocxMissing, PptxMissing, InvalidFileException)
    except ImportError:  # pragma: no cover - 冇裝 Office 套件
        pass
    if isinstance(exc, unreadable):
        return UNREADABLE
    return f"{type(exc).__name__}: {exc}".replace("\n", " ")[:300]
