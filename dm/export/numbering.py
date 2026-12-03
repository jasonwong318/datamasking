"""Word 自動編號還原。

Word 嘅條款編號（「第一條」「1.1」「(a)」）**唔喺文字入面**，係顯示時由
``numbering.xml`` 計出嚟嘅。抽文字唔計返佢，合同就冇晒條款號，AI 引用唔到
「第 3.2 條」。呢個 module 按文件次序模擬 Word 嘅計數。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

_CN_DIGITS = "零一二三四五六七八九"
_CN_UNITS = ["", "十", "百", "千"]
_HEAVENLY_STEMS = "甲乙丙丁戊己庚辛壬癸"
_ROMAN = [
    (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
    (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
]
_FULLWIDTH = str.maketrans("0123456789", "０１２３４５６７８９")


def _chinese(n: int) -> Optional[str]:
    if not 1 <= n <= 9999:
        return None
    digits = [int(c) for c in str(n)]
    out: list[str] = []
    zero_pending = False
    for i, d in enumerate(digits):
        unit = _CN_UNITS[len(digits) - 1 - i]
        if d == 0:
            zero_pending = bool(out)
            continue
        if zero_pending:
            out.append("零")
            zero_pending = False
        out.append(_CN_DIGITS[d] + unit)
    text = "".join(out)
    # 10–19 寫「十、十一」，唔寫「一十」
    if 10 <= n <= 19:
        text = text[1:]
    return text


def _letters(n: int) -> str:
    return chr(ord("a") + (n - 1) % 26) * ((n - 1) // 26 + 1)


def _roman(n: int) -> str:
    out = []
    for value, sym in _ROMAN:
        while n >= value:
            out.append(sym)
            n -= value
    return "".join(out)


def format_number(n: int, num_fmt: str) -> Optional[str]:
    """將計數值按 Word 嘅 ``numFmt`` 顯示。唔支援回傳 ``None``。"""
    if num_fmt == "decimal":
        return str(n)
    if num_fmt == "decimalZero":
        return f"{n:02d}"
    if num_fmt == "lowerLetter":
        return _letters(n) if n >= 1 else None
    if num_fmt == "upperLetter":
        return _letters(n).upper() if n >= 1 else None
    if num_fmt == "lowerRoman":
        return _roman(n) if n >= 1 else None
    if num_fmt == "upperRoman":
        return _roman(n).upper() if n >= 1 else None
    if num_fmt in ("chineseCounting", "chineseCountingThousand", "taiwaneseCounting"):
        return _chinese(n)
    if num_fmt == "ideographTraditional":
        return _HEAVENLY_STEMS[n - 1] if 1 <= n <= 10 else None
    if num_fmt == "decimalFullWidth":
        return str(n).translate(_FULLWIDTH)
    if num_fmt == "decimalEnclosedCircle":
        return chr(0x2460 + n - 1) if 1 <= n <= 20 else None
    if num_fmt == "bullet":
        return "-"
    if num_fmt == "none":
        return ""
    return None


@dataclass
class _Level:
    start: int
    fmt: str
    text: str
    is_lgl: bool
    restart: Optional[int]     # w:lvlRestart；None = 預設（上層推進就重設）
    pstyle: Optional[str]


def _val(elem: Optional[etree._Element], tag: str) -> Optional[str]:
    if elem is None:
        return None
    child = elem.find(f"{W}{tag}")
    return None if child is None else child.get(f"{W}val")


def _int(value: Optional[str]) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


class NumberingResolver:
    """按文件次序逐段呼叫 :meth:`label_for`，攞返 Word 會顯示嘅編號。"""

    def __init__(
        self,
        numbering_root: Optional[etree._Element],
        styles_root: Optional[etree._Element],
    ) -> None:
        self.unsupported = 0
        self._abstract: dict[str, dict[int, _Level]] = {}
        self._nums: dict[str, tuple[str, dict[int, int]]] = {}
        self._styles: dict[str, tuple[Optional[str], Optional[str], Optional[int]]] = {}
        self._default_style: Optional[str] = None
        self._counters: dict[tuple[str, str], dict[int, int]] = {}

        if numbering_root is not None:
            for absnum in numbering_root.iter(f"{W}abstractNum"):
                levels: dict[int, _Level] = {}
                for lvl in absnum.findall(f"{W}lvl"):
                    ilvl = _int(lvl.get(f"{W}ilvl"))
                    if ilvl is None:
                        continue
                    start = _int(_val(lvl, "start"))
                    levels[ilvl] = _Level(
                        start=1 if start is None else start,
                        fmt=_val(lvl, "numFmt") or "decimal",
                        text=_val(lvl, "lvlText") or "",
                        is_lgl=lvl.find(f"{W}isLgl") is not None,
                        restart=_int(_val(lvl, "lvlRestart")),
                        pstyle=_val(lvl, "pStyle"),
                    )
                self._abstract[absnum.get(f"{W}abstractNumId")] = levels
            for num in numbering_root.iter(f"{W}num"):
                overrides: dict[int, int] = {}
                for ov in num.findall(f"{W}lvlOverride"):
                    start = _int(_val(ov, "startOverride"))
                    ilvl = _int(ov.get(f"{W}ilvl"))
                    if start is not None and ilvl is not None:
                        overrides[ilvl] = start
                self._nums[num.get(f"{W}numId")] = (_val(num, "abstractNumId"), overrides)

        if styles_root is not None:
            for style in styles_root.iter(f"{W}style"):
                if style.get(f"{W}type") != "paragraph":
                    continue
                sid = style.get(f"{W}styleId")
                num_pr = style.find(f"{W}pPr/{W}numPr")
                self._styles[sid] = (
                    _val(style, "basedOn"),
                    _val(num_pr, "numId"),
                    _int(_val(num_pr, "ilvl")),
                )
                if style.get(f"{W}default") in ("1", "true"):
                    self._default_style = sid

    # ------------------------------------------------------------------
    def _style_num(self, style_id: Optional[str]) -> tuple[Optional[str], Optional[int]]:
        seen: set[str] = set()
        while style_id and style_id not in seen:
            seen.add(style_id)
            based_on, num_id, ilvl = self._styles.get(style_id, (None, None, None))
            if num_id is not None:
                return num_id, ilvl
            style_id = based_on
        return None, None

    def label_for(self, p: etree._Element) -> Optional[str]:
        ppr = p.find(f"{W}pPr")
        style_id = _val(ppr, "pStyle") or self._default_style
        num_pr = ppr.find(f"{W}numPr") if ppr is not None else None
        num_id = _val(num_pr, "numId")
        ilvl = _int(_val(num_pr, "ilvl"))
        if num_id is None:
            num_id, style_ilvl = self._style_num(style_id)
            if ilvl is None:
                ilvl = style_ilvl
        if num_id is None or num_id == "0" or num_id not in self._nums:
            return None

        abs_id, overrides = self._nums[num_id]
        levels = self._abstract.get(abs_id)
        if not levels:
            return None
        if ilvl is None:
            ilvl = next(
                (i for i, lv in levels.items() if style_id and lv.pstyle == style_id), 0
            )
        level = levels.get(ilvl)
        if level is None:
            return None

        key = ("num", num_id) if overrides else ("abs", abs_id)
        counter = self._counters.setdefault(key, {})
        if ilvl in counter:
            counter[ilvl] += 1
        else:
            counter[ilvl] = overrides.get(ilvl, level.start)
        for deeper in [k for k in counter if k > ilvl]:
            deeper_level = levels.get(deeper)
            restart = deeper_level.restart if deeper_level else None
            if restart == 0:
                continue  # 呢層永遠唔重設
            if restart is not None and ilvl > restart - 1:
                continue  # 只喺指定嘅上層推進時先重設
            del counter[deeper]

        if level.fmt == "bullet":
            return "-"
        return self._render(level, levels, counter, overrides)

    def _render(
        self,
        level: _Level,
        levels: dict[int, _Level],
        counter: dict[int, int],
        overrides: dict[int, int],
    ) -> str:
        text = level.text
        for k in range(1, 10):
            placeholder = f"%{k}"
            if placeholder not in text:
                continue
            idx = k - 1
            ref = levels.get(idx)
            value = counter.get(idx, overrides.get(idx, ref.start if ref else 1))
            fmt = "decimal" if level.is_lgl else (ref.fmt if ref else "decimal")
            shown = format_number(value, fmt)
            if shown is None or fmt == "bullet":
                if shown is None:
                    self.unsupported += 1
                shown = str(value)
            text = text.replace(placeholder, shown)
        return text
