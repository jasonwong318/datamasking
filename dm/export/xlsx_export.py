"""xlsx → 乾淨 xlsx（AI 版本）。

用一個**全新**嘅 openpyxl 工作簿，淨係寫返值：字串（脫敏後）、數字、日期、
布林，加合併範圍、欄寬、數字格式、行列隱藏旗。公式只留快取值；圖片、
圖表、樞紐分析、資料驗證、超連結、defined names、頁首頁尾全部唔輸出，
只計數。新工作簿入面只會有 :attr:`CleanXlsxHandler.allowed_parts` 列出嘅 part。
"""

from __future__ import annotations

import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

import openpyxl
from lxml import etree
from openpyxl.comments import Comment

from dm.export.model import (
    DROP_CHART,
    DROP_COMMENTS,
    DROP_DATA_VALIDATION,
    DROP_DEFINED_NAME,
    DROP_FORMULA_NO_CACHE,
    DROP_HIDDEN_SHEET,
    DROP_HYPERLINK,
    DROP_IMAGE,
    DROP_NUMBER_FORMAT,
    DROP_PIVOT,
    DROP_TEXT_SHAPE,
    NOTE_HIDDEN_ROWCOL,
    ExportOptions,
    Field,
)
from dm.io.base import TextSegment, apply_replacements

SENSITIVE_HEADER_RE = re.compile(
    r"電話|手機|手机|傳真|传真|Tel|Phone|Mobile|Fax|身份證|身份证|身分證|HKID|ID ?No"
    r"|帳號|账号|帳戶|账户|戶口|Account|A/C|工號|工号|員工編號|员工编号|Staff ?No"
    r"|聯絡方式|联系方式|聯繫方式|Contact|WhatsApp|微信|WeChat",
    re.IGNORECASE,
)

_SHEET_BAD = re.compile(r"[\[\]:*?/\\]")
_HEADER_ROWS = 30   # 底稿表頭上面成日有幾行標題


def safe_sheet_title(name: str, used: set, index: int) -> str:
    """Excel 工作表名：換走 ``[]:*?/\\``、截 31 字元、撞名（唔分大小寫）加 `` (2)``。"""
    base = _SHEET_BAD.sub("_", name).strip().strip("'")[:31].strip() or f"Sheet{index}"
    title = base
    k = 2
    while title.lower() in used:
        suffix = f" ({k})"
        title = base[: 31 - len(suffix)] + suffix
        k += 1
    used.add(title.lower())
    return title


# ---- 數字格式白名單 -----------------------------------------------------
# 格式碼入面可以藏字（``0 \陳\大\文``、``[$鴻運]``、``"經手人…"``），
# 會跟住個檔去 AI。只放行純格式符號同少量單位字；其餘改用一般格式並計數。
_SAFE_LITERAL_CHARS = r"\s0-9\-+/():,.%$¥€£年月日時时分秒元萬万千百億亿個个天週周星期上下午"
_CURRENCY = r"(?:HK\$|US\$|NT\$|S\$|A\$|C\$|RMB|CNY|HKD|USD|EUR|GBP|JPY|MOP|[$¥€£￥])"
_FMT_BRACKET = re.compile(
    r"\[(?:"
    r"\$" + _CURRENCY + r"?(?:-[0-9A-Fa-f]+|-[a-z]{2}(?:-[A-Za-z]{2,4})*|-x-sys(?:date|time))?"
    r"|Red|Black|Blue|Cyan|Green|Magenta|White|Yellow|Color\d{1,2}"
    r"|[<>=]{1,2}-?\d+(?:\.\d+)?"
    r"|h+|m+|s+|DBNum\d"
    r")\]",
    re.IGNORECASE,
)
_FMT_QUOTED = re.compile(r'"([^"]*)"')
_FMT_ESCAPED = re.compile(r"[\\!_*](.)")
_SAFE_LITERAL = re.compile(rf"(?:{_CURRENCY}|[{_SAFE_LITERAL_CHARS}])*")
_FMT_REST = re.compile(r"[0#?.,%Ee+\-/:;()@ $¥€£yYmMdDhHsSaApPgGbB]*")


def is_safe_number_format(fmt: str) -> bool:
    """數字格式淨係得格式符號、貨幣同單位字（年月日、元、HK$ 等）就安全。"""
    rest = re.sub("General", "", fmt, flags=re.IGNORECASE)
    rest = _FMT_BRACKET.sub("", rest)
    for m in _FMT_QUOTED.finditer(rest):
        if not _SAFE_LITERAL.fullmatch(m.group(1)):
            return False
    rest = _FMT_QUOTED.sub("", rest)
    for m in _FMT_ESCAPED.finditer(rest):
        if not _SAFE_LITERAL.fullmatch(m.group(1)):
            return False
    rest = _FMT_ESCAPED.sub("", rest)
    return bool(_FMT_REST.fullmatch(rest))


def _is_int_like(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and value.is_integer()


def count_unsupported(ws) -> Counter:
    """計一張工作表入面唔會輸出嘅嘢：資料驗證、樞紐分析、圖表、圖片、超連結。"""
    out: Counter = Counter()
    dv = getattr(getattr(ws, "data_validations", None), "dataValidation", None) or []
    if dv:
        out[DROP_DATA_VALIDATION] += len(dv)
    for attr, label in (("_pivots", DROP_PIVOT), ("_charts", DROP_CHART), ("_images", DROP_IMAGE)):
        items = getattr(ws, attr, None) or []
        if items:
            out[label] += len(items)
    links = sum(1 for row in ws.iter_rows() for cell in row if getattr(cell, "hyperlink", None))
    if links:
        out[DROP_HYPERLINK] += links
    return out


_XDR = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
_A_T = "{http://schemas.openxmlformats.org/drawingml/2006/main}t"
_DRAWING_PART = re.compile(r"xl/drawings/drawing\d+\.xml")


def count_text_shapes(path: Path) -> int:
    """openpyxl 讀檔時會靜靜丟走文字方塊／圖形——直接睇 zip 數有字嗰啲。"""
    total = 0
    try:
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if not _DRAWING_PART.fullmatch(name):
                    continue
                root = etree.fromstring(zf.read(name))
                for sp in root.iter(_XDR + "sp"):
                    if any((t.text or "").strip() for t in sp.iter(_A_T)):
                        total += 1
    except (zipfile.BadZipFile, etree.XMLSyntaxError):
        return total
    return total


def _hidden_rowcol(ws) -> int:
    rows = sum(1 for dim in ws.row_dimensions.values() if dim.hidden)
    cols = 0
    for dim in ws.column_dimensions.values():
        if dim.hidden:
            lo, hi = dim.min or 0, dim.max or 0
            cols += (hi - lo + 1) if lo and hi and hi >= lo else 1
    return rows + cols


@dataclass
class _NumberField:
    """敏感欄入面嘅數字：遮完冇變就寫返原本數字。"""

    field: Field
    original: Union[int, float]


@dataclass
class _CommentFields:
    author: Optional[Field]   # 註解開頭嘅「作者:」前綴
    body: Field


CellValue = Union[None, Field, _NumberField, object]


@dataclass
class _SheetPlan:
    name: Field
    state: str
    cells: Dict[Tuple[int, int], CellValue] = field(default_factory=dict)
    formats: Dict[Tuple[int, int], str] = field(default_factory=dict)
    comments: Dict[Tuple[int, int], _CommentFields] = field(default_factory=dict)
    merged: List[str] = field(default_factory=list)
    columns: List[Tuple[str, Optional[int], Optional[int], Optional[float], bool]] = field(default_factory=list)
    rows: List[Tuple[int, Optional[float], bool]] = field(default_factory=list)


def _segment(f: Field) -> TextSegment:
    def _write(replacements: list[tuple[int, int, str]]) -> None:
        f.text = apply_replacements(f.text, replacements)

    return TextSegment(text=f.text, locator=f.locator, write=_write, force_entity=f.force_entity)


def _noop(_replacements) -> None:
    return None


class CleanXlsxHandler:
    """將 xlsx／xlsm 重建做淨係有值嘅 xlsx。"""

    output_suffix = ".xlsx"
    allowed_parts = tuple(
        re.compile(p)
        for p in (
            r"\[Content_Types\]\.xml",
            r"_rels/\.rels",
            r"docProps/(app|core)\.xml",
            r"xl/workbook\.xml",
            r"xl/_rels/workbook\.xml\.rels",
            r"xl/styles\.xml",
            r"xl/theme/theme\d+\.xml",
            r"xl/sharedStrings\.xml",
            r"xl/worksheets/sheet\d+\.xml",
            r"xl/worksheets/_rels/sheet\d+\.xml\.rels",
            r"xl/comments/comment\d+\.xml",
            r"xl/drawings/commentsDrawing\d+\.vml",
        )
    )

    def __init__(self, path: Path, options: ExportOptions) -> None:
        self.path = Path(path)
        self.options = options
        self.dropped: Counter = Counter()
        values = openpyxl.load_workbook(str(self.path), data_only=True)
        formulas = openpyxl.load_workbook(str(self.path), data_only=False)
        self.sheets: List[_SheetPlan] = []

        names = len(formulas.defined_names) + sum(
            len(getattr(ws, "defined_names", {}) or {}) for ws in formulas.worksheets
        )
        if names:
            self.dropped[DROP_DEFINED_NAME] += names
        shapes = count_text_shapes(self.path)
        if shapes:
            self.dropped[DROP_TEXT_SHAPE] += shapes
        for cs in getattr(formulas, "chartsheets", []):
            self.dropped[DROP_CHART] += max(1, len(getattr(cs, "_charts", []) or []))

        for vws, fws in zip(values.worksheets, formulas.worksheets):
            state = fws.sheet_state or "visible"
            if state != "visible" and not options.include_hidden:
                self.dropped[DROP_HIDDEN_SHEET] += 1
                continue
            self.dropped.update(count_unsupported(fws))
            hidden = _hidden_rowcol(fws)
            if hidden:
                self.dropped[NOTE_HIDDEN_ROWCOL] += hidden
            self.sheets.append(self._plan(vws, fws, state))

    # ------------------------------------------------------------------
    def _sensitive_columns(self, vws) -> set:
        """頭 30 行內，有整數格嘅**正上面最近文字格**似敏感表頭，成欄就當敏感。

        敏感欄嘅數字只係「交俾偵測器睇」，唔係強制遮——誤判嘅代價好細。
        """
        cols = set()
        last_text: Dict[int, str] = {}
        top = vws.min_row
        for row in vws.iter_rows(min_row=top, max_row=top + _HEADER_ROWS - 1):
            for cell in row:
                col, value = cell.column, cell.value
                if isinstance(value, str) and value.strip():
                    last_text[col] = value
                elif _is_int_like(value) and SENSITIVE_HEADER_RE.search(last_text.get(col, "")):
                    cols.add(col)
        return cols

    def _plan(self, vws, fws, state: str) -> _SheetPlan:
        sheet = vws.title
        plan = _SheetPlan(name=Field(sheet, f"xlsx:sheet_name[{sheet}]"), state=state)
        sensitive = self._sensitive_columns(vws)

        for row in vws.iter_rows():
            for cell in row:
                key = (cell.row, cell.column)
                ref = f"{sheet}!{cell.coordinate}"
                fcell = fws.cell(row=cell.row, column=cell.column)
                value = cell.value
                if fcell.data_type == "f" and value is None:
                    self.dropped[DROP_FORMULA_NO_CACHE] += 1
                elif isinstance(value, str):
                    if value:
                        plan.cells[key] = Field(value, f"xlsx:{ref}")
                elif cell.column in sensitive and _is_int_like(value):
                    plan.cells[key] = _NumberField(Field(str(int(value)), f"xlsx:{ref}"), value)
                elif value is not None:
                    plan.cells[key] = value
                fmt = fcell.number_format
                if value is not None and fmt and fmt != "General":
                    if is_safe_number_format(fmt):
                        plan.formats[key] = fmt
                    else:
                        self.dropped[DROP_NUMBER_FORMAT] += 1
                if fcell.comment is not None and (fcell.comment.text or "").strip():
                    if self.options.include_comments:
                        plan.comments[key] = self._comment(fcell.comment, ref)
                    else:
                        self.dropped[DROP_COMMENTS] += 1

        plan.merged = [str(r) for r in fws.merged_cells.ranges]
        for letter, dim in fws.column_dimensions.items():
            if dim.width or dim.hidden:
                plan.columns.append((letter, dim.min, dim.max, dim.width, bool(dim.hidden)))
        for idx, dim in fws.row_dimensions.items():
            if dim.hidden or dim.height:
                plan.rows.append((idx, dim.height, bool(dim.hidden)))
        return plan

    @staticmethod
    def _comment(comment, ref: str) -> _CommentFields:
        text = comment.text or ""
        author = (comment.author or "").strip()
        prefix = f"{author}:"
        if author and text.startswith(prefix):
            return _CommentFields(
                author=Field(author, f"xlsx:{ref}#comment@author", force_entity="PERSON"),
                body=Field(text[len(prefix):], f"xlsx:{ref}#comment"),
            )
        return _CommentFields(author=None, body=Field(text, f"xlsx:{ref}#comment"))

    # ------------------------------------------------------------------
    def segments(self) -> list[TextSegment]:
        segs: list[TextSegment] = []
        for plan in self.sheets:
            fields: List[Field] = [plan.name]
            for value in plan.cells.values():
                if isinstance(value, Field):
                    fields.append(value)
                elif isinstance(value, _NumberField):
                    fields.append(value.field)
            for c in plan.comments.values():
                if c.author is not None:
                    fields.append(c.author)
                fields.append(c.body)
            segs.extend(_segment(f) for f in fields if f.text.strip())
        return segs

    def scrub_metadata(self) -> list[str]:
        return []

    def save(self, path: Path) -> None:
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        used: set = set()
        for i, plan in enumerate(self.sheets, start=1):
            ws = wb.create_sheet(safe_sheet_title(plan.name.text, used, i))
            ws.sheet_state = plan.state
            for (r, c), value in plan.cells.items():
                cell = ws.cell(row=r, column=c)
                if isinstance(value, Field):
                    cell.value = value.text
                    cell.data_type = "s"
                elif isinstance(value, _NumberField):
                    if value.field.text == str(int(value.original)):
                        cell.value = value.original
                    else:
                        cell.value = value.field.text
                        cell.data_type = "s"
                else:
                    cell.value = value
                fmt = plan.formats.get((r, c))
                if fmt and not isinstance(value, Field):
                    cell.number_format = fmt
            for (r, c), cm in plan.comments.items():
                text = f"{cm.author.text}:{cm.body.text}" if cm.author is not None else cm.body.text
                ws.cell(row=r, column=c).comment = Comment(text, "")
            for rng in plan.merged:
                ws.merge_cells(rng)
            for letter, lo, hi, width, hidden in plan.columns:
                dim = ws.column_dimensions[letter]
                if lo and hi:
                    dim.min, dim.max = lo, hi
                if width:
                    dim.width = width
                dim.hidden = hidden
            for idx, height, hidden in plan.rows:
                dim = ws.row_dimensions[idx]
                if height:
                    dim.height = height
                dim.hidden = hidden
        if not wb.worksheets:
            wb.create_sheet("Sheet1")
        if all(ws.sheet_state != "visible" for ws in wb.worksheets):
            wb.worksheets[0].sheet_state = "visible"
        wb.properties.creator = None
        wb.properties.lastModifiedBy = None
        wb.save(str(path))

    # ------------------------------------------------------------------
    @staticmethod
    def readback(path: Path) -> list[TextSegment]:
        wb = openpyxl.load_workbook(str(path), data_only=False)
        segs: list[TextSegment] = []
        for ws in wb.worksheets:
            sheet = ws.title
            segs.append(TextSegment(sheet, f"xlsx:{sheet}", _noop))
            for row in ws.iter_rows():
                for cell in row:
                    ref = f"xlsx:{sheet}!{cell.coordinate}"
                    value = cell.value
                    if isinstance(value, str):
                        segs.append(TextSegment(value, ref, _noop))
                    elif _is_int_like(value):
                        segs.append(TextSegment(str(int(value)), ref, _noop))
                    if cell.comment is not None:
                        segs.append(TextSegment(cell.comment.text or "", f"{ref}#comment", _noop))
        return segs
