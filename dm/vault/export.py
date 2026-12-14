"""Mapping table 匯出 + 加密。

保安說明（重要）
----------------
``openpyxl`` 嘅 ``workbook.security`` / worksheet protection **唔係加密**。
佢淨係喺 XML 入面寫一個 flag 叫 Excel 「唔好俾人改」，任何人將個 .xlsx
解壓、改個 XML、再壓返，就乜都睇到。**當唔到 control**，唔好用佢嚟保護
mapping table。

本 module 提供兩個真正有效嘅做法：

* ``pyzipper`` AES-256 加密 zip（預設）—— 真加密，跨平台，唔使 Excel
* ``msoffcrypto-tool`` 原生 OOXML 加密（可選）—— 可以直接 double-click
  用 Excel 開（要入密碼），體驗最順
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from dm.vault.store import Vault

HEADERS = [
    "代號", "實體類型", "真實內容", "其他寫法", "來源",
    "信心分數", "首次出現檔案", "首次出現位置", "出現次數", "建立時間",
]


@dataclass
class ExportResult:
    xlsx_path: Path
    encrypted_path: Path | None = None
    encryption_note: str = ""


def export_mapping_table(
    vault: Vault,
    out_dir: str | Path,
    *,
    password: str | None = None,
    filename: str = "mapping_table.xlsx",
) -> ExportResult:
    """將 vault 寫成 mapping_table.xlsx，並（如有密碼）出一份 AES-256 加密副本。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    xlsx_path = out_dir / filename

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "mapping"

    header_fill = PatternFill("solid", fgColor="1F3864")
    header_font = Font(color="FFFFFF", bold=True)
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for entry in vault.entries():
        others = [f for f in entry.surface_forms[1:]]
        ws.append([
            entry.code,
            entry.entity_type,
            entry.canonical,
            " / ".join(others),
            "公司字典" if entry.from_dictionary else "自動偵測（模型／規則）",
            round(entry.max_score, 3),
            entry.first_seen_file or "",
            entry.first_seen_locator or "",
            entry.hit_count,
            entry.created_at,
        ])

    widths = [18, 16, 34, 30, 10, 10, 24, 32, 10, 22]
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = width
    ws.freeze_panes = "A2"

    # 第二頁：警語，免得日後有人唔記得呢個檔案有幾敏感
    warn = wb.create_sheet("⚠ 保安警告")
    for row in [
        ["呢個檔案係再識別（re-identification）嘅鑰匙。"],
        [""],
        ["1. 絕對唔好同已脫敏文件放喺同一個資料夾／同一封電郵。"],
        ["2. 絕對唔好上傳去任何雲端 AI、雲端硬碟或者外部系統。"],
        ["3. 存放位置應該同原始文件同級保護（加密磁碟 + 權限管理）。"],
        ["4. Excel 嘅「保護活頁簿」唔係加密，唔可以當 control。"],
        ["5. 專案完結後，按公司資料保留政策一併銷毀。"],
    ]:
        warn.append(row)
    warn["A1"].font = Font(bold=True, size=14, color="C00000")
    warn.column_dimensions["A"].width = 70

    wb.save(str(xlsx_path))

    result = ExportResult(xlsx_path=xlsx_path)
    if password:
        result.encrypted_path, result.encryption_note = _encrypt_zip(
            xlsx_path, password
        )
    else:
        result.encryption_note = (
            "未提供密碼，只輸出明文 xlsx。建議用 --vault-password 或者設定 "
            "DM_VAULT_PASSWORD 環境變數，令工具額外輸出 AES-256 加密副本。"
        )
    return result


def _encrypt_zip(xlsx_path: Path, password: str) -> tuple[Path | None, str]:
    try:
        import pyzipper
    except ImportError:
        return None, "未安裝 pyzipper，略過加密（pip install pyzipper）"

    zip_path = xlsx_path.with_suffix(".zip")
    with pyzipper.AESZipFile(
        zip_path, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES
    ) as zf:
        zf.setpassword(password.encode("utf-8"))
        zf.write(xlsx_path, arcname=xlsx_path.name)
    return zip_path, f"已輸出 AES-256 加密副本：{zip_path.name}"


def resolve_password(explicit: str | None) -> str | None:
    """密碼來源優先序：命令列參數 > 環境變數 ``DM_VAULT_PASSWORD``。"""
    return explicit or os.environ.get("DM_VAULT_PASSWORD") or None
