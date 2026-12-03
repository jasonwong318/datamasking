"""俾 AI 嘅使用說明（同脫敏檔一齊上載）。

叫 AI 原樣保留代號，唔好加反斜線（Markdown 會將 ``_`` 轉義做 ``\\_``）、
唔好翻譯、唔好估真身。類型描述係固定文字——**絕對唔讀**
``custom_recognizers.yaml`` 嘅 ``label``，因為 label 可能含敏感資料
（例如「V1=河源」）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterable

BRIEF_FILENAME = "AI使用說明.txt"

_HEADER = """【給 AI 的說明 / Note for the AI】

以下文件已經脫敏。文件中類似 PERSON_001、VENDOR_003 的代號代表真實的人名、公司名或其他識別資料。同一個代號在所有文件中都指同一個實體。

回覆時請：
1. 原樣保留代號，包括大寫、底線和數字（例如 PERSON_001）。不要加反斜線，不要翻譯，不要改寫成「第一位員工」之類的描述。
2. 不要合併或拆開代號。
3. 不要嘗試推測代號背後的真實身份。

These documents have been de-identified. Codes such as PERSON_001 or VENDOR_003 stand for real names of people, companies or other identifiers. The same code refers to the same entity in every document.

When you reply:
1. Keep every code exactly as written (uppercase, underscore and digits, e.g. PERSON_001). Do not escape the underscore, translate it, or paraphrase it.
2. Do not merge or split codes.
3. Do not try to guess the real identity behind a code.

本批文件出現的代號類型 / Code types in these documents:
"""

TYPE_DESCRIPTIONS: Dict[str, str] = {
    "PERSON": "人名 / person name",
    "ORGANIZATION": "機構名稱 / organisation",
    "LOCATION": "地點 / location",
    "EMAIL_ADDRESS": "電郵地址 / email address",
    "PHONE_NUMBER": "電話號碼 / phone number",
    "PHONE_LOCAL": "電話號碼 / phone number",
    "DATE_TIME": "日期時間 / date or time",
    "IP_ADDRESS": "IP 地址 / IP address",
    "IBAN_CODE": "銀行帳戶號碼 / bank account number",
    "BANK_ACCOUNT": "銀行帳戶號碼 / bank account number",
    "CREDIT_CARD": "信用卡號碼 / credit card number",
    "URL": "網址 / URL",
    "AMOUNT": "金額 / amount",
    "MONEY": "金額 / amount",
    "EMPLOYEE": "員工 / employee",
    "VENDOR": "供應商或客戶 / vendor or customer",
    "DEPARTMENT": "部門 / department",
    "SITE_NAME": "廠區或地點 / site",
    "SITE_CODE": "廠區代號 / site code",
    "HK_ID": "香港身份證號碼 / HK identity card number",
    "CN_ID": "中國居民身份證號碼 / PRC resident ID number",
    "USCC": "統一社會信用代碼 / unified social credit code",
    "EMPLOYEE_ID": "員工編號 / staff number",
    "CONTRACT_NO": "合約或採購單編號 / contract or PO number",
}
_CUSTOM = "自訂類型 / custom type"


def build_ai_brief(entity_types: Iterable[str]) -> str:
    lines = [
        f"- {t}：{TYPE_DESCRIPTIONS.get(t, _CUSTOM)}" for t in sorted(set(entity_types))
    ]
    return _HEADER + "\n".join(lines) + "\n"


def write_ai_brief(out_dir: Path, entity_types: Iterable[str]) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BRIEF_FILENAME
    path.write_text(build_ai_brief(entity_types), encoding="utf-8")
    return path
