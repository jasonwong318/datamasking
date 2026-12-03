"""後掃驗證 —— 呢個先係真正嘅 control。

點解需要
--------
上面成條 pipeline 再小心，都只係「相信佢做啱咗」。內部審計唔可以靠信任，
要靠**獨立驗證**。所以脫敏寫檔之後，呢度會**重新由磁碟讀返個輸出檔**
（唔係掃記憶體入面嗰份），再用一套獨立嘅確定性規則掃一次。

兩個層次
--------
1. **LEAK（硬失敗）** —— 揪到任何已知實體仍然存喺輸出檔，就**刪走輸出檔**
   並以 exit code 2 結束。已知實體 = 公司字典裡面嘅詞 **+ vault 記錄低嘅
   所有原始寫法**（即係今次同以往偵測到並遮蔽過嘅嘢）。

   第二項特別有用：如果某個位置係 handler 冇覆蓋到（例如新版 Office
   加咗個新 XML part），同一個名喺其他地方遮咗、喺呢度冇遮，就會即刻被揪出。

2. **殘留警告（唔會失敗，但要你睇）** —— 啟發式掃描，例如仲有身份證格式、
   電郵、8-11 位數字、「經理／總監」後面跟住 2-3 個中文字（好可能係漏咗嘅人名），
   或者公司名嘅簡稱（「鴻運電子有限公司」遮咗，但「鴻運」漏網）。
"""

from __future__ import annotations

import html
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

from lxml import etree

from dm.config import RecognizerConfig, Settings
from dm.engine.recognizers import build_term_regex, term_variants
from dm.engine.zh_normalize import normalize_key
from dm.io.base import TextSegment, get_handler
from dm.vault import Vault


@dataclass
class Leak:
    term: str
    locator: str
    context: str

    def __str__(self) -> str:
        return f"{self.term!r} @ {self.locator} — …{self.context}…"


@dataclass
class VerifyReport:
    leaks: list[Leak] = field(default_factory=list)
    residual_warnings: list[str] = field(default_factory=list)
    segments_scanned: int = 0

    @property
    def clean(self) -> bool:
        return not self.leaks


# ---------------------------------------------------------------------------
# 啟發式殘留樣式（唔會令流程失敗，只係提你留意）
# ---------------------------------------------------------------------------
_RESIDUAL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("疑似香港身份證", re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,2}[0-9]{6}\s*[\(（]?[0-9A][\)）]?(?![A-Za-z0-9])")),
    ("疑似中國身份證", re.compile(r"(?<![0-9])[1-9][0-9]{5}(?:19|20)[0-9]{6}[0-9]{3}[0-9Xx](?![0-9])")),
    ("疑似統一社會信用代碼", re.compile(r"(?<![0-9A-Z])[0-9A-HJ-NPQRTUWXY]{2}[0-9]{6}[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-Z])")),
    ("疑似電郵", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("疑似電話／長數字串", re.compile(r"(?<![0-9A-Za-z_])[0-9]{8,11}(?![0-9])")),
]

# 代號本身會長成 PERSON_001，唔好當成殘留
_CODE_RE = re.compile(r"[A-Z][A-Z_]*_[0-9]{3,}")

# 太常見嘅中文詞，唔好攞嚟做簡稱比對（會噴一大堆假警告）
_COMMON_PREFIXES = {
    "公司", "有限", "集團", "集团", "中國", "中国", "香港", "深圳", "上海",
    "北京", "廣州", "广州", "國際", "国际", "科技", "電子", "电子", "實業",
    "实业", "貿易", "贸易", "工程", "投資", "投资", "發展", "发展", "管理",
    "服務", "服务", "供應", "供应", "採購", "采购", "財務", "财务", "品質",
    "品质", "內控", "内控", "審計", "审计", "物流", "生產", "生产", "精密",
    "製造", "制造", "中心", "部門", "部门", "業務", "业务", "營運", "营运",
    "內部", "内部", "外部", "總部", "总部", "分公", "本地", "海外", "全球",
    "現代", "现代", "新興", "新兴", "環球", "环球", "亞洲", "亚洲", "華南",
    "华南", "華東", "华东", "華北", "华北",
}

# 只對「專有名詞」類型做簡稱比對。部門名／地名本身就係通用詞，
# 攞嚟做前綴比對只會製造噪音。
_PROPER_NOUN_TYPES = {
    "VENDOR", "EMPLOYEE", "ORGANIZATION", "PERSON", "CUSTOMER",
}


def verify_output(
    output_path: str | Path,
    settings: Settings,
    recognizer_config: RecognizerConfig,
    vault: Vault,
    *,
    readback: Optional[Callable[[Path], list[TextSegment]]] = None,
    allowed_parts: Optional[Sequence[re.Pattern[str]]] = None,
    extra_names: Sequence[str] = (),
) -> VerifyReport:
    """重新讀取輸出檔並掃描殘留。

    * ``readback`` —— 點樣由磁碟讀返輸出檔（AI 版本 handler 提供）；
      冇就用 ``get_handler(path)``
    * ``allowed_parts`` —— 輸出係 zip（例如乾淨 xlsx）時，只准出現呢啲 part；
      所有 part 嘅原始內容亦會掃一次已知實體
    * ``extra_names`` —— 輸出檔名／資料夾名，同樣唔准含已知實體
    """
    report = VerifyReport()
    path = Path(output_path)
    if not path.exists():
        report.leaks.append(Leak("<輸出檔唔存在>", str(path), ""))
        return report

    known = _known_terms(recognizer_config, vault, settings)
    prefix_map = _significant_prefixes(known)

    # 短數字（例如 NER 誤判做日期嘅「31」）喺正常內容到處都有，
    # 攞嚟做硬失敗只會令成個檔出唔到 —— 降級做警告，按詞合併報告
    weak_hits: dict[str, list] = {}

    def _weak(term: str, locator: str) -> None:
        hit = weak_hits.setdefault(term, [0, locator])
        hit[0] += 1

    # --- 檔名 ---
    for name in extra_names:
        for term, (pattern, _entity_type, exact) in known.items():
            if pattern.search(name):
                if _is_weak_term(term, exact):
                    _weak(term, "filename")
                else:
                    report.leaks.append(Leak(term, "filename", name))

    # --- zip 結構白名單 + 原始內容掃描 ---
    if allowed_parts is not None:
        _verify_zip(path, allowed_parts, known, report)

    # 重新由磁碟讀——唔用記憶體入面嗰份，確保驗證獨立於脫敏流程
    segments = readback(path) if readback is not None else get_handler(path).segments()
    for seg in segments:
        report.segments_scanned += 1
        text = seg.text
        if not text.strip():
            continue

        # --- 層次 1：已知實體殘留 → 硬失敗 ---
        for term, (pattern, _entity_type, exact) in known.items():
            match = pattern.search(text)
            if not match:
                continue
            if _is_weak_term(term, exact):
                _weak(term, seg.locator)
                continue
            # 保護區（Markdown code block）入面嘅命中：
            # 精準名單照當洩漏（真名寫喺 ``` 入面一樣會送去雲端 AI），
            # 但由 regex 或者 vault 推出嚟嘅詞就降級做警告——
            # 否則程式碼範例入面嘅 ``site_code = "V1"`` 會令成個檔案出唔到。
            # 呢條界線同 pipeline 決定遮唔遮嗰條係同一條。
            if seg.is_protected(match.start(), match.end()) and not exact:
                report.residual_warnings.append(
                    f"[保護區內殘留] {term!r} @ {seg.locator}"
                    f"（喺 code block 之類嘅保護區內，已按設定放過）"
                )
                continue
            report.leaks.append(
                Leak(term, seg.locator, _context(text, match.start(), match.end()))
            )

        # --- 層次 2：啟發式殘留警告 ---
        scrubbed = _CODE_RE.sub(" ", text)
        for label, pattern in _RESIDUAL_PATTERNS:
            for match in pattern.finditer(scrubbed):
                report.residual_warnings.append(
                    f"[{label}] {match.group(0)!r} @ {seg.locator}"
                )

        # --- 層次 2b：公司／人名簡稱殘留 ---
        #
        # 一個實體會生成幾個長度嘅前綴（「鴻運」「鴻運電」），
        # 逐個報就會同一件事出幾條警告。改為每個「完整名稱 + 位置」
        # 只報一次，用最長嗰個命中前綴，訊息先至有用。
        longest: dict[str, str] = {}
        for prefix, full in prefix_map.items():
            if prefix in scrubbed and len(prefix) > len(longest.get(full, "")):
                longest[full] = prefix
        for full, prefix in longest.items():
            report.residual_warnings.append(
                f"[疑似簡稱殘留] {prefix!r} @ {seg.locator} "
                f"（可能係已遮蔽嘅 {full!r} 嘅簡稱，建議加入 custom_recognizers.yaml）"
            )

    for term, (count, locator) in weak_hits.items():
        report.residual_warnings.append(
            f"[短數字殘留] {term!r} 出現 {count} 處（例如 @ {locator}）"
            f"——同 vault 入面一個已遮蔽嘅短數字相同，多數係巧合；"
            f"如果真係敏感資料，請手動檢查"
        )

    # 去重，保持順序
    report.residual_warnings = list(dict.fromkeys(report.residual_warnings))
    return report


def _verify_zip(
    path: Path,
    allowed_parts: Sequence[re.Pattern[str]],
    known: dict[str, tuple[re.Pattern[str], str, bool]],
    report: VerifyReport,
) -> None:
    strong = {
        term: pattern
        for term, (pattern, _entity_type, exact) in known.items()
        if not _is_weak_term(term, exact)
    }
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            if not any(p.fullmatch(name) for p in allowed_parts):
                report.leaks.append(Leak("<unexpected part>", f"zip:{name}", ""))
            for text in _zip_part_texts(zf.read(name)):
                for term, pattern in strong.items():
                    match = pattern.search(text)
                    if match:
                        report.leaks.append(
                            Leak(term, f"zip:{name}", _context(text, match.start(), match.end()))
                        )


# 會載住使用者內容嘅屬性（其餘屬性係 XML 標記，例如 r="V1"、val="11"）
_CONTENT_ATTRS = {"formatCode", "tooltip", "display", "title", "descr"}
_NAME_ELEMENTS = {"sheet", "definedName", "author"}
_FORMAT_ESCAPE = re.compile(r"\\(.)")


def _zip_part_texts(data: bytes) -> list[str]:
    """抽出一個 zip part 入面「人睇得到」嘅文字。

    用 XML parser 讀，所以 ``&#38515;`` 呢類字元參照會還原成真字；
    只掃 text node 同載內容嘅屬性，唔會將 ``r="31"`` 呢類標記當成內容。
    唔係 XML 嘅 part 就退返去解碼原文。
    """
    try:
        root = etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False))
    except etree.XMLSyntaxError:
        return [html.unescape(data.decode("utf-8", errors="ignore"))]
    texts: list[str] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if el.text and el.text.strip():
            texts.append(el.text)
        local = etree.QName(el).localname
        for attr, value in el.attrib.items():
            attr_local = etree.QName(attr).localname
            if attr_local == "formatCode":
                # 數字格式入面 \X 同 "..." 都係字面文字
                texts.append(_FORMAT_ESCAPE.sub(r"\1", value).replace('"', ""))
            elif attr_local in _CONTENT_ATTRS:
                texts.append(value)
            elif attr_local == "name" and local in _NAME_ELEMENTS:
                texts.append(value)
            elif attr_local == "Target" and el.get("TargetMode") == "External":
                texts.append(value)
    return texts


def _is_weak_term(term: str, exact: bool) -> bool:
    """vault 入面嘅短數字（少過 6 位）——硬失敗會誤殺正常內容。

    公司字典（精準名單）入面嘅詞永遠唔算弱。
    """
    if exact:
        return False
    digits = re.sub(r"[\s.\-]", "", term)
    return digits.isdigit() and len(digits) < 6


def _known_terms(
    recognizer_config: RecognizerConfig, vault: Vault, settings: Settings
) -> dict[str, tuple[re.Pattern[str], str, bool]]:
    """所有「絕對唔應該再出現」嘅字串。

    來源有兩個：

    * ``custom_recognizers.yaml`` 嘅 term_lists（公司字典）
    * **vault 記錄低嘅所有原始寫法** —— 呢個包括 NER 偵測到嘅實體，
      所以連 handler 覆蓋唔到嘅新位置都揪得到
    """
    never_mask = {normalize_key(t) for t in settings.never_mask if t}
    # term → (entity_type, 係咪來自精準名單)
    terms: dict[str, tuple[str, bool]] = {}

    for spec in recognizer_config.term_lists:
        entity_type = spec.get("entity_type", "")
        for t in spec.get("terms") or []:
            t = str(t).strip()
            if t and normalize_key(t) not in never_mask:
                for variant in term_variants(t):
                    terms[variant] = (entity_type, True)

    for entry in vault.entries():
        for form in entry.surface_forms:
            form = form.strip()
            # 太短嘅字串（1 個字）攞嚟做殘留比對會大量誤報
            if len(form) >= 2 and normalize_key(form) not in never_mask:
                for variant in term_variants(form):
                    terms.setdefault(variant, (entry.entity_type, False))

    return {
        t: (re.compile(build_term_regex(t)), et, exact)
        for t, (et, exact) in terms.items()
    }


def _significant_prefixes(
    known: dict[str, tuple[re.Pattern[str], str, bool]]
) -> dict[str, str]:
    """由長公司名生成有辨識度嘅簡稱，用嚟揪「全名遮咗但簡稱漏網」。"""
    out: dict[str, str] = {}
    for term, (_pattern, entity_type, _exact) in known.items():
        if entity_type not in _PROPER_NOUN_TYPES:
            continue
        if len(term) < 4 or not _is_cjk(term[0]):
            continue
        for size in (2, 3):
            prefix = term[:size]
            if prefix in _COMMON_PREFIXES or not all(_is_cjk(c) for c in prefix):
                continue
            out.setdefault(prefix, term)
    return out


def _is_cjk(ch: str) -> bool:
    return "一" <= ch <= "鿿"


def _context(text: str, start: int, end: int, width: int = 20) -> str:
    return text[max(0, start - width) : min(len(text), end + width)].replace("\n", " ")
