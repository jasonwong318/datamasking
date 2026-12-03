"""建立一份測試「乾淨 xlsx」嘅工作簿（全部虛構資料）。"""

from __future__ import annotations

import datetime
import io
import re
import shutil
import zipfile
from pathlib import Path

import openpyxl
from openpyxl.comments import Comment
from openpyxl.drawing.image import Image as XlImage
from openpyxl.worksheet.datavalidation import DataValidation
from PIL import Image


def _png() -> io.BytesIO:
    buf = io.BytesIO()
    Image.new("RGB", (2, 2), (0, 128, 0)).save(buf, format="PNG")
    buf.seek(0)
    return buf


def build(dest: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "陳大文底稿"
    for col, text in zip("ABCD", ("供應商", "聯絡電話", "金額", "備註")):
        ws[f"{col}1"] = text
    ws["A2"] = "鴻運電子有限公司"
    ws["B2"] = 91234567
    ws["C2"] = 12345678
    ws["D2"] = "=SUM(C2:C3)"
    ws["D2"].data_type = "s"           # 字串，唔係公式
    ws["A3"] = '="經辦："&"黃美儀"'     # 公式，openpyxl 唔寫快取值
    ws["B3"] = 13812345678
    ws["A4"] = "覆核"
    ws["A4"].comment = Comment("李小明:\n請覆核順昌精密", "李小明")
    ws["A5"] = "網站"
    ws["A5"].hyperlink = "https://hongwan.example/陳大文"
    dv = DataValidation(type="list", formula1='"鴻運電子,順昌精密"')
    ws.add_data_validation(dv)
    dv.add("A10")
    ws["A6"] = "隱藏行"
    ws.row_dimensions[6].hidden = True
    ws["A7"] = datetime.datetime(2026, 3, 15)
    ws.column_dimensions["A"].width = 30
    ws.merge_cells("C8:D8")
    ws["C8"] = "合併"
    ws.add_image(XlImage(_png()), "F2")

    hidden = wb.create_sheet("hidden_周志強")
    hidden["A1"] = "周志強"
    hidden.sheet_state = "hidden"

    wb.save(str(dest))
    return dest


def build_only_hidden(dest: Path) -> Path:
    """所有工作表都係隱藏（Excel 唔准，但檔案可以咁樣）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "周志強"
    ws["A1"] = "周志強"
    wb.save(str(dest))  # openpyxl 唔准儲存冇可見表嘅檔，所以儲完先改 XML
    tmp = dest.with_suffix(".tmp.xlsx")
    with zipfile.ZipFile(dest) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/workbook.xml":
                data = data.replace(b'state="visible"', b'state="hidden"', 1)
            zout.writestr(item, data)
    shutil.move(str(tmp), str(dest))
    return dest
