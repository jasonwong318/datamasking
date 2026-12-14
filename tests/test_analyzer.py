"""偵測層：重疊消解、門檻分流、誤報過濾。"""

import pytest

from dm.engine.analyzer import Detection, looks_like_bad_ner_span, resolve_overlaps
from dm.engine.recognizers import CUSTOM_TIER, NER_TIER, RULE_TIER


def _det(start, end, entity_type, score, tier=NER_TIER, text="x"):
    return Detection(start, end, entity_type, score, text, "r", tier)


class TestOverlapResolution:
    def test_custom_dictionary_beats_ner(self):
        """公司已知事實優先於模型推測。

        實測場景：香港身份證「A123456(7)」會被中文 NER 當成 PERSON（0.85 分），
        自訂 HK_ID regex 必須贏。
        """
        winner = resolve_overlaps([
            _det(0, 10, "PERSON", 0.85, NER_TIER),
            _det(0, 10, "HK_ID", 0.70, CUSTOM_TIER),
        ])
        assert [d.entity_type for d in winner] == ["HK_ID"]

    def test_higher_score_wins_within_same_tier(self):
        winner = resolve_overlaps([
            _det(0, 5, "PERSON", 0.40),
            _det(0, 5, "ORGANIZATION", 0.85),
        ])
        assert [d.entity_type for d in winner] == ["ORGANIZATION"]

    def test_longer_span_wins_on_equal_score(self):
        """「鴻運電子有限公司」要贏「鴻運電子」。"""
        winner = resolve_overlaps([
            _det(0, 4, "VENDOR", 1.0, CUSTOM_TIER),
            _det(0, 8, "VENDOR", 1.0, CUSTOM_TIER),
        ])
        assert winner[0].length == 8

    def test_longer_span_beats_custom_partial_match(self):
        """長度行先，否則會出現「只遮咗一半」嘅洩漏。

        實測：信用卡號「4111 1111 1111 1111」被內建 CreditCardRecognizer
        揪到全串（1.0 分），同時被自訂香港電話 regex 揪到頭 9 個字元（0.5 分）。
        如果自訂永遠贏，卡號尾十個字元就會直接洩漏。
        """
        winner = resolve_overlaps([
            _det(7, 26, "CREDIT_CARD", 1.0, NER_TIER),
            _det(7, 16, "PHONE_LOCAL", 0.5, CUSTOM_TIER),
        ])
        assert [d.entity_type for d in winner] == ["CREDIT_CARD"]

    def test_non_overlapping_all_kept_and_sorted(self):
        winner = resolve_overlaps([
            _det(10, 15, "PERSON", 0.9),
            _det(0, 5, "VENDOR", 0.9),
        ])
        assert [d.start for d in winner] == [0, 10]

    def test_partial_overlap_resolved(self):
        winner = resolve_overlaps([
            _det(0, 6, "PERSON", 0.9),
            _det(4, 10, "ORGANIZATION", 0.5),
        ])
        assert len(winner) == 1

    def test_empty(self):
        assert resolve_overlaps([]) == []


class TestDetection:
    def test_chinese_name_found_via_normalisation(self, analyzer):
        """繁體直接跑 NER 會漏咗人名；經簡體正規化就揪得到。"""
        hits = analyzer.analyze("本次審計由陳大文主任負責")
        assert any(d.text == "陳大文" for d in hits)

    def test_nickname_only_dictionary_can_catch(self, analyzer):
        """花名（阿文、Ming哥）NER 永遠揪唔到，一定要靠字典。"""
        hits = analyzer.analyze("跟進人係阿文，覆核係Ming哥")
        found = {d.text for d in hits}
        assert "阿文" in found
        assert "Ming哥" in found

    def test_hk_id_beats_person_misclassification(self, analyzer):
        hits = analyzer.analyze("身份證 A123456(7)")
        assert any(d.entity_type == "HK_ID" for d in hits)

    def test_bare_local_phone_numbers(self, analyzer):
        """Presidio 預設區碼唔包 HK/CN，裸本地號碼會漏報。"""
        for text in ("聯絡電話 91234567", "內地聯絡 13812345678",
                     "電話：(852) 2345 6789"):
            hits = analyzer.analyze(text)
            assert any("PHONE" in d.entity_type for d in hits), text

    def test_never_mask_allow_list(self, analyzer):
        """繁體文本下「聯絡」「電話」會被 NER 當成 PERSON。"""
        hits = analyzer.analyze("聯絡電話如下")
        assert not any(d.text in {"聯絡", "電話"} for d in hits)

    def test_function_words_filtered_from_names(self, analyzer):
        """「張單係」唔係人名——中文虛詞唔會出現喺真實姓名入面。"""
        hits = analyzer.analyze("李小明話呢張單係順昌精密開嘅")
        assert not any("係" in d.text or "嘅" in d.text for d in hits)
        # 但真嘅實體仍然要揪到
        assert {"李小明", "順昌精密"} <= {d.text for d in hits}

    def test_company_with_limited_suffix_survives_filter(self, analyzer):
        """「有限公司」個「有」唔係虛詞——之前成個公司名被掉，淨係遮到地名。"""
        hits = analyzer.analyze("本協議由甲方星瀚科技有限公司與乙方北辰控股有限公司簽訂。")
        assert {"星瀚科技有限公司", "北辰控股有限公司"} <= {d.text for d in hits}

    def test_surname_tsang_not_filtered(self, analyzer):
        """「曾」係常見姓氏，唔可以當虛詞（否則「曾志偉」會漏遮）。"""
        hits = analyzer.analyze("曾志偉是本公司的董事。")
        assert "曾志偉" in {d.text for d in hits}

    def test_association_name_not_filtered(self, analyzer):
        hits = analyzer.analyze("香港總商會發出通知。")
        assert any("香港總商會" in d.text for d in hits)

    def test_english_sentence_not_taken_as_person(self, analyzer):
        """中文模型會將英文句子當人名，連金額一齊遮。"""
        hits = analyzer.analyze(
            "The first instalment of HKD 384,000 is due within 14 days."
        )
        assert not any("instalment" in d.text or "384" in d.text for d in hits)

    @pytest.mark.parametrize("text,account", [
        ("款項請匯入戶口 012-345-678901", "012-345-678901"),          # 3-3-6
        ("中國銀行（香港）戶口 012-875-0-012345", "012-875-0-012345"),  # 3-3-1-6
        ("滙豐銀行帳戶 123-456789-001", "123-456789-001"),              # 3-6-3
    ])
    def test_hk_bank_account_formats(self, analyzer, text, account):
        hits = analyzer.analyze(text)
        assert (account, "BANK_ACCOUNT") in {(d.text, d.entity_type) for d in hits}

    def test_amounts_not_masked_by_default(self, analyzer):
        """預設唔遮金額——遮咗個 AI 就做唔到分析性覆核。"""
        hits = analyzer.analyze("合計金額 HK$1,250,000")
        assert not any(d.entity_type in {"AMOUNT", "MONEY"} for d in hits)


class TestThresholdPolicy:
    def test_low_score_is_masked_and_flagged(self, analyzer):
        """風險導向：低分照遮，但入覆核清單。"""
        hits = analyzer.analyze("電話 91234567")
        low = [d for d in hits if d.score < analyzer.policy.confident]
        assert low, "應該有低分偵測"
        assert all(d.decision == "mask" for d in low)
        assert all(analyzer.is_low_confidence(d) for d in low)

    def test_exact_name_list_hits_need_no_review(self, analyzer):
        """deny_list 精準名單 1.0 分——公司已知事實，唔使覆核。"""
        hits = analyzer.analyze("供應商係鴻運電子有限公司")
        exact = [d for d in hits if d.score >= 1.0]
        assert exact
        assert not any(analyzer.is_low_confidence(d) for d in exact)

    def test_low_scoring_custom_regex_still_needs_review(self, analyzer):
        """自訂 regex 俾幾多分就係你對佢嘅信心。

        裸 8 位數字嗰條電話 regex 只有 0.5 分，因為佢真係可能撞正發票號碼。
        「係自訂」唔應該成為豁免覆核嘅理由。
        """
        hits = analyzer.analyze("聯絡 91234567")
        low = [d for d in hits if d.score < analyzer.policy.confident]
        assert low
        assert all(analyzer.is_low_confidence(d) for d in low)


class TestBadSpanFilter:
    """NER 切錯詞過濾：只掉明顯唔係名嘅，唔可以誤殺真名。"""

    @pytest.mark.parametrize("entity_type,text", [
        ("PERSON", "張單係"),
        ("ORGANIZATION", "順昌精密開嘅"),
        ("PERSON", "李小明話"),
        ("PERSON", "The first instalment of HKD 384,000"),
        ("PERSON", "stored"),
        ("PERSON", "Room 1203"),
    ])
    def test_rejects_junk(self, entity_type, text):
        assert looks_like_bad_ner_span(entity_type, text)

    @pytest.mark.parametrize("entity_type,text", [
        ("PERSON", "曾志偉"),
        ("PERSON", "解小明"),
        ("ORGANIZATION", "星瀚科技有限公司"),
        ("ORGANIZATION", "可口可樂"),
        ("ORGANIZATION", "和記黃埔"),
        ("ORGANIZATION", "會計師事務所"),
        ("LOCATION", "成都"),
        ("PERSON", "Keith Chow"),
        ("ORGANIZATION", "Bank of China"),
        ("ORGANIZATION", "3M"),
        ("PERSON", "陳大文2"),
        ("PERSON", "陳大文和李小明"),
    ])
    def test_keeps_real_names(self, entity_type, text):
        assert not looks_like_bad_ner_span(entity_type, text)


class TestBuiltinRulesIntegration:
    def test_titled_english_name_found(self, analyzer):
        hits = analyzer.analyze("The Company appoints Mr. Wong Chi Ming as project lead.")
        found = {d.text: d for d in hits}
        assert "Wong Chi Ming" in found
        assert found["Wong Chi Ming"].entity_type == "PERSON"
        assert found["Wong Chi Ming"].decision == "mask"

    def test_rule_hits_are_their_own_tier(self, analyzer):
        hits = analyzer.analyze("乙方北辰控股有限公司")
        org = [d for d in hits if d.text == "北辰控股有限公司"]
        assert org and org[0].tier == RULE_TIER and not org[0].is_custom

    def test_dictionary_still_beats_rule(self, analyzer):
        """公司字典有全名，就用字典嘅類型（VENDOR），唔係規則嘅 ORGANIZATION。"""
        hits = analyzer.analyze("由鴻運電子有限公司供貨")
        assert [(d.text, d.entity_type) for d in hits] == [("鴻運電子有限公司", "VENDOR")]

    def test_rules_can_be_switched_off(self, settings, recognizers):
        from dm.config import Settings
        from dm.engine.analyzer import MaskingAnalyzer

        local = Settings.load()
        local.policy.builtin_rules = False
        off = MaskingAnalyzer(local, recognizers)
        hits = off.analyze("The Company appoints Mr. Wong Chi Ming as project lead.")
        assert not any(d.recognizer == "builtin_rules" for d in hits)




def _has_english_model():
    import spacy.util

    return spacy.util.is_package("en_core_web_md")


needs_english = pytest.mark.skipif(
    not _has_english_model(), reason="en_core_web_md 未安裝"
)


@needs_english
class TestEnglishNer:
    def test_english_model_active(self, analyzer):
        assert "en" in analyzer.languages
        assert analyzer.notices == []

    def test_english_company_without_suffix(self, analyzer):
        hits = analyzer.analyze(
            "Payments shall be made to account 012-345-678901 at Harbour Bank."
        )
        assert "Harbour Bank" in {d.text for d in hits}

    def test_currency_codes_not_masked(self, analyzer):
        hits = analyzer.analyze("Northstar shall pay HKD 1,280,000 and USD 50,000.")
        assert not any(d.text in {"HKD", "USD"} or "1,280" in d.text for d in hits)

    def test_dictionary_works_on_english_segment(self, analyzer):
        """字典要喺兩個語言都註冊，否則純英文段落嘅字典會靜靜失效。"""
        hits = analyzer.analyze("Payment approved by Keith Chow on Monday.")
        assert ("Keith Chow", "EMPLOYEE") in {(d.text, d.entity_type) for d in hits}

    def test_local_phone_in_english_segment(self, analyzer):
        hits = analyzer.analyze("Please call 9123 4567 for details.")
        assert any(d.text == "9123 4567" for d in hits)

    def test_rules_work_on_english_segment(self, analyzer):
        hits = analyzer.analyze("Contact Ms. Lam for the documents.")
        assert ("Lam", "PERSON") in {(d.text, d.entity_type) for d in hits}

    def test_mixed_segment_keeps_chinese_names(self, analyzer):
        hits = analyzer.analyze("陳大文 will meet Peter Wong of Harbour Bank 於下週一。")
        texts = {d.text for d in hits}
        assert {"陳大文", "Peter Wong"} <= texts
        # 英文模型唔識中文：佢嘅結果唔可以包含中文字
        assert not any(
            d.recognizer == "SpacyRecognizer" and "will" in d.text for d in hits
        )


class TestEnglishModelMissing:
    def test_falls_back_with_notice(self, monkeypatch, recognizers):
        import dm.config
        from dm.config import Settings
        from dm.engine.analyzer import MaskingAnalyzer

        monkeypatch.setitem(dm.config.PROFILE_EN_MODELS, "light", "zz_not_installed_en")
        local = Settings.load()
        a = MaskingAnalyzer(local, recognizers)
        assert a.languages == ["zh"]
        assert a.notices and "zz_not_installed_en" in a.notices[0]
        hits = a.analyze("The Company appoints Mr. Wong Chi Ming as project lead.")
        assert "Wong Chi Ming" in {d.text for d in hits}   # 規則照做
