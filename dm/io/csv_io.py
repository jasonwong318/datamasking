"""CSV handler。逐個欄位處理，保留原有分隔符同引號風格。"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from dm.io.base import TextSegment, apply_replacements


class CsvHandler:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        raw = self.path.read_text(encoding="utf-8-sig")
        try:
            self.dialect = csv.Sniffer().sniff(raw[:4096])
        except csv.Error:
            self.dialect = csv.excel
        self.rows: list[list[str]] = list(csv.reader(io.StringIO(raw), self.dialect))

    def segments(self) -> list[TextSegment]:
        segments: list[TextSegment] = []
        for r, row in enumerate(self.rows):
            for c, value in enumerate(row):
                if not value.strip():
                    continue
                segments.append(
                    TextSegment(
                        text=value,
                        locator=f"csv:r{r + 1}c{c + 1}",
                        write=self._writer(r, c),
                    )
                )
        return segments

    def _writer(self, r: int, c: int):
        def _write(replacements):
            self.rows[r][c] = apply_replacements(self.rows[r][c], replacements)

        return _write

    def scrub_metadata(self) -> list[str]:
        return []  # CSV 冇 metadata

    def save(self, path: Path) -> None:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8-sig", newline="") as fh:
            csv.writer(fh, self.dialect).writerows(self.rows)
