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
