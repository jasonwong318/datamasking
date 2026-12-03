"""xlsx → 乾淨 xlsx（淨係值）。"""

from __future__ import annotations

import datetime
import re
import shutil
import zipfile
from types import SimpleNamespace

import openpyxl

from dm.export.model import (
    DROP_DATA_VALIDATION,
    DROP_FORMULA_NO_CACHE,
    DROP_HIDDEN_SHEET,
    DROP_HYPERLINK,
    DROP_IMAGE,
    DROP_PIVOT,
    NOTE_HIDDEN_ROWCOL,
)
from dm.export.xlsx_export import (
    SENSITIVE_HEADER_RE,
    CleanXlsxHandler,
    count_unsupported,
    safe_sheet_title,
)
from dm.verify import verify_output
from tests.make_rich_xlsx import build, build_only_hidden


def test_clean_output_values_and_masking(ai_masker, tmp_path):
    r = ai_masker.mask_file(build(tmp_path / "w.xlsx"))
    assert r.ok, r.leaks
    assert r.output.suffix == ".xlsx"
    wb = openpyxl.load_workbook(r.output)
    ws = wb.worksheets[0]
    assert "陳大文" not in ws.title and len(wb.worksheets) == 1   # 隱藏表冇出
    assert ws["B2"].value != 91234567 and "PHONE" in str(ws["B2"].value)  # 電話欄數字被遮
    assert ws["C2"].value == 12345678                              # 金額欄唔郁
    assert ws["D2"].value == "=SUM(C2:C3)" and ws["D2"].data_type == "s"  # Review Focus 1
    assert ws["A3"].value is None                                  # 公式冇快取
    assert isinstance(ws["A7"].value, datetime.datetime)
    assert ws.row_dimensions[6].hidden
    assert ws.column_dimensions["A"].width == 30
    assert "C8:D8" in {str(m) for m in ws.merged_cells.ranges}
    c = ws["A4"].comment
    assert "李小明" not in c.text and "順昌精密" not in c.text
    # 作者寫成空白（openpyxl 讀返會變 "None"，所以睇原始 XML）
    cm_xml = zipfile.ZipFile(r.output).read("xl/comments/comment1.xml").decode("utf-8")
    assert re.search(r"<authors><author\s*(/>|></author>)</authors>", cm_xml), cm_xml
    assert c.text.split(":")[0].startswith("EMPLOYEE_")
    assert ws["A5"].hyperlink is None
    assert not ws.data_validations.dataValidation
    d = r.dropped
    assert d[DROP_HIDDEN_SHEET] == 1 and d[DROP_FORMULA_NO_CACHE] == 1
    assert d[DROP_DATA_VALIDATION] == 1 and d[DROP_IMAGE] == 1
    assert d[DROP_HYPERLINK] == 1 and d[NOTE_HIDDEN_ROWCOL] == 1


def test_metadata_cleared(ai_masker, tmp_path):
    r = ai_masker.mask_file(build(tmp_path / "w.xlsx"))
    # openpyxl 讀返時 creator 預設 "openpyxl"，所以要睇原始 XML
    core = zipfile.ZipFile(r.output).read("docProps/core.xml").decode("utf-8")
    assert "creator" not in core and "lastModifiedBy" not in core


def test_output_zip_only_allowed_parts(ai_masker, tmp_path):
    r = ai_masker.mask_file(build(tmp_path / "w.xlsx"))
    with zipfile.ZipFile(r.output) as zf:
        names = zf.namelist()
        raw = b"".join(zf.read(n) for n in names).decode("utf-8", "ignore")
    assert all(any(p.fullmatch(n) for p in CleanXlsxHandler.allowed_parts) for n in names), names
    for s in ("陳大文", "李小明", "鴻運電子", "順昌精密", "周志強", "黃美儀", "hongwan"):
        assert s not in raw


def test_include_hidden_sheet(recognizers, vault, tmp_path):
    from dm.config import Settings
    from dm.export.model import ExportOptions
    from dm.pipeline import Masker

    local = Settings.load()
    local.output_dir = tmp_path / "out"
    m = Masker(local, recognizers, vault, mode="ai",
               export_options=ExportOptions(include_hidden=True))
    r = m.mask_file(build(tmp_path / "w.xlsx"))
    assert r.ok, r.leaks
    wb = openpyxl.load_workbook(r.output)
    assert len(wb.worksheets) == 2
    assert "周志強" not in wb.worksheets[1]["A1"].value


def test_only_hidden_sheets_gives_blank_sheet(ai_masker, tmp_path):
    r = ai_masker.mask_file(build_only_hidden(tmp_path / "h.xlsx"))
    assert r.ok, r.leaks
    wb = openpyxl.load_workbook(r.output)
    assert wb.sheetnames == ["Sheet1"]
    assert wb.worksheets[0].sheet_state == "visible"
    assert wb.worksheets[0].max_row == 1 and wb.worksheets[0]["A1"].value is None


def test_xlsm_becomes_xlsx(ai_masker, tmp_path):
    src = build(tmp_path / "w.xlsx")
    xlsm = tmp_path / "macro.xlsm"
    shutil.copy(src, xlsm)
    r = ai_masker.mask_file(xlsm)
    assert r.ok, r.leaks
    assert r.output.suffix == ".xlsx"


def test_count_unsupported_pivots():
    ws = SimpleNamespace(
        _pivots=[object(), object()], _charts=[], _images=[],
        data_validations=SimpleNamespace(dataValidation=[]), iter_rows=lambda: iter(()),
    )
    assert count_unsupported(ws)[DROP_PIVOT] == 2


def test_sensitive_header_regex():
    for h in ("聯絡電話", "Mobile No.", "身份證號碼", "A/C", "員工編號", "staff no", "ID No"):
        assert SENSITIVE_HEADER_RE.search(h), h
    for h in ("金額", "數量", "Amount"):
        assert not SENSITIVE_HEADER_RE.search(h), h


def test_safe_sheet_title():
    used: set = set()
    assert safe_sheet_title("a/b:c?", used, 1) == "a_b_c_"
    assert safe_sheet_title("A/B:C?", used, 2) == "A_B_C_ (2)"
    assert len(safe_sheet_title("x" * 40, used, 3)) == 31
    assert safe_sheet_title("  ", used, 4) == "Sheet4"


def test_verify_catches_leak_in_clean_xlsx(ai_masker, vault, tmp_path):
    r = ai_masker.mask_file(build(tmp_path / "w.xlsx"))
    wb = openpyxl.load_workbook(r.output)
    wb.worksheets[0]["A2"] = "陳大文"
    wb.save(r.output)
    report = verify_output(
        r.output, ai_masker.settings, ai_masker.recognizer_config, vault,
        readback=CleanXlsxHandler.readback, allowed_parts=CleanXlsxHandler.allowed_parts,
    )
    assert any(leak.term == "陳大文" for leak in report.leaks)


def test_no_comments_drops_cell_comments(tmp_path):  # spec 6.4
    from dm.export.model import DROP_COMMENTS, ExportOptions

    h = CleanXlsxHandler(build(tmp_path / "w.xlsx"), ExportOptions(include_comments=False))
    assert h.dropped[DROP_COMMENTS] == 1
    assert not any("#comment" in s.locator for s in h.segments())
    h.save(tmp_path / "o.xlsx")
    assert openpyxl.load_workbook(tmp_path / "o.xlsx").worksheets[0]["A4"].comment is None


def test_text_shapes_are_counted(tmp_path):  # review I4
    from dm.export.model import DROP_TEXT_SHAPE, ExportOptions
    from tests.make_rich_xlsx import build_with_textbox

    h = CleanXlsxHandler(build_with_textbox(tmp_path / "t.xlsx"), ExportOptions())
    assert h.dropped[DROP_TEXT_SHAPE] == 1


def test_sensitive_header_below_title_block(ai_masker, tmp_path):  # review I5
    """底稿成日有幾行標題先到表頭——電話欄一樣要認得。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    for i, line in enumerate(["供應商聯絡清單", "編製：審計部", "覆核：", "日期：", "版本：", "", "備註："], 1):
        if line:
            ws[f"A{i}"] = line
    ws["A8"], ws["B8"], ws["C8"] = "供應商", "聯絡方式", "金額"
    ws["A9"], ws["B9"], ws["C9"] = "甲", 91234567, 5000
    ws["A10"], ws["B10"], ws["C10"] = "乙", 61234567, 7000
    r = ai_masker.mask_file(_save(wb, tmp_path / "title.xlsx"))
    assert r.ok, r.leaks
    out = openpyxl.load_workbook(r.output).worksheets[0]
    assert out["B9"].value != 91234567 and out["B10"].value != 61234567
    assert out["C9"].value == 5000


def _save(wb, path):
    wb.save(str(path))
    return path


def test_sensitive_header_regex_contact_words():  # review I5
    for h in ("聯絡方式", "联系方式", "Contact", "WhatsApp", "微信", "WeChat ID"):
        assert SENSITIVE_HEADER_RE.search(h), h


def test_sensitive_header_not_hidden_by_year_in_title(tmp_path):  # review I5
    from dm.export.model import ExportOptions

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["B1"] = "年度", 2024
    ws["A3"], ws["B3"] = "供應商", "聯絡電話"
    ws["A4"], ws["B4"] = "甲", 91234567
    h = CleanXlsxHandler(_save(wb, tmp_path / "y.xlsx"), ExportOptions())
    assert any(s.locator.endswith("!B4") for s in h.segments())
