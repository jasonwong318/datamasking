"""自訂 recognizer 建構（第二層：公司專屬字典）。

關鍵實作細節：Presidio 原生 deny_list 對中文失效
------------------------------------------------
``PatternRecognizer(deny_list=[...])`` 內部生成嘅 regex 係::

    (?:^|(?<=\\W))(詞1|詞2)(?:(?=\\W)|$)

即係要求詞語**前後必須係非文字字元**。呢個假設喺英文成立（有空格），
但中文冇分隔符：「由陳大文主任」入面「由」同「主」都係 ``\\w``，
所以 **完全 match 唔到**。實測連 ASCII 嘅「V1廠區」都中唔到
（因為「廠」係 ``\\w``）。

解決：本 module 嘅 :func:`build_term_regex` 自己生成**邊界感知** regex——
只喺 ASCII 端加 lookaround，CJK 端唔加。咁樣：

    「V1廠區」  → 中          （CJK 端唔需要邊界）
    「V12」     → 唔中        （ASCII 端有 lookaround，防止部分匹配）
    「由陳大文主任」→ 中
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from presidio_analyzer import Pattern, PatternRecognizer

from dm.engine.zh_normalize import to_simplified

# 自訂 recognizer 嘅優先級。重疊消解時（長度相同）字典 > 內建規則 > NER。
CUSTOM_TIER = 100
RULE_TIER = 75     # dm/engine/builtin_rules.py：後綴／稱謂錨定，唔係公司已知事實
NER_TIER = 50

_ASCII_WORD = re.compile(r"[A-Za-z0-9_]")


def build_term_regex(term: str) -> str:
    """將一個詞轉成邊界感知 regex。

    ASCII 開頭／結尾先加 lookaround（避免 ``V1`` 誤配 ``V12``）；
    CJK 開頭／結尾唔加（中文冇 word boundary 概念）。
    """
    if not term:
        raise ValueError("term 不可為空")
    body = re.escape(term)
    left = r"(?<![A-Za-z0-9_])" if _ASCII_WORD.match(term[0]) else ""
    right = r"(?![A-Za-z0-9_])" if _ASCII_WORD.match(term[-1]) else ""
    return f"{left}{body}{right}"


def term_variants(term: str) -> list[str]:
    """回傳一個詞嘅所有需要配對嘅寫法（原文 + 簡體）。

    **點解需要呢個**：偵測流程會先將文本轉成簡體先跑分析
    （見 ``dm/engine/zh_normalize``），但你喺 YAML 入面寫嘅
    名單多數係繁體。如果只用原文生成 regex，繁體詞就完全配對唔到
    簡體化之後嘅文本 —— 即係你成個公司字典靜靜地失效。

    所以每個詞都同時生成「原文」同「簡體」兩個變體。
    兩者相同時自動去重。offset 對齊由 t2s 逐字保證，所以安全。
    """
    variants = [term]
    simplified = to_simplified(term)
    if simplified.aligned and simplified.text != term:
        variants.append(simplified.text)
    return list(dict.fromkeys(variants))


@dataclass(frozen=True)
class CustomRecognizerBundle:
    """建構好嘅自訂 recognizer，連埋方便查詢嘅 metadata。"""

    recognizers: list[PatternRecognizer]
    entity_types: list[str]
    names: frozenset[str]              # 所有自訂 recognizer 名
    term_names: frozenset[str]         # 當中屬於**精準名單**嗰啲
    term_index: dict[str, list[str]]   # entity_type → 原始詞表（供後掃驗證重用）

    def is_custom(self, recognizer_name: str | None) -> bool:
        return bool(recognizer_name) and recognizer_name in self.names

    def is_exact_term(self, recognizer_name: str | None) -> bool:
        """係咪來自精準名單（term_lists），而唔係 regex 規則。

        兩者信心程度差好遠：精準名單係公司明確寫低嘅已知實體，
        regex 只係模式猜測。Markdown code block 保護就靠呢個分界——
        code block 入面嘅 ``V1`` 應該當程式識別碼放過，
        但 code block 入面嘅「陳大文」照樣係洩漏。
        """
        return bool(recognizer_name) and recognizer_name in self.term_names


def _make_term_recognizer(spec: dict[str, Any], language: str) -> PatternRecognizer:
    entity_type = spec["entity_type"]
    terms = [t for t in (spec.get("terms") or []) if str(t).strip()]
    if not terms:
        raise ValueError(f"term_list {entity_type} 冇任何 terms")
    score = float(spec.get("score", 1.0))
    # 長詞行先，確保「鴻運電子有限公司」唔會被「鴻運電子」搶先配對
    terms = sorted({str(t).strip() for t in terms}, key=len, reverse=True)
    # 每個詞展開成「原文 + 簡體」變體，去重後保持長詞優先
    expanded: list[str] = []
    for t in terms:
        expanded.extend(term_variants(t))
    expanded = sorted(dict.fromkeys(expanded), key=len, reverse=True)
    patterns = [
        Pattern(name=f"{entity_type}_term_{i}", regex=build_term_regex(t), score=score)
        for i, t in enumerate(expanded)
    ]
    return PatternRecognizer(
        supported_entity=entity_type,
        name=f"custom_terms::{entity_type}",
        patterns=patterns,
        context=_expand_context(spec.get("context")),
        supported_language=language,
    )


def _expand_context(context: Any) -> list[str]:
    """context 詞同樣要展開簡體變體，否則簡體化後嘅文本提升唔到分數。"""
    out: list[str] = []
    for c in context or []:
        out.extend(term_variants(str(c)))
    return list(dict.fromkeys(out))


def _make_pattern_recognizer(spec: dict[str, Any], language: str) -> PatternRecognizer:
    entity_type = spec["entity_type"]
    raw_patterns = spec.get("patterns") or []
    if not raw_patterns:
        raise ValueError(f"pattern {entity_type} 冇任何 patterns")
    patterns = []
    for i, p in enumerate(raw_patterns):
        regex = p["regex"]
        try:
            re.compile(regex)
        except re.error as exc:
            raise ValueError(
                f"{entity_type} 嘅 regex 語法錯誤：{regex!r} → {exc}"
            ) from exc
        patterns.append(
            Pattern(
                name=p.get("name", f"{entity_type}_{i}"),
                regex=regex,
                score=float(p.get("score", 0.8)),
            )
        )
    return PatternRecognizer(
        supported_entity=entity_type,
        name=f"custom_pattern::{entity_type}",
        patterns=patterns,
        context=_expand_context(spec.get("context")),
        supported_language=language,
    )


def build_custom_recognizers(
    term_lists: Iterable[dict[str, Any]],
    patterns: Iterable[dict[str, Any]],
    amount_patterns: Iterable[dict[str, Any]] = (),
    *,
    language: str = "zh",
    include_amounts: bool = False,
) -> CustomRecognizerBundle:
    """由 YAML 設定建構所有自訂 recognizer。"""
    recognizers: list[PatternRecognizer] = []
    entity_types: list[str] = []
    term_index: dict[str, list[str]] = {}
    term_names: list[str] = []

    for spec in term_lists:
        rec = _make_term_recognizer(spec, language)
        recognizers.append(rec)
        term_names.append(rec.name)
        entity_types.append(spec["entity_type"])
        term_index.setdefault(spec["entity_type"], []).extend(
            str(t).strip() for t in (spec.get("terms") or []) if str(t).strip()
        )

    for spec in patterns:
        rec = _make_pattern_recognizer(spec, language)
        recognizers.append(rec)
        entity_types.append(spec["entity_type"])

    if include_amounts:
        for spec in amount_patterns:
            rec = _make_pattern_recognizer(spec, language)
            recognizers.append(rec)
            entity_types.append(spec["entity_type"])

    return CustomRecognizerBundle(
        recognizers=recognizers,
        entity_types=list(dict.fromkeys(entity_types)),
        names=frozenset(r.name for r in recognizers),
        term_names=frozenset(term_names),
        term_index=term_index,
    )
