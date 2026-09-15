"""繁簡正規化 + offset 對齊。

點解需要呢層
------------
spaCy 所有 ``zh_core_web_*`` 模型都係用**簡體** OntoNotes 5 訓練。
香港上市公司嘅審計底稿、訪談記錄絕大部分係**繁體**，直接餵落去
NER 準確率會明顯下跌。實測（zh_core_web_md）：

    繁體「本次審計由陳大文主任負責…」 → 漏咗「陳大文」，
                                        仲誤將「聯絡」「電話」當成 PERSON
    簡體「本次审计由陈大文主任负责…」 → 正確揪到「陈大文」

zh_core_web_trf 一樣有問題：繁體會將「陳大文」錯切成「陳」+「大文」兩個實體。

策略
----
1. 用 OpenCC ``t2s`` 轉簡體 → 喺簡體上跑 NER
2. 將偵測到嘅 offset **原封不動套返繁體原文**（因為要輸出嘅係原文格式）

offset 對齊保證
---------------
``t2s`` 絕大多數情況係逐字 1:1（實測 107 字原文轉換後仍然 107 字）。
萬一詞組級轉換令長度改變，就退回「逐字轉換 + 長度守衛」，
確保長度必然相等，代價只係少數字詞轉換質素略降。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

try:
    from opencc import OpenCC

    _CC_T2S = OpenCC("t2s")
except Exception:  # pragma: no cover - 冇裝 opencc 時退化成 no-op
    _CC_T2S = None


@dataclass(frozen=True)
class Normalized:
    """正規化結果。``aligned`` 為 True 代表 offset 可以直接套返原文。"""

    text: str          # 餵俾 NER 嘅文字（簡體）
    aligned: bool      # offset 是否同原文逐字對齊
    degraded: bool     # 是否退咗去逐字模式（品質略降，會記入 log）


def _convert_whole(text: str) -> str:
    return _CC_T2S.convert(text) if _CC_T2S else text


def _convert_per_char(text: str) -> str:
    """逐字轉換並強制長度守衛：任何字轉換後長度唔係 1 就保留原字。"""
    out = []
    for ch in text:
        conv = _CC_T2S.convert(ch) if _CC_T2S else ch
        out.append(conv if len(conv) == 1 else ch)
    return "".join(out)


def to_simplified(text: str) -> Normalized:
    """繁體 → 簡體，並保證 offset 對齊。"""
    if not text or _CC_T2S is None:
        return Normalized(text, aligned=True, degraded=False)

    whole = _convert_whole(text)
    if len(whole) == len(text):
        # 常見路徑（>99%）：詞組級轉換品質最好，而且長度冇變
        return Normalized(whole, aligned=True, degraded=False)

    # 罕見：詞組級轉換改變咗長度 → 退回逐字模式換取對齊
    per_char = _convert_per_char(text)
    if len(per_char) == len(text):
        return Normalized(per_char, aligned=True, degraded=True)

    # 理論上到唔到呢度；保守起見直接用原文（寧願準確率低，唔好搞亂 offset）
    return Normalized(text, aligned=False, degraded=True)


# --------------------------------------------------------------------------
# Vault key 正規化
# --------------------------------------------------------------------------

_WS = re.compile(r"\s+")


@lru_cache(maxsize=100_000)
def normalize_key(text: str) -> str:
    """產生 vault 查表用嘅正規化 key。

    **呢個函數就係「同一實體」嘅定義** —— 兩段文字 normalize 後相同，
    就會拎到同一個代號。步驟：

    1. ``strip()`` 去頭尾空白
    2. NFKC — 全形轉半形（「Ａ１２３」→「A123」）、相容字元統一
    3. 繁 → 簡（「陳大文」同「陈大文」視為同一人）
    4. ASCII 轉細階（「ABC Ltd」同「abc ltd」視為同一間公司）
    5. 去掉所有內部空白（「陳 大文」→「陈大文」、「A 123」→「a123」）

    注意：呢啲規則會令「合併」比較進取。如果你嘅場景需要區分
    大小寫或者繁簡（例如兩間公司真係只差一個字），請喺 README
    指示下調整呢個函數。
    """
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text.strip())
    if _CC_T2S is not None:
        s = _CC_T2S.convert(s)
    s = s.lower()
    s = _WS.sub("", s)
    return s
