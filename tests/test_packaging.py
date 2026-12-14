"""交付物完整性測試。

點解需要呢個測試
----------------
曾經出現過一次：`.gitignore` 寫咗 `vault/`（冇前置斜線），Git 就將**任何深度**
叫 vault 嘅目錄排除，連原始碼套件 `dm/vault/` 都一併無聲無息唔入版本控制。
結果推上 GitHub 嘅 repo 缺咗 3 個檔案，任何全新 clone 一執行就
`ModuleNotFoundError: No module named 'dm.vault'`。

當時 86 個測試全部通過——因為開發機磁碟上有嗰啲檔（只係 untracked），
所有測試都跑喺完整檔案樹上。**驗證咗程式碼，但冇驗證交付物。**

呢個 module 就係補返嗰個控制：比對「磁碟上有嘅原始碼」同「git 真正追蹤嘅」，
令同類問題喺測試階段就揪到，唔使等人 clone 落去踩。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

# 需要納入版本控制嘅原始碼目錄
SOURCE_DIRS = ["dm", "gui", "demo", "benchmark", "tests"]


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout


def _is_git_repo() -> bool:
    try:
        _git("rev-parse", "--git-dir")
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


pytestmark = pytest.mark.skipif(
    not _is_git_repo(), reason="唔係 git checkout（例如由 tarball 安裝），略過交付物檢查"
)


def _tracked_python_files() -> set[str]:
    out = _git("ls-files", "-z", "*.py")
    return {p for p in out.split("\0") if p}


def _disk_python_files() -> set[str]:
    found: set[str] = set()
    for directory in SOURCE_DIRS:
        root = REPO / directory
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            if "__pycache__" in path.parts or ".venv" in path.parts:
                continue
            found.add(path.relative_to(REPO).as_posix())
    return found


class TestEverySourceFileIsTracked:
    def test_no_untracked_source_files(self):
        """磁碟上每個 .py 都要被 git 追蹤。

        呢個就係捉到 dm/vault/ 失蹤嗰個斷言。
        """
        missing = sorted(_disk_python_files() - _tracked_python_files())
        assert not missing, (
            "以下原始碼喺磁碟上但 git 冇追蹤，推上去之後新 clone 會缺檔：\n  "
            + "\n  ".join(missing)
            + "\n\n檢查 .gitignore 有冇寫錯 pattern（記住：冇前置斜線嘅 "
            "`foo/` 會配對任何深度嘅 foo 目錄）。"
            "\n用 `git check-ignore -v <檔案>` 睇係邊一行命中。"
        )

    def test_gitignore_does_not_hit_source(self):
        """直接問 git：有冇任何原始碼被 .gitignore 命中。"""
        files = sorted(_disk_python_files())
        if not files:
            pytest.skip("搵唔到原始碼檔案")
        # git check-ignore 冇命中時回傳 exit 1，所以唔可以 check=True
        result = subprocess.run(
            ["git", "check-ignore", "-v", *files],
            cwd=REPO, capture_output=True, text=True,
        )
        assert not result.stdout.strip(), (
            "以下原始碼被 .gitignore 排除：\n" + result.stdout
        )


class TestPackageStructure:
    def test_every_package_dir_has_tracked_init(self):
        """每個含 .py 嘅 dm 子目錄都要有被追蹤嘅 __init__.py。

        少咗 __init__.py 喺開發機上可能靠 namespace package 僥倖行得通，
        但一旦打包或者換環境就會爆。
        """
        tracked = _tracked_python_files()
        problems = []
        for path in sorted(_disk_python_files()):
            parts = Path(path).parts
            if parts[0] != "dm":
                continue
            package_dir = Path(*parts[:-1])
            init = (package_dir / "__init__.py").as_posix()
            if init not in tracked:
                problems.append(f"{package_dir.as_posix()}/ 冇被追蹤嘅 __init__.py")
        assert not problems, "\n".join(sorted(set(problems)))

    def test_all_dm_subpackages_importable(self):
        """逐個 dm 子套件 import 一次，確認冇漏檔。"""
        import importlib

        for module in [
            "dm", "dm.cli", "dm.config", "dm.offline", "dm.pipeline",
            "dm.reporting", "dm.verify",
            "dm.engine", "dm.engine.analyzer", "dm.engine.nlp",
            "dm.engine.operator", "dm.engine.recognizers", "dm.engine.zh_normalize",
            "dm.vault", "dm.vault.store", "dm.vault.export",
            "dm.io", "dm.io.base", "dm.io.docx_io", "dm.io.xlsx_io",
            "dm.io.pptx_io", "dm.io.csv_io", "dm.io.text_io",
        ]:
            importlib.import_module(module)


class TestDeliverableFiles:
    @pytest.mark.parametrize("name", [
        "README.md",
        "bootstrap.sh",
        "requirements-light.txt",
        "requirements-accurate.txt",
        "config/settings.yaml",
        "config/custom_recognizers.yaml",
        "benchmark/COMPARISON_REPORT.md",
    ])
    def test_required_deliverable_is_tracked(self, name):
        tracked = {p for p in _git("ls-files", "-z").split("\0") if p}
        assert name in tracked, f"{name} 冇被 git 追蹤"

    def test_vault_and_output_dirs_stay_ignored(self):
        """資料目錄必須繼續被忽略——vault 入面係再識別嘅鑰匙。"""
        for path in ("vault/mapping_table.xlsx", "output/processing_log.txt"):
            result = subprocess.run(
                ["git", "check-ignore", "-v", path],
                cwd=REPO, capture_output=True, text=True,
            )
            assert result.stdout.strip(), (
                f"{path} 應該被 .gitignore 排除但冇——"
                f"mapping table 入 git 等於洩漏再識別鑰匙"
            )


class TestWindowsScriptEncoding:
    """Windows PowerShell 5.1 讀冇 BOM 嘅 .ps1 會用系統編碼（繁中 Windows = cp950），
    入面啲中文會將個 script 讀到爛晒，報「缺少 '}'」之類嘅語法錯誤。
    所以有非 ASCII 字元嘅 .ps1 一定要存做 UTF-8 with BOM。"""

    @pytest.mark.parametrize("script", sorted(p.name for p in REPO.glob("*.ps1")))
    def test_ps1_has_utf8_bom(self, script):
        raw = (REPO / script).read_bytes()
        assert raw.isascii() or raw.startswith(b"\xef\xbb\xbf"), script

    @pytest.mark.parametrize("script", sorted(p.name for p in REPO.glob("*.ps1")))
    def test_ps1_never_redirects_native_stderr_in_powershell(self, script):
        """Windows PowerShell 5.1 + ``$ErrorActionPreference = 'Stop'``：用 ``2>&1``／``*>``
        重導向原生程式（py.exe、python.exe）嘅 stderr，每一行都會變成終止錯誤。
        ``py -3.13 --version`` 喺冇 3.13 嘅機會寫 stderr，成個安裝就停咗。
        重導向一律交俾 ``cmd /c "… 2>&1"`` 做。"""
        bad = [
            f"{n}: {line.strip()}"
            for n, line in enumerate((REPO / script).read_text(encoding="utf-8-sig").splitlines(), 1)
            if not line.lstrip().startswith("#")
            and re.search(r"\*>|2>", line)
            and "cmd /c" not in line
            and "Write-Host" not in line
        ]
        assert bad == [], bad


class TestStreamlitConfig:
    """GUI 唔可以有外連（使用統計）同埋只聽本機。"""

    def _config(self) -> str:
        path = Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml"
        assert path.exists(), ".streamlit/config.toml 唔見咗"
        return path.read_text(encoding="utf-8")

    def test_no_usage_stats(self):
        assert "gatherUsageStats = false" in self._config()

    def test_localhost_only(self):
        assert 'address = "127.0.0.1"' in self._config()
