"""純文字 handler（.txt / .md）。

Markdown 特別處理：code block 同 inline code 內嘅識別碼唔應該被**誤判**
成敏感實體（例如變數名 ``user_name``、範例參數 ``V1``），所以標記成
protected range。

注意保護範圍嘅語意：protected range **只豁免 NER 嘅猜測，唔豁免公司字典**。
寫喺 ``` 入面嘅真實姓名一樣會隨文件送去雲端 AI，一樣係洩漏，所以照遮。
"""

from __future__ import annotations

import re
from pathlib import Path

from dm.io.base import TextSegment, apply_replacements

# ``` 或 ~~~ 圍住嘅 fenced code block（含語言標籤）
_FENCE = re.compile(r"^([ \t]*)(`{3,}|~{3,})[^\n]*\n.*?^\1\2[ \t]*$", re.M | re.S)
# `inline code`
_INLINE = re.compile(r"`[^`\n]+`")
# 縮排 4 空格嘅 code block（行首）
_INDENTED = re.compile(r"^(?: {4}|\t)[^\n]*$", re.M)


def markdown_protected_ranges(text: str) -> list[tuple[int, int]]:
    """搵出 Markdown 入面唔應該掃描嘅範圍。"""
    ranges: list[tuple[int, int]] = []
    for pattern in (_FENCE, _INLINE, _INDENTED):
        ranges.extend((m.start(), m.end()) for m in pattern.finditer(text))
    return _merge(ranges)


def _merge(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not ranges:
        return []
    ranges = sorted(ranges)
    merged = [ranges[0]]
    for start, end in ranges[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


class TextHandler:
    """.txt / .md 讀寫。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.is_markdown = self.path.suffix.lower() in {".md", ".markdown"}
        self.content = self.path.read_text(encoding="utf-8")

    def segments(self) -> list[TextSegment]:
        def _write(replacements: list[tuple[int, int, str]]) -> None:
            self.content = apply_replacements(self.content, replacements)

        protected = (
            markdown_protected_ranges(self.content) if self.is_markdown else []
        )
        return [
            TextSegment(
                text=self.content,
                locator=f"{self.path.suffix.lstrip('.')}:body",
                write=_write,
                protected_ranges=protected,
            )
        ]

    def save(self, path: Path) -> None:
        Path(path).write_text(self.content, encoding="utf-8")

    def scrub_metadata(self) -> list[str]:
        return []  # 純文字檔冇 metadata
