"""自訂 recognizer：邊界感知 regex + 繁簡變體。"""

import re

from dm.engine.recognizers import build_term_regex, build_custom_recognizers, term_variants


class TestBuildTermRegex:
    def test_cjk_term_needs_no_boundary(self):
        """中文冇 word delimiter，所以唔可以要求前後係非文字字元。

        Presidio 原生 deny_list 就係喺呢度失效：佢生成
        ``(?:^|(?<=\\W))(詞)(?:(?=\\W)|$)``，喺「由陳大文主任」入面
        前後都係 CJK（即 ``\\w``），完全 match 唔到。
        """
        pattern = re.compile(build_term_regex("陳大文"))
        assert pattern.search("本次審計由陳大文主任負責")

    def test_ascii_term_gets_boundary_guard(self):
        pattern = re.compile(build_term_regex("V1"))
        assert pattern.search("V1廠區有問題")      # CJK 緊貼 → 應該中
        assert not pattern.search("型號 V12 唔關事")  # ASCII 延伸 → 唔應該中

    def test_mixed_term(self):
        pattern = re.compile(build_term_regex("Ming哥"))
        assert pattern.search("同Ming哥傾過")


class TestTermVariants:
    def test_traditional_term_gets_simplified_variant(self):
        """字典多數用繁體寫，但偵測喺簡體文本上做，所以兩個都要生成。"""
        variants = term_variants("鴻運電子有限公司")
        assert "鴻運電子有限公司" in variants
        assert "鸿运电子有限公司" in variants

    def test_ascii_term_has_single_variant(self):
        assert term_variants("Prime Circuit") == ["Prime Circuit"]


class TestBuildCustomRecognizers:
    def test_builds_from_config(self, recognizers):
        bundle = build_custom_recognizers(
            recognizers.term_lists, recognizers.patterns, recognizers.amount_patterns
        )
        assert bundle.recognizers
        assert "VENDOR" in bundle.entity_types
        assert "HK_ID" in bundle.entity_types

    def test_amount_patterns_off_by_default(self, recognizers):
        off = build_custom_recognizers(
            recognizers.term_lists, recognizers.patterns, recognizers.amount_patterns,
            include_amounts=False,
        )
        on = build_custom_recognizers(
            recognizers.term_lists, recognizers.patterns, recognizers.amount_patterns,
            include_amounts=True,
        )
        assert "AMOUNT" not in off.entity_types
        assert "AMOUNT" in on.entity_types
