"""內建規則：公司後綴、稱謂人名。

全部係虛構名稱。重點係「邊界」——唔可以好似純 regex 工具咁將
「本協議由甲方」一齊遮埋（AI 就睇唔到邊個係甲方）。
"""

import pytest

from dm.engine.builtin_rules import find_rule_spans


def _texts(text, entity_type):
    return [text[h.start:h.end] for h in find_rule_spans(text) if h.entity_type == entity_type]


class TestChineseCompany:
    @pytest.mark.parametrize("text,expected", [
        ("本協議由甲方星瀚科技有限公司與乙方北辰控股有限公司簽訂。",
         ["星瀚科技有限公司", "北辰控股有限公司"]),
        ("本协议由甲方星瀚科技有限公司与乙方北辰控股有限公司签订。",
         ["星瀚科技有限公司", "北辰控股有限公司"]),
        ("供應商：順昌精密製造（深圳）有限公司", ["順昌精密製造（深圳）有限公司"]),
        ("款項支付予北辰控股有限公司", ["北辰控股有限公司"]),
        ("星瀚科技有限公司、北辰控股有限公司", ["星瀚科技有限公司", "北辰控股有限公司"]),
        ("星瀚科技有限公司及北辰控股有限公司", ["星瀚科技有限公司", "北辰控股有限公司"]),
        ("由香港科技有限公司負責", ["香港科技有限公司"]),
        ("ABC科技有限公司", ["ABC科技有限公司"]),
        ("核數師為羅兵咸永道會計師事務所。", ["羅兵咸永道會計師事務所"]),
        ("母公司為星瀚控股集團。", ["星瀚控股集團"]),
        ("由一致科技有限公司負責", ["一致科技有限公司"]),
        ("將軍澳星瀚有限公司", ["將軍澳星瀚有限公司"]),
        ("仲有順昌精密製造（深圳）有限公司", ["順昌精密製造（深圳）有限公司"]),
        ("大有科技有限公司", ["大有科技有限公司"]),
        ("星瀚集團有限公司", ["星瀚集團有限公司"]),
        ("北辰股份有限公司", ["北辰股份有限公司"]),
    ])
    def test_finds_whole_name_without_leading_words(self, text, expected):
        assert _texts(text, "ORGANIZATION") == expected

    @pytest.mark.parametrize("text", [
        "本集團及該集團的業務",
        "請聯絡律師事務所",
        "整個集團",
        "物流集團",
        "上市公司",
        "，有限公司",
    ])
    def test_generic_phrases_not_masked(self, text):
        assert _texts(text, "ORGANIZATION") == []


class TestEnglishCompany:
    @pytest.mark.parametrize("text,expected", [
        # 「Co」都係後綴：兩間公司各自遮，中間個「and」留低
        ("made between Alpha Co and Northstar Holdings Ltd. on 10 December",
         ["Alpha Co", "Northstar Holdings Ltd."]),
        ("1. Fees. Northstar Holdings Ltd. shall pay", ["Northstar Holdings Ltd."]),
        ("Everwin Logistics Co., Ltd", ["Everwin Logistics Co., Ltd"]),
        ("This Agreement between ABC Holdings Limited and", ["ABC Holdings Limited"]),
        ("HSBC Holdings plc", ["HSBC Holdings plc"]),
        ("ACME TRADING COMPANY LIMITED", ["ACME TRADING COMPANY LIMITED"]),
        ("Ernst & Young LLP", ["Ernst & Young LLP"]),
    ])
    def test_finds_company(self, text, expected):
        assert _texts(text, "ORGANIZATION") == expected

    def test_long_name_with_connectors(self):
        text = "The Hongkong and Shanghai Banking Corporation Limited"
        assert _texts(text, "ORGANIZATION") == [
            "Hongkong and Shanghai Banking Corporation Limited"
        ]

    @pytest.mark.parametrize("text", [
        "The Group reported a profit.",
        "the Company shall pay",
        "The Company appoints Mr. Wong",
        "All Holdings are reported.",
    ])
    def test_defined_terms_not_masked(self, text):
        assert _texts(text, "ORGANIZATION") == []


class TestChineseTitledName:
    @pytest.mark.parametrize("text,expected", [
        ("甲方聯絡人陳美玲女士", ["陳美玲"]),
        ("乙方代表黃志明先生", ["黃志明"]),
        ("公司陳明先生", ["陳明"]),
        ("司徒華先生", ["司徒華"]),
        ("陈美玲女士", ["陈美玲"]),
        ("請林小儀小姐及何嘉欣女士出席", ["林小儀", "何嘉欣"]),
    ])
    def test_finds_name_without_title(self, text, expected):
        assert _texts(text, "PERSON") == expected

    @pytest.mark.parametrize("text", [
        "各位先生女士",
        "這位小姐",
        "陳先生",
    ])
    def test_titles_alone_not_masked(self, text):
        assert _texts(text, "PERSON") == []


class TestEnglishTitledName:
    @pytest.mark.parametrize("text,expected", [
        ("The Company appoints Mr. Wong Chi Ming as project lead.", ["Wong Chi Ming"]),
        ("contact Ms. 陳美玲 at +852", ["陳美玲"]),
        ("Dr Smith said", ["Smith"]),
        ("Mrs. O'Brien-Lee signed", ["O'Brien-Lee"]),
    ])
    def test_finds_name_without_title(self, text, expected):
        assert _texts(text, "PERSON") == expected

    @pytest.mark.parametrize("text", [
        "Dear Sir or Madam",
        "Ms. 陳美玲女士",   # 中文稱謂交俾中文規則處理，唔好連「女」字遮
    ])
    def test_no_bad_capture(self, text):
        assert all("女" not in t for t in _texts(text, "PERSON"))
        if text.startswith("Dear"):
            assert _texts(text, "PERSON") == []
