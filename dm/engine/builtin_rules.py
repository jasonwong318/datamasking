"""內建規則（第三期 6.6.2）：公司後綴、稱謂人名。

NER 係靠上下文估，成日漏：

* 中文公司全名（「星瀚科技有限公司」）——模型唔肯定，或者淨係揪到入面嘅地名
* 英文公司名（「Northstar Holdings Ltd.」）——中文模型唔識英文
* 有稱謂嘅人名（「Mr. Wong Chi Ming」「陳美玲女士」）

呢個 module 用「後綴／稱謂」做錨點補漏。純 regex 工具嘅通病係**貪心**：
「本協議由甲方星瀚科技有限公司」成段當公司名遮，AI 就睇唔到邊個係甲方，
同一間公司仲會因為前面嘅字唔同而有兩個代號。所以中文公司名係由後綴
向左行，再喺「甲方／由／與」呢類字之後切開。

規則嘅結果唔係公司字典（tier 低過字典、高過 NER），亦唔使用者維護，
所以放喺程式碼入面而唔係 YAML——免得改壞。

分析時文本已經轉咗簡體（見 ``zh_normalize``），所以所有字表都會自動
加入簡體寫法。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from dm.engine.zh_normalize import to_simplified
from dm.offline import harden

harden()

from presidio_analyzer import EntityRecognizer, RecognizerResult  # noqa: E402

RULE_RECOGNIZER_NAME = "builtin_rules"
# 要高過 spaCy NER 嘅 0.85：同一範圍時 Presidio 自己會先去重，同分就睇彩數
RULE_SCORE = 0.9

_CJK = "㐀-鿿豈-﫿"
_CJK_RE = re.compile(f"[{_CJK}]")


def _with_simplified(words: Iterable[str]) -> list[str]:
    """原文 + 簡體寫法，長嘅行先（切詞時要先試長詞）。"""
    out: list[str] = []
    for w in words:
        out.append(w)
        s = to_simplified(w)
        if s.aligned and s.text != w:
            out.append(s.text)
    return sorted(dict.fromkeys(out), key=len, reverse=True)


def _chars_with_simplified(chars: str) -> frozenset[str]:
    return frozenset(c for w in _with_simplified(chars) for c in w)


@dataclass(frozen=True)
class RuleHit:
    start: int
    end: int
    entity_type: str
    rule: str
    score: float = RULE_SCORE


# ===========================================================================
# 中文公司名
# ===========================================================================
_ZH_SUFFIXES = _with_simplified([
    "集團股份有限公司", "集團有限公司", "股份有限公司", "有限責任公司",
    "有限公司", "有限合夥", "集團公司", "集團", "事務所",
])
_ZH_SUFFIX_RE = re.compile("|".join(map(re.escape, _ZH_SUFFIXES)))

# 公司名前面最常見嘅「角色／動詞／介詞」——喺佢哋**最後一次出現**之後切開。
# 單字只放幾乎唔會喺公司名入面出現嘅：「和」（和記）、「在」（XX在線）、
# 「將」（將軍澳）、「致」（一致）、「向」（向榮）、「即」（即時）都會喺名入面
# 出現，切錯會漏走半個名，所以寧願「A和B有限公司」遮多少少。
_ZH_BOUNDARIES = _with_simplified([
    "甲方", "乙方", "丙方", "丁方", "賣方", "買方", "出租人", "承租人", "出租方",
    "承租方", "委託方", "受託方", "供應商", "客戶", "協議", "合同", "合約",
    "簽訂", "簽署", "委任", "委聘", "委託", "聘請", "聘用", "授權", "支付", "付款",
    "收款", "匯入", "轉賬", "轉帳", "通知", "收購", "出售", "根據", "按照",
    "聯絡", "聯繫", "致函", "致電", "提供", "包括", "例如", "屬於", "隸屬",
    "代表", "負責", "安排", "選用", "採用", "使用", "成立", "設立", "註冊",
    "經由", "透過",
    "由", "與", "及", "予", "於", "為", "是", "係", "嘅", "的", "了", "把", "被",
    "對", "從", "給", "並", "或", "請",
    # 廣東話口語（訪談記錄）
    "仲有", "還有", "同埋", "以及", "即係", "就係", "話", "講", "睇", "搵", "揀",
    "俾", "畀", "喺", "啲", "嗰", "呢", "咗",
    *_ZH_SUFFIXES,
])

# 名前面嘅限定詞：喺最左邊先剝走
_ZH_DETERMINERS = _with_simplified([
    "本", "該", "其", "此", "貴", "我司", "貴司", "我們", "有關", "相關", "上述",
    "前述", "一家", "一間", "這家", "那家", "該等", "各", "全", "整個", "某",
])

# 行業／泛稱詞。剝走晒都冇嘢剩（「物流集團」「律師事務所」）就唔係公司名
_ZH_GENERIC = _with_simplified([
    "科技", "技術", "物流", "貿易", "地產", "發展", "投資", "控股", "實業", "企業",
    "工業", "電子", "精密", "製造", "金融", "保險", "銀行", "證券", "資產", "管理",
    "顧問", "諮詢", "咨詢", "服務", "國際", "股份", "律師", "會計師", "會計",
    "審計", "稅務", "工程", "建築", "建設", "物業", "酒店", "餐飲", "零售", "醫療",
    "健康", "生物", "能源", "環保", "網絡", "信息", "資訊", "軟件", "數據", "文化",
    "傳媒", "教育", "運輸", "航運", "船務", "汽車", "食品", "化工", "材料", "機械",
    "設備", "五金", "塑膠", "紡織", "服裝", "印刷", "包裝",
])
_ZH_GENERIC_LEFTOVER = frozenset(_with_simplified([
    "上市", "附屬", "母", "子", "分", "聯營", "合營", "國有", "民營", "私人", "大型",
    "小型", "跨國", "外資", "合資", "獨資", "總", "新", "舊", "同一", "另一", "兩",
    "整個", "全", "各", "本", "該", "其", "此", "貴",
]))

_MAX_ZH_NAME = 20
_CLOSE_TO_OPEN = {"）": "（", ")": "("}


def _is_zh_name_char(ch: str) -> bool:
    return bool(_CJK_RE.match(ch)) or (ch.isascii() and (ch.isalnum() or ch == "&")) \
        or ch in "·‧・"


def _walk_left(text: str, end: int) -> int:
    """由後綴開頭向左行，直到標點、空白或者長度上限。括號（地區）一齊收。"""
    i = end
    while i > 0 and end - i < _MAX_ZH_NAME:
        ch = text[i - 1]
        if ch in _CLOSE_TO_OPEN:
            j = text.rfind(_CLOSE_TO_OPEN[ch], max(0, i - 14), i - 1)
            inner = text[j + 1 : i - 1] if j >= 0 else ""
            if not inner or not all(_is_zh_name_char(c) for c in inner):
                break
            i = j
            continue
        if not _is_zh_name_char(ch):
            break
        i -= 1
    return i


def _trim_zh_core(raw: str) -> str:
    # 1) 喺最後一個邊界詞之後切。切完唔夠兩個字就唔係公司名
    #   （「及該集團」→「該」→ 唔遮）
    cut = 0
    for tok in _ZH_BOUNDARIES:
        idx = raw.rfind(tok)
        if idx >= 0:
            cut = max(cut, idx + len(tok))
    core = raw[cut:]
    # 2) 剝走最左邊嘅限定詞
    stripped = True
    while stripped:
        stripped = False
        for tok in _ZH_DETERMINERS:
            if core.startswith(tok) and len(core) - len(tok) >= 2:
                core = core[len(tok):]
                stripped = True
                break
    while core[:1] in ("(", "（"):   # 括號唔可以做公司名開頭
        close = core.find("）" if core[0] == "（" else ")")
        core = core[close + 1:] if close >= 0 else core[1:]
    return core


def _is_generic(core: str) -> bool:
    rest = core
    changed = True
    while changed and rest:
        changed = False
        for word in _ZH_GENERIC:
            if rest.endswith(word):
                rest = rest[: -len(word)]
                changed = True
                break
    return rest == "" or rest in _ZH_GENERIC_LEFTOVER


def _zh_companies(text: str) -> list[RuleHit]:
    hits = []
    for m in _ZH_SUFFIX_RE.finditer(text):
        begin = _walk_left(text, m.start())
        core = _trim_zh_core(text[begin : m.start()])
        if len(core) < 2 or _is_generic(core):
            continue
        hits.append(RuleHit(m.start() - len(core), m.end(), "ORGANIZATION", "zh_company"))
    return hits


# ===========================================================================
# 英文公司名
# ===========================================================================
_EN_TOKEN_RE = re.compile(
    r"Co\.,?[ \t]*Ltd\.?|Co\.,?[ \t]*Limited|Pte\.?[ \t]+Ltd\.?|Pty\.?[ \t]+Ltd\.?"
    r"|Sdn\.?[ \t]+Bhd\.?|L\.L\.[CP]\.|S\.A\.|N\.V\.|B\.V\."
    r"|[A-Za-z0-9][A-Za-z0-9&'’\-]*\.?|&"
)
_EN_SUFFIX_WORDS = {
    "limited", "ltd", "inc", "incorporated", "llc", "llp", "plc", "corp",
    "corporation", "holdings", "group", "gmbh", "ag", "co",
}
_EN_CONNECTORS = {"and", "&", "of", "the", "de", "du", "la", "von", "van", "der"}
_EN_ABBREVIATIONS = {"st", "mt", "co", "no"}  # 呢啲後面有點唔代表句子完結
_EN_STOP = {
    "the", "this", "that", "these", "those", "each", "every", "any", "all", "such",
    "said", "other", "our", "your", "its", "their", "his", "her", "a", "an", "and",
    "or", "of", "between", "to", "from", "by", "with", "for", "in", "on", "at",
    "party", "parties", "seller", "buyer", "vendor", "purchaser", "lessor", "lessee",
    "landlord", "tenant", "contractor", "client", "customer", "supplier", "company",
    "dear", "attention", "attn", "re", "name", "payee", "beneficiary", "messrs",
    "agreement", "contract", "whereas", "witness", "schedule", "appendix", "annex",
    "exhibit", "section", "clause", "article", "part", "note", "notes", "total",
    "payment", "payments", "invoice", "date", "signed", "if", "when", "where", "as",
    "upon", "under", "pursuant", "subject", "provided", "unless", "including",
    "terms", "conditions", "subsidiary", "subsidiaries", "parent", "holding",
}


def _en_kind(tok: str) -> str:
    """suffix | connector | name | other"""
    bare = tok.rstrip(".").lower()
    if tok.startswith(("Co.", "Pte", "Pty", "Sdn", "L.L.", "S.A.", "N.V.", "B.V.")) \
            and len(tok) > 3:
        return "suffix"
    if bare in _EN_SUFFIX_WORDS and (tok[0].isupper() or bare in {"plc"}):
        return "suffix"
    if tok in _EN_CONNECTORS:
        return "connector"
    if tok[0].isupper() or tok[0].isdigit():
        return "name"
    return "other"


def _ends_sentence(tok: str, kind: str) -> bool:
    return tok.endswith(".") and kind != "suffix" \
        and tok.rstrip(".").lower() not in _EN_ABBREVIATIONS


def _en_runs(text: str) -> list[list[tuple[int, int, str, str]]]:
    """將連續嘅大楷詞／連接詞／後綴砌成一段段。"""
    runs: list[list[tuple[int, int, str, str]]] = []
    current: list[tuple[int, int, str, str]] = []
    prev_end = None
    for m in _EN_TOKEN_RE.finditer(text):
        tok = m.group(0)
        kind = _en_kind(tok)
        gap = text[prev_end : m.start()] if prev_end is not None else ""
        joinable = (
            current
            and kind != "other"
            and (re.fullmatch(r"[ \t]+", gap)
                 or (kind == "suffix" and re.fullmatch(r",[ \t]*", gap)))
            and not _ends_sentence(current[-1][2], current[-1][3])
        )
        if not joinable:
            if current:
                runs.append(current)
            current = []
        if kind != "other":
            current.append((m.start(), m.end(), tok, kind))
        prev_end = m.end()
    if current:
        runs.append(current)
    return runs


def _en_companies(text: str) -> list[RuleHit]:
    hits = []
    for run in _en_runs(text):
        seg_start = 0
        i = 0
        while i < len(run):
            if run[i][3] != "suffix":
                i += 1
                continue
            j = i
            while j + 1 < len(run) and run[j + 1][3] == "suffix":
                j += 1
            seg = run[seg_start : j + 1]
            # 剝走開頭嘅「The／This／Party」等
            k = 0
            while k < len(seg) and (
                seg[k][2].rstrip(".").lower() in _EN_STOP or seg[k][3] == "connector"
            ):
                k += 1
            body = seg[k:]
            if any(t[3] == "name" for t in body):
                start = body[0][0]
                end, last = run[j][1], run[j][2]
                if last.endswith(".") and last.rstrip(".").lower() not in {
                    "ltd", "inc", "corp", "co", "bhd"
                }:
                    end -= 1  # 句號唔屬於公司名
                hits.append(RuleHit(start, end, "ORGANIZATION", "en_company"))
            # 「Alpha Co and Beta Ltd」：後綴後面嘅連接詞係分隔，唔係名嘅一部分
            seg_start = j + 1
            while seg_start < len(run) and run[seg_start][3] == "connector":
                seg_start += 1
            i = seg_start
    return hits


# ===========================================================================
# 稱謂人名
# ===========================================================================
# 常見姓氏（刻意剔走「公」「司」「有」「單」「車」「時」「明」等同時係常用字、
# 會令規則向左食多咗字嘅罕見姓）
_SURNAMES = _chars_with_simplified(
    "陳李張黃王劉林吳梁楊何鄭趙周徐孫馬朱胡郭羅高鄧蕭曾謝葉馮蔡許盧潘余唐鍾鐘"
    "杜袁蔣莫譚麥彭江方姚程戴丁沈范傅魏呂崔任盛柯甘侯邱丘石金文古區歐關冼岑霍"
    "嚴雷薛龍賴韓邵孔毛姜尹萬顏田白章夏熊秦陸史汪洪湯康賀武易喬段鮑伍簡溫符祝"
    "卓翁衛沙舒聶樊鄒屈項苗包宋董于鄺黎凌尤費齊葛柳倪殷邢左季寧戚鄔顧孟穆湛禹"
    "狄米貝臧龐紀阮藍閔席賈路婁童梅駱虞管裴榮甄靳焦巫谷詹龔冉申桂牛尚莊柴瞿閻"
    "廖庾耿匡寇冷辛饒游竺岳佘佟喻涂練植招鄢韋蘇魯雲蒲談茅鞠景晏聞翟欒薄卜卞向"
    "祁刁危晉艾姬"
)
_COMPOUND_SURNAMES = frozenset(_with_simplified([
    "歐陽", "司徒", "上官", "司馬", "諸葛", "東方", "夏侯", "皇甫", "公孫", "慕容",
    "令狐", "端木", "尉遲", "長孫", "南宮", "西門", "獨孤", "軒轅", "呼延", "宇文",
]))
# 姓氏之後跟住呢啲字，就唔係名（「位」「個」：各位先生、呢個小姐）
_NOT_IN_GIVEN_NAME = _chars_with_simplified(
    "係嘅咗喺嗰呢啲哋乜嘢睇話講的了是着在和與及或位個們等各這那其該此本貴請由向致"
    "對給為被把將從於"
)
# 有呢啲稱謂先當人名。「經理」「律師」「董事」唔放：「高級經理」「項目經理」
#「董事會主席」嘅第一個字都係姓氏，會被當成人名。
_ZH_HONORIFIC_RE = re.compile("先生|小姐|女士|太太|夫人")
# 單名嘅名字本身係大姓，多數係「對方陳先生」呢類，唔係「方陳」
_TOP_SURNAMES = _chars_with_simplified("陳李張黃王劉林吳梁楊何鄭趙周徐孫馬朱胡郭羅")


def _zh_titled_names(text: str) -> list[RuleHit]:
    hits = []
    for m in _ZH_HONORIFIC_RE.finditer(text):
        h = m.start()
        for k in (2, 1):
            g0 = h - k
            if g0 < 1:
                continue
            given = text[g0:h]
            if not all(_CJK_RE.match(c) and c not in _NOT_IN_GIVEN_NAME for c in given):
                continue
            if k == 1 and given in _TOP_SURNAMES:
                continue
            if g0 >= 2 and text[g0 - 2 : g0] in _COMPOUND_SURNAMES:
                start = g0 - 2
            elif text[g0 - 1] in _SURNAMES:
                start = g0 - 1
            else:
                continue
            hits.append(RuleHit(start, h, "PERSON", "zh_titled_name"))
            break
    return hits


_EN_TITLED_RE = re.compile(
    r"(?<![A-Za-z])(?:Mr|Ms|Mrs|Miss|Mdm|Madam|Dr|Prof|Sir|Dame)\.?[ \t]+"
    r"(?:(?P<en>[A-Z][a-zA-Z'’\-]+(?:[ \t]+[A-Z][a-zA-Z'’\-]+){0,3})"
    rf"|(?P<zh>[{_CJK}]{{2,4}})(?![{_CJK}]))"
)


def _en_titled_names(text: str) -> list[RuleHit]:
    hits = []
    for m in _EN_TITLED_RE.finditer(text):
        group = "en" if m.group("en") else "zh"
        hits.append(RuleHit(m.start(group), m.end(group), "PERSON", "en_titled_name"))
    return hits


# ===========================================================================
def find_rule_spans(text: str) -> list[RuleHit]:
    """所有內建規則嘅命中（未消解重疊；交俾 ``resolve_overlaps``）。"""
    if not text:
        return []
    hits = (
        _zh_companies(text)
        + _en_companies(text)
        + _zh_titled_names(text)
        + _en_titled_names(text)
    )
    return sorted(hits, key=lambda h: (h.start, h.end))


class BuiltinRuleRecognizer(EntityRecognizer):
    """將 :func:`find_rule_spans` 包成 Presidio recognizer。"""

    def __init__(self, supported_language: str = "zh") -> None:
        super().__init__(
            supported_entities=["ORGANIZATION", "PERSON"],
            name=RULE_RECOGNIZER_NAME,
            supported_language=supported_language,
        )

    def load(self) -> None:  # 冇模型要載入
        return None

    def analyze(self, text, entities, nlp_artifacts=None):  # noqa: D401
        results = []
        for hit in find_rule_spans(text):
            if hit.entity_type not in entities:
                continue
            results.append(
                RecognizerResult(
                    entity_type=hit.entity_type,
                    start=hit.start,
                    end=hit.end,
                    score=hit.score,
                    recognition_metadata={
                        RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                        RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                    },
                )
            )
        return results
