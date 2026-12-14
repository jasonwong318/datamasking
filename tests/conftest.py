"""pytest 共用 fixture。

載入 NER 模型要幾秒，所以整個 session 只載入一次。
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

# 使用者字典（config/user_dictionary.yaml）有真實名稱，而且每部機唔同；
# 測試一律指去一個唔存在嘅路徑，結果先可以重現
os.environ["DM_USER_DICT"] = str(
    Path(tempfile.gettempdir()) / "dm-tests-no-user-dictionary" / "none.yaml"
)

from dm.config import RecognizerConfig, Settings  # noqa: E402
from dm.vault import Vault  # noqa: E402


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings.load()


@pytest.fixture(scope="session")
def recognizers() -> RecognizerConfig:
    return RecognizerConfig.load()


@pytest.fixture(scope="session")
def analyzer(settings, recognizers):
    from dm.engine.analyzer import MaskingAnalyzer

    return MaskingAnalyzer(settings, recognizers)


@pytest.fixture
def vault() -> Vault:
    """每個測試一個乾淨嘅記憶體 vault。"""
    v = Vault(None, "test")
    yield v
    v.close()


@pytest.fixture
def masker(settings, recognizers, vault, tmp_path):
    """Masker 連埋 tmp 輸出目錄。共用 session 級 analyzer 慳時間。"""
    from dm.pipeline import Masker

    local = Settings.load()
    local.output_dir = tmp_path / "out"
    # 現有測試描述嘅係原格式模式
    m = Masker(local, recognizers, vault, mode="keep")
    return m


@pytest.fixture
def ai_masker(settings, recognizers, vault, tmp_path):
    """AI 版本（預設模式）嘅 Masker。"""
    from dm.pipeline import Masker

    local = Settings.load()
    local.output_dir = tmp_path / "out"
    return Masker(local, recognizers, vault, mode="ai")
