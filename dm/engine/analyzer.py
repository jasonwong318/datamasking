"""偵測層：組裝 Presidio AnalyzerEngine + 重疊消解 + 門檻分流。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from dm.config import RecognizerConfig, Settings
from dm.engine.nlp import create_nlp_engine
from dm.engine.recognizers import (
    CUSTOM_TIER,
    NER_TIER,
    CustomRecognizerBundle,
    build_custom_recognizers,
)
from dm.engine.zh_normalize import normalize_key, to_simplified
from dm.offline import harden

harden()

from presidio_analyzer import AnalyzerEngine, RecognizerResult  # noqa: E402
from presidio_analyzer.predefined_recognizers import PhoneRecognizer  # noqa: E402

# 重疊且分數／tier 都相同時嘅打和規則：愈前愈優先
# 大中華區電話區碼。Presidio 嘅 PhoneRecognizer 預設只認
# ("US","GB","DE","FR","IL","IN","CA","BR")——香港同中國都唔喺入面，
# 所以裸嘅本地號碼（91234567、13812345678）會完全漏報。
PHONE_REGIONS = ("HK", "CN", "MO", "TW", "SG", "GB", "US")

ENTITY_PRIORITY = [
    "HK_ID", "CN_ID", "USCC", "BANK_ACCOUNT", "EMPLOYEE_ID", "CONTRACT_NO",
    "EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD", "IBAN_CODE", "IP_ADDRESS",
    "EMPLOYEE", "VENDOR", "DEPARTMENT", "SITE_CODE", "SITE_NAME",
    "PERSON", "ORGANIZATION", "LOCATION",
    "AMOUNT", "MONEY", "DATE_TIME", "URL", "NRP",
]
_PRIORITY_INDEX = {e: i for i, e in enumerate(ENTITY_PRIORITY)}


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

        self.custom: CustomRecognizerBundle = build_custom_recognizers(
            recognizer_config.term_lists,
            recognizer_config.patterns,
            recognizer_config.amount_patterns,
            language=settings.language,
            include_amounts=self.policy.mask_amounts,
        )

        nlp_engine = create_nlp_engine(settings.model_name, settings.language)
        self.engine = AnalyzerEngine(
            nlp_engine=nlp_engine,
            supported_languages=[settings.language],
            default_score_threshold=0.0,   # 門檻由我哋自己嘅 policy 控制
        )
        self._install_regional_phone_recognizer()

        for rec in self.custom.recognizers:
            self.engine.registry.add_recognizer(rec)

        # 要偵測嘅 entity type = 內建 + 自訂（+ 金額，如果開咗）
        entities = list(settings.entities)
        if self.policy.mask_amounts:
            entities += settings.amount_entities
        entities += self.custom.entity_types
        self.entities = list(dict.fromkeys(entities))

        # allow list：正規化後比對，令「聯絡」同「联络」都擋得住
        self._never_mask = {normalize_key(t) for t in settings.never_mask if t}

        # 統計：有幾多段文字因為繁簡轉換退化
        self.degraded_segments = 0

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
        registry.add_recognizer(
            PhoneRecognizer(
                supported_language=self.settings.language,
                supported_regions=PHONE_REGIONS,
                context=["電話", "电话", "手機", "手机", "聯絡", "联络", "傳真",
                         "传真", "phone", "mobile", "tel", "contact"],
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

        # 2) 跑 Presidio
        raw: list[RecognizerResult] = self.engine.analyze(
            text=probe, language=self.settings.language, entities=self.entities
        )

        # 3) RecognizerResult → Detection（text 一律取**原文**切片）
        candidates: list[Detection] = []
        for r in raw:
            surface = text[r.start : r.end]
            if not surface.strip():
                continue
            if normalize_key(surface) in self._never_mask:
                continue
            rec_name = (r.recognition_metadata or {}).get("recognizer_name", "")
            candidates.append(
                Detection(
                    start=r.start,
                    end=r.end,
                    entity_type=r.entity_type,
                    score=float(r.score),
                    text=surface,
                    recognizer=rec_name,
                    tier=CUSTOM_TIER if self.custom.is_custom(rec_name) else NER_TIER,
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
        """係咪要入「疑似過度遮蔽」待覆核清單。"""
        return not d.is_custom and d.score < self.policy.confident


def resolve_overlaps(candidates: Iterable[Detection]) -> list[Detection]:
    """消解重疊偵測，回傳按 start 排序嘅不重疊清單。

    優先序（由高至低）：

    1. **tier** —— 自訂 recognizer（公司已知事實）永遠贏 NER（模型推測）
    2. **score** —— 分數高者贏
    3. **長度** —— span 長者贏（「鴻運電子有限公司」贏「鴻運電子」）
    4. **entity type 優先序表** —— 身份證類贏人名類
    5. **起始位置** —— 前者贏（保證結果穩定可重現）
    """
    ordered = sorted(
        candidates,
        key=lambda d: (
            -d.tier,
            -d.score,
            -d.length,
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
