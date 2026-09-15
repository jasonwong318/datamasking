"""繁簡正規化同 vault key 正規化。"""

import pytest

from dm.engine.zh_normalize import normalize_key, to_simplified


class TestToSimplified:
    def test_traditional_converts_and_stays_aligned(self):
        text = "本次審計由陳大文主任負責，訪談鴻運電子有限公司。"
        result = to_simplified(text)
        assert result.aligned
        assert not result.degraded
        # offset 對齊係整個設計嘅前提：偵測喺簡體上做，結果套返繁體原文
        assert len(result.text) == len(text)
        assert result.text.startswith("本次审计由陈大文")

    def test_already_simplified_is_unchanged(self):
        text = "本次审计由陈大文主任负责。"
        result = to_simplified(text)
        assert result.text == text
        assert result.aligned

    def test_mixed_and_ascii_preserved(self):
        text = "Vendor 鴻運電子 PO-2025-00147"
        result = to_simplified(text)
        assert result.aligned
        assert "PO-2025-00147" in result.text
        assert len(result.text) == len(text)

    @pytest.mark.parametrize("text", ["", "   ", "12345", "abc"])
    def test_edge_cases(self, text):
        assert to_simplified(text).aligned


class TestNormalizeKey:
    @pytest.mark.parametrize(
        "a,b",
        [
            ("陳大文", "陈大文"),          # 繁簡
            ("陳大文", " 陳 大文 "),        # 空白
            ("ABC Ltd", "abc  ltd"),      # 大小寫 + 空白
            ("Ａ１２３", "A123"),           # 全形半形
            ("9123 4567", "91234567"),    # 電話分隔
        ],
    )
    def test_variants_collapse_to_same_key(self, a, b):
        assert normalize_key(a) == normalize_key(b)

    def test_distinct_entities_stay_distinct(self):
        assert normalize_key("陳大文") != normalize_key("陳大明")

    def test_empty(self):
        assert normalize_key("") == ""
