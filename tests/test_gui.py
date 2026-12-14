"""Streamlit GUI（用 AppTest 喺記憶體入面跑，唔開瀏覽器）。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from dm.vault import Vault  # noqa: E402

APP = str(Path(__file__).resolve().parent.parent / "gui" / "app.py")


def _app() -> AppTest:
    return AppTest.from_file(APP, default_timeout=60).run()


def test_app_loads_without_error():
    at = _app()
    assert not at.exception
    assert at.checkbox(key="keep_format").value is False
    assert at.checkbox(key="include_hidden").value is False
    assert at.checkbox(key="include_comments").value is True
    # 預設 profile 跟 settings.yaml（light），唔好一開就用要 torch 嘅 accurate
    assert at.selectbox(key="profile").value == "light"


def test_paste_restore(tmp_path):
    v = Vault(tmp_path / "t.db", "t")
    code = v.code_for("PERSON", "陳大文")
    v.close()
    at = _app()
    at.text_input(key="project").set_value("t")
    at.text_input(key="vault_dir").set_value(str(tmp_path))
    escaped = code.replace("_", "\\_")
    at.text_area(key="restore_paste").set_value(f"{escaped} 跟進，PERSON_999 待查")
    at.button(key="restore_paste_btn").click().run()
    assert not at.exception
    assert any("陳大文 跟進" in c.value for c in at.code)
    assert any("PERSON_999" in w.value for w in at.warning)


def test_paste_restore_without_vault(tmp_path):
    at = _app()
    at.text_input(key="project").set_value("nope")
    at.text_input(key="vault_dir").set_value(str(tmp_path))
    at.text_area(key="restore_paste").set_value("PERSON_001")
    at.button(key="restore_paste_btn").click().run()
    assert not at.exception
    assert any("搵唔到" in e.value for e in at.error)


def test_mask_continues_after_unreadable_file(tmp_path):  # review I2
    at = _app()
    at.text_input(key="project").set_value("gui_t")
    at.text_input(key="vault_dir").set_value(str(tmp_path / "vault"))
    next(t for t in at.text_input if t.label == "輸出目錄").set_value(str(tmp_path / "out"))
    at.file_uploader(key="mask_upload").set_value([
        ("broken.docx", b"this is not a zip", "application/octet-stream"),
        ("ok.txt", "訪談陳大文。".encode("utf-8"), "text/plain"),
    ])
    at.run()
    next(b for b in at.button if b.label == "開始脫敏").click()
    at.run(timeout=180)
    assert not at.exception, at.exception
    assert any("broken.docx" in e.value and "密碼保護或已損壞" in e.value for e in at.error)
    assert any("ok.txt" in s.value for s in at.success)


# ---------------------------------------------------------------------------
# 「字典」分頁
# ---------------------------------------------------------------------------
@pytest.fixture
def user_dict(tmp_path, monkeypatch):
    path = tmp_path / "user_dictionary.yaml"
    monkeypatch.setenv("DM_USER_DICT", str(path))
    return path


def test_dictionary_tab_saves_terms(user_dict):
    from dm.user_dictionary import load_user_dictionary

    at = _app()
    at.text_area(key="dict_terms_VENDOR").set_value("星瀚科技有限公司\n星瀚科技\n")
    at.text_input(key="dict_new_type").set_value("BOSS")
    at.text_input(key="dict_new_label").set_value("公司高層")
    at.text_area(key="dict_new_terms").set_value("陳大文")
    at.text_area(key="dict_never_mask").set_value("信用期")
    at.button(key="dict_save").click().run()
    assert not at.exception, at.exception
    ud = load_user_dictionary(user_dict)
    assert ud.terms["VENDOR"] == ["星瀚科技有限公司", "星瀚科技"]
    assert ud.terms["BOSS"] == ["陳大文"]
    assert ud.labels["BOSS"] == "公司高層"
    assert ud.never_mask == ["信用期"]
    assert any("已儲存" in s.value for s in at.success)
    # 新類型而家有自己嘅編輯框，新增欄已清空
    assert at.text_area(key="dict_terms_BOSS").value == "陳大文"
    assert at.text_input(key="dict_new_type").value == ""


def test_dictionary_tab_rejects_problems(user_dict):
    at = _app()
    at.text_area(key="dict_terms_VENDOR").set_value("陳")
    at.button(key="dict_save").click().run()
    assert not at.exception, at.exception
    assert any("太短" in e.value for e in at.error)
    assert not user_dict.exists()


def test_dictionary_shows_existing_terms(user_dict):
    from dm.user_dictionary import UserDictionary, save_user_dictionary

    save_user_dictionary(UserDictionary(terms={"PROJECT": ["海鷗方案"]}), user_dict)
    at = _app()
    assert at.text_area(key="dict_terms_PROJECT").value == "海鷗方案"


def test_saved_terms_apply_without_restart(tmp_path, user_dict):
    """改完字典唔使重新啟動：下一次脫敏就用新字典。"""
    at = _app()
    at.text_input(key="project").set_value("gui_dict")
    at.text_input(key="vault_dir").set_value(str(tmp_path / "vault"))
    out = tmp_path / "out"
    next(t for t in at.text_input if t.label == "輸出目錄").set_value(str(out))
    at.file_uploader(key="mask_upload").set_value([
        ("a.txt", "海鷗方案下週啟動。".encode("utf-8"), "text/plain"),
    ])
    at.run()
    next(b for b in at.button if b.label == "開始脫敏").click()
    at.run(timeout=180)
    assert not at.exception, at.exception
    assert "海鷗方案" in (out / "a_masked.txt").read_text(encoding="utf-8")

    at.text_input(key="dict_new_type").set_value("PROJECT")
    at.text_area(key="dict_new_terms").set_value("海鷗方案")
    at.button(key="dict_save").click().run()
    next(b for b in at.button if b.label == "開始脫敏").click()
    at.run(timeout=180)
    assert not at.exception, at.exception
    masked = (out / "a_masked.txt").read_text(encoding="utf-8")
    assert "海鷗方案" not in masked and "PROJECT_001" in masked
