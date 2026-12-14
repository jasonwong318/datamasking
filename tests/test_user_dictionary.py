"""使用者字典（config/user_dictionary.yaml）：介面管理、更新唔會被覆蓋、唔入 git。

全部係虛構名稱。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from dm.config import RecognizerConfig, Settings
from dm.user_dictionary import UserDictionary, load_user_dictionary, save_user_dictionary

REPO = Path(__file__).resolve().parent.parent


def test_missing_file_is_empty(tmp_path):
    ud = load_user_dictionary(tmp_path / "nope.yaml")
    assert ud.terms == {} and ud.never_mask == []


def test_round_trip_keeps_chinese_and_warns_in_header(tmp_path):
    path = tmp_path / "u.yaml"
    ud = UserDictionary(
        terms={"VENDOR": ["星瀚科技有限公司", "星瀚科技"], "BOSS": ["陳大文"]},
        labels={"BOSS": "公司高層"},
        never_mask=["信用期"],
    )
    save_user_dictionary(ud, path)
    text = path.read_text(encoding="utf-8")
    assert "星瀚科技有限公司" in text          # 唔可以變成 \\u 跳脫
    assert "唔好上傳" in text.splitlines()[0] or "唔好上傳" in text[:200]
    back = load_user_dictionary(path)
    assert back.terms == ud.terms
    assert back.labels["BOSS"] == "公司高層"
    assert back.never_mask == ["信用期"]


def test_save_is_clean_and_deduplicated(tmp_path):
    path = tmp_path / "u.yaml"
    ud = UserDictionary(terms={"VENDOR": [" 星瀚科技 ", "星瀚科技", ""]})
    save_user_dictionary(ud, path)
    assert load_user_dictionary(path).terms == {"VENDOR": ["星瀚科技"]}


def test_recognizer_config_merges_user_terms(tmp_path):
    path = tmp_path / "u.yaml"
    save_user_dictionary(
        UserDictionary(terms={"VENDOR": ["星瀚科技"], "BOSS": ["海鷗先生甲"]}), path
    )
    cfg = RecognizerConfig.load(user_dict=path)
    by_type = {s["entity_type"]: s for s in cfg.term_lists}
    assert "星瀚科技" in by_type["VENDOR"]["terms"]
    assert "鴻運電子" in by_type["VENDOR"]["terms"]       # 原本嘅照留
    assert by_type["BOSS"]["terms"] == ["海鷗先生甲"]
    # 同一類型唔可以變成兩個 recognizer
    assert [s["entity_type"] for s in cfg.term_lists].count("VENDOR") == 1


def test_settings_merges_never_mask(tmp_path):
    path = tmp_path / "u.yaml"
    save_user_dictionary(UserDictionary(never_mask=["信用期"]), path)
    settings = Settings.load(user_dict=path)
    assert "信用期" in settings.never_mask
    assert "程式碼" in settings.never_mask                # 原本嘅照留


def test_default_load_ignores_real_user_file_in_tests():
    """conftest 將 DM_USER_DICT 指去唔存在嘅路徑：開發者自己嘅字典唔會影響測試。"""
    import os

    assert not Path(os.environ["DM_USER_DICT"]).exists()


def test_analyzer_uses_user_terms(tmp_path):
    from dm.engine.analyzer import MaskingAnalyzer

    path = tmp_path / "u.yaml"
    save_user_dictionary(UserDictionary(terms={"PROJECT": ["海鷗方案"]}), path)
    a = MaskingAnalyzer(Settings.load(user_dict=path), RecognizerConfig.load(user_dict=path))
    hits = a.analyze("海鷗方案下週啟動")
    assert ("海鷗方案", "PROJECT") in {(d.text, d.entity_type) for d in hits}


class TestValidation:
    def _errors(self, **kw):
        return UserDictionary(**kw).problems(RecognizerConfig.load(user_dict=None))

    def test_ok(self):
        assert self._errors(terms={"VENDOR": ["星瀚科技"]}, never_mask=["信用期"]) == []

    @pytest.mark.parametrize("bad", ["boss", "BOSS 1", "老闆", "1BOSS", "B"])
    def test_type_name_must_be_uppercase_letters(self, bad):
        errors = self._errors(terms={bad: ["陳大文"]})
        assert errors and bad in errors[0]

    def test_single_character_term_rejected(self):
        errors = self._errors(terms={"VENDOR": ["陳"]})
        assert errors and "陳" in errors[0]

    def test_same_term_in_two_types(self):
        errors = self._errors(terms={"VENDOR": ["星瀚科技"], "CLIENT": ["星瀚科技"]})
        assert errors and "星瀚科技" in errors[0]

    def test_same_term_after_normalisation(self):
        """繁簡、全半形當同一個詞。"""
        errors = self._errors(terms={"VENDOR": ["星瀚科技"], "CLIENT": ["星瀚科技"]})
        errors2 = self._errors(terms={"VENDOR": ["鴻運"], "CLIENT": ["鸿运"]})
        assert errors and errors2

    def test_term_also_in_never_mask(self):
        errors = self._errors(terms={"VENDOR": ["信用期"]}, never_mask=["信用期"])
        assert errors and "信用期" in errors[0]

    def test_shipped_dictionary_is_not_a_conflict(self):
        """custom_recognizers.yaml 嘅示範名（EMPLOYEE 陳大文）唔可以阻住使用者。"""
        assert self._errors(terms={"BOSS": ["陳大文"]}) == []


def test_user_type_overrides_shipped_type(tmp_path):
    path = tmp_path / "u.yaml"
    save_user_dictionary(UserDictionary(terms={"BOSS": ["陳大文"]}), path)
    cfg = RecognizerConfig.load(user_dict=path)
    by_type = {s["entity_type"]: s["terms"] for s in cfg.term_lists}
    assert "陳大文" in by_type["BOSS"]
    assert "陳大文" not in by_type["EMPLOYEE"]


def test_user_dictionary_is_git_ignored():
    out = subprocess.run(
        ["git", "check-ignore", "config/user_dictionary.yaml"],
        cwd=REPO, capture_output=True, text=True,
    )
    assert out.returncode == 0, "config/user_dictionary.yaml 有真實名稱，一定要喺 .gitignore"
