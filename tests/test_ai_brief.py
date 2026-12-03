"""俾 AI 嘅使用說明。"""

from __future__ import annotations

from dm.ai_brief import TYPE_DESCRIPTIONS, build_ai_brief, write_ai_brief


def test_brief_lists_types_and_fixed_rules():
    b = build_ai_brief(["VENDOR", "PERSON", "ZZZ_CUSTOM"])
    assert b.startswith("【給 AI 的說明 / Note for the AI】")
    assert "不要加反斜線" in b and "Do not escape the underscore" in b
    assert b.index("- PERSON：") < b.index("- VENDOR：")
    assert "- PERSON：人名 / person name" in b
    assert "- ZZZ_CUSTOM：自訂類型 / custom type" in b


def test_brief_dedupes_types():
    b = build_ai_brief(["PERSON", "PERSON"])
    assert b.count("- PERSON：") == 1


def test_brief_never_uses_yaml_labels(recognizers):
    b = build_ai_brief(recognizers.entity_types(include_amounts=True))
    assert "- SITE_CODE：" in b
    assert "河源" not in b and "V1=" not in b and "供應商／客戶名單" not in b


def test_descriptions_cover_known_types():
    for t in ("PHONE_LOCAL", "EMPLOYEE", "VENDOR", "HK_ID", "CONTRACT_NO", "AMOUNT", "MONEY"):
        assert t in TYPE_DESCRIPTIONS


def test_write_ai_brief(tmp_path):
    p = write_ai_brief(tmp_path, ["PERSON"])
    assert p.name == "AI使用說明.txt" and p.parent == tmp_path
    assert "PERSON" in p.read_text(encoding="utf-8")
