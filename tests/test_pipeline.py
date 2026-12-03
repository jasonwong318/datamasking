"""脫敏 / 還原主流程。"""

import pytest

from dm.pipeline import Restorer, build_code_pattern


class TestCodePattern:
    def test_matches_adjacent_codes(self):
        """兩個相鄰實體會產生貼住嘅代號。

        如果前導守衛擋埋數字（``(?<![A-Za-z0-9])``），第二個代號前面
        係數字就配對唔到，會**靜靜地還原唔到**——生產環境極難發現。
        """
        pattern = build_code_pattern(["PERSON", "VENDOR", "EMPLOYEE"])
        found = [m.group(0) for m in pattern.finditer("EMPLOYEE_005話呢PERSON_001VENDOR_002開嘅")]
        assert found == ["EMPLOYEE_005", "PERSON_001", "VENDOR_002"]

    def test_case_insensitive(self):
        """雲端 AI 有時會將 PERSON_001 寫成 Person_001。"""
        pattern = build_code_pattern(["PERSON"])
        assert pattern.search("Person_001")
        assert pattern.search("person_001")

    def test_cjk_immediately_after_code(self):
        """``\\b`` 對 CJK 無效，所以唔可以用。"""
        pattern = build_code_pattern(["PERSON"])
        assert pattern.search("PERSON_001的報告")

    def test_rejects_letter_prefixed_lookalike(self):
        pattern = build_code_pattern(["PERSON"])
        assert not pattern.search("MYPERSON_001")

    def test_zero_padding_prevents_prefix_confusion(self):
        pattern = build_code_pattern(["PERSON"])
        m = pattern.search("PERSON_0011")
        assert m is None or m.group(2) == "0011"

    def test_empty_types_never_matches(self):
        assert not build_code_pattern([]).search("PERSON_001")


class TestRoundTrip:
    TEXT = (
        "內部審計訪談記錄\n"
        "本次審計由陳大文主任負責，訪談鴻運電子有限公司採購經理李小明（阿文）。\n"
        "聯絡電郵 lisiuming@hongwan.com.hk，身份證 A123456(7)。\n"
        "V1廠區有超額採購，合約 PO-2025-00147，金額 HK$1,250,000。\n"
    )

    def test_txt_round_trip_is_exact(self, masker, vault, tmp_path):
        src = tmp_path / "訪談.txt"
        src.write_text(self.TEXT, encoding="utf-8")
        masked = masker.mask_file(src)
        assert masked.ok

        restored = Restorer(vault).restore_file(masked.output, tmp_path / "back.txt")
        assert restored.output.read_text(encoding="utf-8") == self.TEXT
        assert not restored.unknown_codes

    def test_amount_survives_by_default(self, masker, tmp_path):
        """遮咗銀碼，AI 就做唔到分析性覆核。"""
        src = tmp_path / "a.txt"
        src.write_text(self.TEXT, encoding="utf-8")
        masked = masker.mask_file(src)
        assert "HK$1,250,000" in masked.output.read_text(encoding="utf-8")

    def test_codes_are_consistent_across_files(self, masker, tmp_path):
        """同一專案跨檔案必須用同一代號，否則 AI 串連唔到多份文件。"""
        a = tmp_path / "a.txt"
        b = tmp_path / "b.txt"
        a.write_text("訪談陳大文同李小明。", encoding="utf-8")
        b.write_text("另一份文件提到陳大文。", encoding="utf-8")
        ta = masker.mask_file(a).output.read_text(encoding="utf-8")
        tb = masker.mask_file(b).output.read_text(encoding="utf-8")
        code = ta.split("訪談")[1][:12]
        assert code in tb

    def test_unknown_code_is_reported_not_dropped(self, masker, vault, tmp_path):
        src = tmp_path / "a.txt"
        src.write_text("訪談陳大文。", encoding="utf-8")
        masker.mask_file(src)
        ai = tmp_path / "ai.txt"
        ai.write_text("AI 提到 EMPLOYEE_999 呢個代號。", encoding="utf-8")
        result = Restorer(vault).restore_file(ai, tmp_path / "out.txt")
        assert dict(result.unknown_codes) == {"EMPLOYEE_999": 1}
        # 唔識嘅代號原封不動保留，唔好靜靜刪走
        assert "EMPLOYEE_999" in result.output.read_text(encoding="utf-8")


class TestMarkdown:
    def test_code_block_identifiers_not_misjudged(self, masker, tmp_path):
        """code block 內嘅識別碼唔應該被 NER 誤判成敏感實體。"""
        src = tmp_path / "note.md"
        src.write_text(
            "系統由王偉強負責維護。\n\n"
            "```python\n"
            "# 呢啲係程式識別碼，唔應該當成人名／廠區代號\n"
            "site = \"V1\"\n"
            "contact = get_user(\"admin\")\n"
            "```\n",
            encoding="utf-8",
        )
        text = masker.mask_file(src).output.read_text(encoding="utf-8")
        assert 'site = "V1"' in text                 # code block 內嘅 V1 保留
        assert "王偉強" not in text                    # 正文人名有遮

    def test_dictionary_hits_masked_even_inside_code_blocks(self, masker, tmp_path):
        """保護區只豁免 NER 猜測，唔豁免公司字典。

        寫喺 ``` 入面嘅真名一樣會隨文件送去雲端 AI，一樣係洩漏。
        """
        src = tmp_path / "note.md"
        src.write_text(
            "訪談記錄。\n\n```\nowner = \"陳大文\"\n```\n",
            encoding="utf-8",
        )
        result = masker.mask_file(src)
        assert result.ok, f"後掃驗證失敗：{result.leaks}"
        text = result.output.read_text(encoding="utf-8")
        assert "陳大文" not in text
        assert "EMPLOYEE_001" in text


class TestAbortPolicy:
    def test_abort_refuses_to_write_output(self, settings, recognizers, vault, tmp_path):
        from dm.config import Settings
        from dm.pipeline import Masker

        local = Settings.load()
        local.output_dir = tmp_path / "out"
        local.policy.low_score_policy = "abort"
        masker = Masker(local, recognizers, vault)

        src = tmp_path / "a.txt"
        src.write_text("聯絡電話 91234567 請查收。", encoding="utf-8")
        result = masker.mask_file(src)

        assert result.aborted
        assert result.output is None
        assert result.review_items
        assert not result.ok


# ---------------------------------------------------------------------------
# 貼文字還原（AI 回覆）
# ---------------------------------------------------------------------------
def test_escaped_underscore_restored(vault):
    code = vault.code_for("PERSON", "陳大文")
    text, restored, unknown = Restorer(vault).restore_text(
        f"由 {code.replace('_', chr(92) + '_')} 負責"
    )
    assert text == "由 陳大文 負責"
    assert restored["PERSON"] == 1 and not unknown


@pytest.mark.parametrize("tmpl", ["**{c}**", "{c}的意見", "第一行\r\n{c}\r\n", "`{c}`"])
def test_restore_text_variants(vault, tmpl):  # Review Focus 5
    code = vault.code_for("PERSON", "陳大文")
    out = Restorer(vault).restore_text(tmpl.format(c=code))[0]
    assert out == tmpl.format(c="陳大文")


def test_restore_text_reports_unknown(vault):
    vault.code_for("PERSON", "陳大文")
    text, _restored, unknown = Restorer(vault).restore_text("PERSON_999")
    assert unknown["PERSON_999"] == 1 and text == "PERSON_999"


def test_code_pattern_accepts_escaped_underscore():
    m = build_code_pattern(["PERSON"]).search(r"見 PERSON\_001。")
    assert m and m.group(1) == "PERSON" and m.group(2) == "001"


@pytest.mark.parametrize("escaped", [r"DATE\_TIME\_001", r"DATE_TIME\_001", r"DATE\_TIME_001"])
def test_escaped_multi_underscore_type_restored(vault, escaped):  # review I1
    code = vault.code_for("DATE_TIME", "二〇二四年三月一日")
    assert code == "DATE_TIME_001"
    text, restored, unknown = Restorer(vault).restore_text(f"簽署日：{escaped}。")
    assert text == "簽署日：二〇二四年三月一日。"
    assert restored["DATE_TIME"] == 1 and not unknown
