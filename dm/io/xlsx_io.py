"""Excel (.xlsx / .xlsm) handler。

易漏位置（每漏一個都係一條洩漏路徑）
------------------------------------
* 儲存格值 —— 最明顯嗰個
* **工作表名稱** —— 好多時直接叫「陳大文底稿」「鴻運電子對數」
* **儲存格註解／備註** —— 審計員嘅內部評語，經常寫住真名
* **defined names（已定義名稱）**
* **頁首／頁尾**
* **超連結**（URL 同顯示文字都可能含姓名／公司名）

公式嘅特別處理
--------------
改動公式 cell 會直接爆咗條公式（``=VLOOKUP(A1,供應商!B:C,2,0)`` 入面
嘅工作表名一改，公式即刻 ``#REF!``）。所以公式 cell **只讀不改**，
但會列入警告，等你自己決定點處理。
"""

from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter

from dm.io.base import TextSegment, apply_replacements


class XlsxHandler:
    """Excel 讀寫。以 ``data_only=False`` 開啟，保留公式。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.wb = openpyxl.load_workbook(str(self.path), data_only=False)
        self.formula_cells: list[str] = []

    # ------------------------------------------------------------------
    def segments(self) -> list[TextSegment]:
        segments: list[TextSegment] = []
        # 工作表改名要等全部掃完先做，唔可以邊行邊改（會搞亂 iteration）
        self._sheet_renames: dict[str, str] = {}

        for ws in self.wb.worksheets:
            sheet = ws.title

            # 1) 工作表名稱
            segments.append(
                TextSegment(
                    text=sheet,
                    locator=f"xlsx:sheet_name[{sheet}]",
                    write=self._sheet_rename_writer(sheet),
                )
            )

            # 2) 儲存格值 + 註解
            for row in ws.iter_rows():
                for cell in row:
                    ref = f"{sheet}!{get_column_letter(cell.column)}{cell.row}"

                    if isinstance(cell.value, str) and cell.value.strip():
                        if cell.data_type == "f" or cell.value.startswith("="):
                            # 公式唔郁，但記低等你覆核
                            self.formula_cells.append(ref)
                        else:
                            segments.append(
                                TextSegment(
                                    text=cell.value,
                                    locator=f"xlsx:{ref}",
                                    write=self._cell_writer(cell),
                                )
                            )

                    comment = getattr(cell, "comment", None)
                    if comment is not None and (comment.text or "").strip():
                        segments.append(
                            TextSegment(
                                text=comment.text,
                                locator=f"xlsx:{ref}.comment",
                                write=self._comment_writer(cell),
                            )
                        )

                    if cell.hyperlink is not None and cell.hyperlink.target:
                        segments.append(
                            TextSegment(
                                text=cell.hyperlink.target,
                                locator=f"xlsx:{ref}.hyperlink",
                                write=self._hyperlink_writer(cell),
                            )
                        )

            # 3) 頁首／頁尾
            for part, getter in (
                ("header", lambda w: w.oddHeader),
                ("footer", lambda w: w.oddFooter),
            ):
                hf = getter(ws)
                for side in ("left", "center", "right"):
                    holder = getattr(hf, side, None)
                    if holder is None or not (holder.text or "").strip():
                        continue
                    segments.append(
                        TextSegment(
                            text=holder.text,
                            locator=f"xlsx:{sheet}.{part}.{side}",
                            write=self._hf_writer(holder),
                        )
                    )

        # 4) defined names（已定義名稱）
        for name, dn in list(getattr(self.wb, "defined_names", {}).items()):
            if isinstance(name, str) and name.strip():
                segments.append(
                    TextSegment(
                        text=name,
                        locator=f"xlsx:defined_name[{name}]",
                        write=self._defined_name_writer(name, dn),
                    )
                )

        return segments

    # ------------------------------------------------------------------
    # write callbacks
    # ------------------------------------------------------------------
    @staticmethod
    def _cell_writer(cell):
        def _write(replacements):
            cell.value = apply_replacements(cell.value, replacements)

        return _write

    @staticmethod
    def _comment_writer(cell):
        def _write(replacements):
            cell.comment.text = apply_replacements(cell.comment.text, replacements)

        return _write

    @staticmethod
    def _hyperlink_writer(cell):
        def _write(replacements):
            cell.hyperlink.target = apply_replacements(
                cell.hyperlink.target, replacements
            )

        return _write

    @staticmethod
    def _hf_writer(holder):
        def _write(replacements):
            holder.text = apply_replacements(holder.text, replacements)

        return _write

    def _sheet_rename_writer(self, original: str):
        def _write(replacements):
            self._sheet_renames[original] = apply_replacements(original, replacements)

        return _write

    def _defined_name_writer(self, original: str, dn):
        def _write(replacements):
            new = apply_replacements(original, replacements)
            if new == original:
                return
            try:
                del self.wb.defined_names[original]
                dn.name = new
                self.wb.defined_names[new] = dn
            except Exception:
                pass  # 改唔到就唔好搞爛個檔，交俾後掃驗證揪

        return _write

    # ------------------------------------------------------------------
    def scrub_metadata(self) -> list[str]:
        actions: list[str] = []
        props = self.wb.properties
        for field in ("creator", "lastModifiedBy", "title", "subject",
                      "description", "keywords", "category"):
            if getattr(props, field, None):
                setattr(props, field, None)
                actions.append(f"清除 workbook 屬性 {field}")
        return actions

    def save(self, path: Path) -> None:
        # 工作表改名喺最後先做，避免影響掃描期間嘅 iteration
        for original, new in getattr(self, "_sheet_renames", {}).items():
            if new == original:
                continue
            try:
                self.wb[original].title = new[:31]  # Excel 限制 31 字元
            except Exception:
                pass
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.wb.save(str(path))
