"""偵測層：組裝 Presidio AnalyzerEngine + 重疊消解 + 門檻分流。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from dm.config import RecognizerConfig, Settings
from dm.engine.nlp import create_nlp_engine, model_install_command, model_installed
from dm.engine.builtin_rules import RULE_RECOGNIZER_NAME, BuiltinRuleRecognizer
from dm.engine.recognizers import (
    CUSTOM_TIER,
    NER_TIER,
    RULE_TIER,
    CustomRecognizerBundle,
    build_custom_recognizers,
    build_term_regex,
    term_variants,
)
from dm.engine.zh_normalize import normalize_key, to_simplified
from dm.offline import harden

harden()

from presidio_analyzer import AnalyzerEngine, RecognizerResult  # noqa: E402
from presidio_analyzer.predefined_recognizers import (  # noqa: E402
    CreditCardRecognizer,
    PhoneRecognizer,
)

# 重疊且分數／tier 都相同時嘅打和規則：愈前愈優先
# 大中華區電話區碼。Presidio 嘅 PhoneRecognizer 預設只認
# ("US","GB","DE","FR","IL","IN","CA","BR")——香港同中國都唔喺入面，
# 所以裸嘅本地號碼（91234567、13812345678）會完全漏報。
PHONE_REGIONS = ("HK", "CN", "MO", "TW", "SG", "GB", "US")

ENTITY_PRIORITY = [
    "HK_ID", "CN_ID", "USCC", "BANK_ACCOUNT", "EMPLOYEE_ID", "CONTRACT_NO",
    "EMAIL_ADDRESS", "CREDIT_CARD", "PHONE_NUMBER", "PHONE_LOCAL",
    "IBAN_CODE", "IP_ADDRESS", "CRYPTO", "MAC_ADDRESS",
    "EMPLOYEE", "VENDOR", "DEPARTMENT", "SITE_CODE", "SITE_NAME",
    "PERSON", "ORGANIZATION", "LOCATION",
    "AMOUNT", "MONEY", "DATE_TIME", "URL", "NRP",
]
_PRIORITY_INDEX = {e: i for i, e in enumerate(ENTITY_PRIORITY)}

# NER 切錯詞過濾
# ---------------------------------------------------------------------------
# 實測個案：「李小明話呢張單係順昌精密開嘅」被切出「張單係」當成 PERSON
#（「張」係常見姓氏，所以模型以為係人名）。呢個唔單止係誤報，
# 仲會將原文語意搞到亂晒，令收到文件嘅 AI 讀唔明。
#
# **只放永遠唔會出現喺人名／公司名入面嘅字詞。** 曾經放過「有」「曾」「會」
# 「可」「和」「所」等單字，結果「XX科技有限公司」「曾志偉」「香港總商會」
# 全部被當成切錯詞掉咗——成個公司名漏遮，淨係遮到入面嘅地名。
# 寧願留低少少誤報，都唔可以誤殺真名（漏遮 = 外洩）。
_FUNCTION_CHARS = set("係嘅咗喺嗰呢啲哋乜嘢睇話话講讲的了是着者")  # 者：受訪者、使用者
_FUNCTION_PHRASES = (
    "因為", "因为", "所以", "如果", "雖然", "虽然", "沒有", "没有", "可以",
    "應該", "应该", "曾經", "曾经", "已經", "已经", "而且", "但係", "但是",
    "點解", "点解", "或者", "還是", "还是", "就係", "就是", "唔係", "不是",
    "不過", "不过",
)

# 英文名入面可以係細楷嘅連接詞（Bank of China、Ernst & Young、Van der Berg）
_LOWERCASE_NAME_PARTS = {
    "of", "and", "the", "de", "du", "da", "di", "del", "della", "dos", "das",
    "van", "von", "der", "den", "la", "le", "bin", "binti", "al", "el", "y",
}
_LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
_LATIN_WORD_2 = re.compile(r"[A-Za-z]{2,}")
# 英文模型成日將貨幣代碼當機構名（「HKD 1,280,000」→ ORGANIZATION），
# 遮咗就睇唔到幣種
_NOT_NAMES = {
    "HKD", "USD", "RMB", "CNY", "EUR", "GBP", "JPY", "SGD", "AUD", "CAD", "CHF",
    "MOP", "TWD", "NTD", "KRW", "INR", "MYR", "THB", "NZD", "HK$", "US$", "RM",
}
_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")

# 呢啲類型先至需要做過濾（自訂字典嘅嘢從來唔過濾）
_FILTERED_NER_TYPES = {"PERSON", "ORGANIZATION", "LOCATION", "NRP"}


def looks_like_bad_ner_span(entity_type: str, text: str) -> bool:
    """判斷一個 NER 結果係咪明顯切錯詞。"""
    if entity_type not in _FILTERED_NER_TYPES:
        return False
    if any(ch in _FUNCTION_CHARS for ch in text):
        return True
    if any(p in text for p in _FUNCTION_PHRASES):
        return True
    if _CJK.search(text):
        # 有中文字嘅唔用英文規則判斷：「陳大文 stored」掉咗會連陳大文一齊漏
        return False
    if any(tok.strip(".,;:()") in _NOT_NAMES for tok in text.split()):
        return True   # 「HKD」「HKD 1,280,000」都唔係名
    # 純英文：中文模型成日將英文句子當人名
    #（「The first instalment of HKD 384,000」→ PERSON，連金額一齊遮）。
    # 真名每個字都係大楷開頭，除咗 of／and 呢類連接詞。
    for word in _LATIN_WORD.findall(text):
        if word[0].islower() and word.lower() not in _LOWERCASE_NAME_PARTS:
            return True
    if entity_type == "PERSON" and any(ch.isdigit() for ch in text):
        return True
    return False


@dataclass
class Detection:
    """一個偵測結果（offset 已對齊**原文**）。"""

    start: int
    end: int
    entity_type: str
    score: float
    text: str            # 原文 surface form（未正規化）
    recognizer: str
    tier: int            # CUSTOM_TIER = 公司字典；NER_TIER = 模型推測
    exact_term: bool = False   # 來自精準名單（term_lists）而唔係 regex
    decision: str = "mask"   # mask | hold | skip

    @property
    def is_custom(self) -> bool:
        return self.tier >= CUSTOM_TIER

    @property
    def length(self) -> int:
        return self.end - self.start


class MaskingAnalyzer:
    """封裝 Presidio，對外只提供「俾我一段文字、還我 Detection 清單」。"""

    def __init__(
        self,
        settings: Settings,
        recognizer_config: RecognizerConfig,
    ) -> None:
        self.settings = settings
        self.policy = settings.policy

        # 使用者要知道嘅狀況（例如英文模型未安裝），CLI／GUI 會顯示
        self.notices: list[str] = []

        # 語言：主語言（中文）+ 英文模型（有裝先用；冇裝就退回中文模型 + 規則）
        self.languages = [settings.language]
        extra_models: tuple[tuple[str, str], ...] = ()
        if self.policy.english_ner and settings.language != "en":
            en_model = settings.en_model_name
            if model_installed(en_model):
                self.languages.append("en")
                extra_models = (("en", en_model),)
            else:
                self.notices.append(
                    f"未安裝英文模型 {en_model}：英文內容只靠內建規則同公司字典，"
                    f"可能漏遮英文人名／公司名。安裝方法：{model_install_command(en_model)}"
                )

        # Presidio 嘅 recognizer 係按語言註冊嘅：字典同 regex 要每個語言都加，
        # 否則純英文段落（只跑英文模型）嘅字典會靜靜失效
        bundles = [
            build_custom_recognizers(
                recognizer_config.term_lists,
                recognizer_config.patterns,
                recognizer_config.amount_patterns,
                language=lang,
                include_amounts=self.policy.mask_amounts,
            )
            for lang in self.languages
        ]
        self.custom: CustomRecognizerBundle = bundles[0]

        nlp_engine = create_nlp_engine(settings.model_name, settings.language, extra_models)
        self.engine = AnalyzerEngine(
            nlp_engine=nlp_engine,
            supported_languages=list(self.languages),
            default_score_threshold=0.0,   # 門檻由我哋自己嘅 policy 控制
        )
        self._install_regional_phone_recognizer()

        for bundle in bundles:
            for rec in bundle.recognizers:
                self.engine.registry.add_recognizer(rec)
        if self.policy.builtin_rules:
            for lang in self.languages:
                self.engine.registry.add_recognizer(
                    BuiltinRuleRecognizer(supported_language=lang)
                )

        # 要偵測嘅 entity type = 內建 + 自訂（+ 金額，如果開咗）
        entities = list(settings.entities)
        if self.policy.mask_dates:
            entities += settings.date_entities
        else:
            entities = [e for e in entities if e not in settings.date_entities]
        if self.policy.mask_amounts:
            entities += settings.amount_entities
        entities += self.custom.entity_types
        self.entities = list(dict.fromkeys(entities))

        # allow list：正規化後比對，令「聯絡」同「联络」都擋得住
        self._never_mask = {normalize_key(t) for t in settings.never_mask if t}

        # 統計：有幾多段文字因為繁簡轉換退化
        self.degraded_segments = 0
        # 統計：有幾多個 NER 結果因為明顯切錯詞而被掉
        self.filtered_bad_spans = 0

    # ------------------------------------------------------------------
    def _install_regional_phone_recognizer(self) -> None:
        """換走預設 PhoneRecognizer，改用認得香港／中國號碼嗰個。

        實測（未修復前）::

            "手機 +852 9123 4567"   → 揪到（有國際碼）
            "聯絡電話 91234567"      → 漏報
            "電話：(852) 2345 6789"  → 漏報
            "內地聯絡 13812345678"   → 漏報

        訪談記錄入面絕大部分電話都係裸本地號碼，所以呢個預設值
        對香港審計場景嚟講係一個嚴重嘅漏報缺口。
        """
        registry = self.engine.registry
        registry.recognizers = [
            r for r in registry.recognizers if not isinstance(r, PhoneRecognizer)
        ]
        for lang in self.languages:
            registry.add_recognizer(
                PhoneRecognizer(
                    supported_language=lang,
                    supported_regions=PHONE_REGIONS,
                    context=["電話", "电话", "手機", "手机", "聯絡", "联络", "傳真",
                             "传真", "phone", "mobile", "tel", "contact"],
                )
            )

        # Presidio 唔會自動將 CreditCardRecognizer 註冊去中文，
        # 但報銷單、差旅費審計成日會見到卡號，所以明確加返。
        #
        # 注意：要用 get_recognizers(language=...) 檢查，唔可以用
        # registry.recognizers——後者包含所有語言嘅 recognizer，
        # 用佢檢查會永遠命中，結果中文版本從來冇加入過。
        zh_entities = {
            e
            for r in registry.get_recognizers(language=self.settings.language,
                                              all_fields=True)
            for e in r.supported_entities
        }
        if "CREDIT_CARD" not in zh_entities:
            registry.add_recognizer(
                CreditCardRecognizer(
                    supported_language=self.settings.language,
                    context=["信用卡", "卡號", "卡号", "card", "visa", "master"],
                )
            )

    # ------------------------------------------------------------------
    def analyze(self, text: str) -> list[Detection]:
        """偵測一段文字，回傳已消解重疊、已分流決定嘅 Detection 清單。"""
        if not text or not text.strip():
            return []

        # 1) 繁 → 簡（offset 保證對齊，所以可以直接套返原文）
        probe = text
        if self.policy.traditional_to_simplified:
            norm = to_simplified(text)
            if norm.degraded:
                self.degraded_segments += 1
            if norm.aligned:
                probe = norm.text

        # 2) 跑 Presidio：按內容揀語言
        #    有中文 → 中文模型；有英文字 → 英文模型；兩樣都有 → 兩個都跑
        #    （重疊交俾 resolve_overlaps 消解）。冇英文模型就全部跑中文。
        has_cjk = bool(_CJK.search(text))
        run_en = "en" in self.languages and bool(_LATIN_WORD_2.search(text))
        raw: list[RecognizerResult] = []
        if has_cjk or not run_en:
            raw += self.engine.analyze(
                text=probe, language=self.settings.language, entities=self.entities
            )
        if run_en:
            for r in self.engine.analyze(text=text, language="en", entities=self.entities):
                rec_name = (r.recognition_metadata or {}).get("recognizer_name", "")
                # 英文模型唔識中文：佢喺中文字上面嘅結果係亂估
                if rec_name == "SpacyRecognizer" and _CJK.search(text[r.start:r.end]):
                    continue
                raw.append(r)

        # 3) RecognizerResult → Detection（text 一律取**原文**切片）
        candidates: list[Detection] = []
        for r in raw:
            surface = text[r.start : r.end]
            if not surface.strip():
                continue
            if normalize_key(surface) in self._never_mask:
                continue
            rec_name = (r.recognition_metadata or {}).get("recognizer_name", "")
            if self.custom.is_custom(rec_name):
                tier = CUSTOM_TIER
            elif rec_name == RULE_RECOGNIZER_NAME:
                tier = RULE_TIER
            else:
                tier = NER_TIER
            # 自訂字典同內建規則有自己嘅邊界處理，唔過濾；
            # NER 切錯詞（人名／公司名含虛詞）就掉咗佢
            if tier == NER_TIER and looks_like_bad_ner_span(r.entity_type, surface):
                self.filtered_bad_spans += 1
                continue
            candidates.append(
                Detection(
                    start=r.start,
                    end=r.end,
                    entity_type=r.entity_type,
                    score=float(r.score),
                    text=surface,
                    recognizer=rec_name,
                    tier=tier,
                    exact_term=self.custom.is_exact_term(rec_name),
                )
            )

        # 4) 低過 mask_floor 當噪音掉咗
        candidates = [c for c in candidates if c.score >= self.policy.mask_floor]

        # 5) 消解重疊
        resolved = resolve_overlaps(candidates)

        # 6) 按門檻分流決定
        for d in resolved:
            d.decision = self._decide(d)
        return resolved

    # ------------------------------------------------------------------
    def _decide(self, d: Detection) -> str:
        """決定一個 Detection 係遮、係留、定係要 abort。

        風險導向：低分嘅嘢**照遮**，但入覆核清單。
        寧願過度遮蔽（AI 準確度輕微下降），都唔好漏遮（資料外洩事故）。
        """
        if d.is_custom:
            return "mask"            # 公司已知事實，冇得拗
        if d.score >= self.policy.confident:
            return "mask"
        # mask_floor <= score < confident
        return "hold" if self.policy.low_score_policy == "hold" else "mask"

    # ------------------------------------------------------------------
    def is_low_confidence(self, d: Detection) -> bool:
        """係咪要入「疑似過度遮蔽」待覆核清單。

        **純粹睇分數**，唔理係字典定 NER。理由：

        * deny_list 嘅精準名單預設 1.0 分，唔會入清單——公司已知事實冇乜好拗
        * 但你自己寫嘅 regex 俾咗幾多分，就係你對佢嘅信心。裸 8 位數字
          嗰條 HK 電話 regex 只有 0.5 分，因為佢真係可能撞正發票號碼——
          呢種**正正就係最需要你人手覆核**嗰種，唔應該因為佢係「自訂」就豁免。

        咁樣 threshold 嘅語意就前後一致：``confident`` 以下一律要覆核。
        """
        return d.score < self.policy.confident


def resolve_overlaps(candidates: Iterable[Detection]) -> list[Detection]:
    """消解重疊偵測，回傳按 start 排序嘅不重疊清單。

    優先序（由高至低）：

    1. **長度** —— span 長者贏
    2. **tier** —— 自訂字典（公司已知事實）贏 NER（模型推測）
    3. **score** —— 分數高者贏
    4. **entity type 優先序表** —— 身份證類贏人名類
    5. **起始位置** —— 前者贏（保證結果穩定可重現）

    點解長度行先（呢個好重要）
    --------------------------
    本工具嘅控制目標係零漏報，所以兩個偵測重疊時，**遮得多嗰個先係安全嗰個**。

    實測個案：信用卡號「4111 1111 1111 1111」——

    * 內建 ``CreditCardRecognizer`` 揪到全串 19 個字元，1.0 分（有 Luhn 校驗）
    * 自訂香港電話 regex 揪到頭 9 個字元「4111 1111」，0.5 分

    如果「自訂永遠贏 NER」係絕對規則，就會揀咗電話嗰個，**卡號尾十個字元
    直接洩漏出去**。長度行先就避免咗呢種局部遮蔽。

    長度相同時（例如「鴻運電子有限公司」同時被 VENDOR 字典同 NER 嘅
    ORGANIZATION 揪到），先至輪到 tier 決定——公司字典贏，因為佢俾到
    更有意義嘅代號。
    """
    ordered = sorted(
        candidates,
        key=lambda d: (
            -d.length,
            -d.tier,
            -d.score,
            _PRIORITY_INDEX.get(d.entity_type, len(ENTITY_PRIORITY)),
            d.start,
        ),
    )
    accepted: list[Detection] = []
    for cand in ordered:
        if any(cand.start < a.end and a.start < cand.end for a in accepted):
            continue
        accepted.append(cand)
    return sorted(accepted, key=lambda d: d.start)


def force_whole_span(
    text: str, detections: list[Detection], entity_type: str
) -> list[Detection]:
    """令一段「一定要遮」嘅文字（例如批註作者名）必然被遮。

    * 去頭尾空白後嘅範圍如果有一個偵測啱啱好覆蓋晒（例如字典認得「陳大文」
      係 EMPLOYEE），就用返佢——咁 AI 先知批註人同正文嗰個人係同一個
    * 否則成段當 ``entity_type`` 遮：作者名按定義就係人名，單獨一個名
      NER 好易漏，唔可以靠偵測
    """
    stripped = text.strip()
    if not stripped:
        return []
    start = text.index(stripped)
    end = start + len(stripped)
    for d in detections:
        if d.start == start and d.end == end:
            d.decision = "mask"
            return [d]
    return [
        Detection(
            start=start,
            end=end,
            entity_type=entity_type,
            score=1.0,
            text=stripped,
            recognizer="forced",
            tier=CUSTOM_TIER,
            decision="mask",
        )
    ]


def forced_surfaces(
    planned: Iterable[tuple[object, list[Detection]]]
) -> dict[str, str]:
    """收集「一定要遮」嘅段落（``force_entity``）實際遮咗嘅寫法 → 類型。"""
    out: dict[str, str] = {}
    for seg, detections in planned:
        if getattr(seg, "force_entity", None):
            for d in detections:
                if len(d.text.strip()) >= 2:
                    out.setdefault(d.text, d.entity_type)
    return out


class TermSweeper:
    """「呢個檔案已經決定要遮」嘅寫法 → 搵返其他出現位置一齊遮。

    NER 係睇上下文嘅：同一個「信用期」可以喺 135 段認到、喺第 136 段漏咗；
    批註人名「Keith Lam」喺正文 NER 根本唔識。後掃驗證會將 vault 入面任何
    寫法嘅殘留當硬失敗，所以遮蔽嗰邊要先做一致性掃描：同一個寫法一律遮。

    所有詞砌成一條 regex（長詞優先），幾千個詞都只係掃一次。
    """

    def __init__(self, terms: dict[str, str]) -> None:
        self.types: dict[str, str] = {}
        for surface, entity_type in terms.items():
            for variant in term_variants(surface):
                self.types.setdefault(variant, entity_type)
        ordered = sorted(self.types, key=len, reverse=True)
        self.pattern = (
            re.compile("|".join(f"(?:{build_term_regex(v)})" for v in ordered))
            if ordered
            else None
        )

    def __bool__(self) -> bool:
        return self.pattern is not None

    def matches(
        self, text: str, existing: list[Detection], is_protected=None
    ) -> list[Detection]:
        """回傳新增嘅偵測。已有偵測覆蓋嘅位置唔重複加；同一範圍嘅 hold 就升級做 mask。"""
        if self.pattern is None:
            return []
        found: list[Detection] = []
        pos = 0
        while True:
            m = self.pattern.search(text, pos)
            if m is None:
                break
            start, end = m.start(), m.end()
            same = [d for d in existing if (d.start, d.end) == (start, end)]
            if same:  # 同一範圍已有偵測（可能係 hold／skip）→ 升級做 mask
                for d in same:
                    if d.decision != "mask":
                        d.decision = "mask"
                        d.entity_type = self.types[m.group(0)]
                pos = end
                continue
            # skip 嘅偵測唔會遮，唔可以擋住掃描
            clash = any(
                start < d.end and d.start < end
                for d in existing
                if d.decision != "skip"
            )
            if clash or (is_protected is not None and is_protected(start, end)):
                pos = start + 1  # 撞咗就喺入面再搵短啲嘅詞
                continue
            pos = end
            found.append(
                Detection(
                    start=start,
                    end=end,
                    entity_type=self.types[m.group(0)],
                    score=1.0,
                    text=m.group(0),
                    recognizer="consistency",
                    tier=CUSTOM_TIER,
                    decision="mask",
                )
            )
        return found
