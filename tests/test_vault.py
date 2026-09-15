"""Vault：deterministic 代號分配。"""

import pytest

from dm.vault import Vault


class TestDeterministicCodes:
    def test_same_entity_always_same_code(self, vault):
        code = vault.code_for("PERSON", "陳大文")
        assert vault.code_for("PERSON", "陳大文") == code
        assert vault.code_for("PERSON", "陈大文") == code     # 繁簡
        assert vault.code_for("PERSON", " 陳 大文 ") == code   # 空白

    def test_different_entities_get_different_codes(self, vault):
        assert vault.code_for("PERSON", "陳大文") != vault.code_for("PERSON", "李小明")

    def test_types_have_independent_counters(self, vault):
        assert vault.code_for("PERSON", "陳大文") == "PERSON_001"
        assert vault.code_for("VENDOR", "鴻運電子") == "VENDOR_001"

    def test_zero_padded_width_prevents_prefix_collisions(self, vault):
        """``PERSON_1`` 會被 ``PERSON_11`` 誤配，固定寬度零填充避免咗。"""
        assert vault.code_for("PERSON", "甲") == "PERSON_001"
        for i in range(2, 12):
            vault.code_for("PERSON", f"人{i}")
        assert vault.lookup("PERSON_011") is not None

    def test_empty_text_rejected(self, vault):
        with pytest.raises(ValueError):
            vault.code_for("PERSON", "   ")


class TestLookup:
    def test_case_insensitive(self, vault):
        vault.code_for("PERSON", "陳大文")
        assert vault.lookup("person_001").canonical == "陳大文"
        assert vault.lookup("PERSON_001").canonical == "陳大文"

    def test_unknown_code_returns_none(self, vault):
        assert vault.lookup("PERSON_999") is None

    def test_surface_forms_accumulate(self, vault):
        vault.code_for("PERSON", "陳大文")
        vault.code_for("PERSON", "陈大文")
        entry = vault.lookup("PERSON_001")
        assert entry.surface_forms == ["陳大文", "陈大文"]
        assert entry.canonical == "陳大文"   # 第一個見到嗰個

    def test_hit_count_and_count_flag(self, vault):
        vault.code_for("PERSON", "陳大文")
        vault.code_for("PERSON", "陳大文")
        assert vault.lookup("PERSON_001").hit_count == 2
        vault.code_for("PERSON", "陳大文", count=False)
        assert vault.lookup("PERSON_001").hit_count == 2


class TestPersistence:
    def test_codes_survive_across_sessions(self, tmp_path):
        """專案級持久化：跨檔案／跨日期同一實體必須拎到同一代號。"""
        db = tmp_path / "p.db"
        with Vault(db, "proj") as v:
            code = v.code_for("PERSON", "陳大文")
        with Vault(db, "proj") as v:
            assert v.code_for("PERSON", "陳大文") == code

    def test_projects_are_isolated(self, tmp_path):
        db = tmp_path / "p.db"
        with Vault(db, "a") as v:
            v.code_for("PERSON", "陳大文")
        with Vault(db, "b") as v:
            assert v.code_for("PERSON", "李小明") == "PERSON_001"
