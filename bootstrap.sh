#!/usr/bin/env bash
#
# 一鍵安裝。
#
#   ./bootstrap.sh              # light profile（約 100MB）
#   ./bootstrap.sh accurate     # accurate profile（約 2GB，含 torch）
#
# 點解唔用 `python -m spacy download`
# ----------------------------------
# `spacy download` 會先去 spaCy 自己個 endpoint 查版本再轉去 GitHub，
# 喺公司 proxy／受限網絡下成日失敗而且錯誤訊息好難睇。
# 直接用 GitHub releases 嘅 wheel URL 穩陣好多，亦方便你先落載
# 個 .whl 再搬去離線機安裝。
#
set -euo pipefail

PROFILE="${1:-light}"
PYTHON="${PYTHON:-python3}"
VENV="${VENV:-.venv}"
SPACY_MODELS_BASE="https://github.com/explosion/spacy-models/releases/download"

case "$PROFILE" in
  light)    MODEL="zh_core_web_md";  EN_MODEL="en_core_web_md"  ;;
  accurate) MODEL="zh_core_web_trf"; EN_MODEL="en_core_web_trf" ;;
  *) echo "未知 profile：$PROFILE（可選 light / accurate）" >&2; exit 1 ;;
esac
MODEL_VERSION="3.8.0"
MODEL_URL="${SPACY_MODELS_BASE}/${MODEL}-${MODEL_VERSION}/${MODEL}-${MODEL_VERSION}-py3-none-any.whl"
EN_MODEL_URL="${SPACY_MODELS_BASE}/${EN_MODEL}-${MODEL_VERSION}/${EN_MODEL}-${MODEL_VERSION}-py3-none-any.whl"

echo "=== 脫敏工具安裝（profile: ${PROFILE}）==="
echo

# ---------------------------------------------------------------------------
# [0/5] 前置檢查
# ---------------------------------------------------------------------------
echo "[0/5] 前置檢查"

if [ ! -f "requirements-${PROFILE}.txt" ]; then
  echo "      ❌ 搵唔到 requirements-${PROFILE}.txt" >&2
  echo "         你而家喺：$(pwd)" >&2
  echo "         要喺 repo 根目錄執行呢個 script。" >&2
  exit 1
fi

# Python 版本：3.9 – 3.13。
#
# 上限唔係保守——`spacy-pkuseg`（zh_core_web_md 嘅中文分詞器硬依賴）
# 最新版 1.0.1 只出到 cp313 wheel。喺 3.14 上 pip 會嘗試由原始碼編譯，
# 需要 C compiler，實際上幾乎一定失敗。
PY_VER=$("$PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "")
if [ -z "$PY_VER" ]; then
  echo "      ❌ 執行唔到 ${PYTHON}。請設定 PYTHON 環境變數指向 Python 3.9–3.13。" >&2
  exit 1
fi
PY_MAJOR="${PY_VER%%.*}"
PY_MINOR="${PY_VER##*.}"
if [ "$PY_MAJOR" -ne 3 ] || [ "$PY_MINOR" -lt 9 ] || [ "$PY_MINOR" -gt 13 ]; then
  echo "      ❌ Python ${PY_VER} 唔支援（需要 3.9 – 3.13）" >&2
  if [ "$PY_MINOR" -gt 13 ]; then
    echo "         3.14+ 用唔到：中文分詞器 spacy-pkuseg 最新版只出到 cp313 wheel，" >&2
    echo "         pip 會嘗試由原始碼編譯，需要 C compiler。" >&2
  fi
  echo "         指定另一個版本：PYTHON=python3.12 ./bootstrap.sh ${PROFILE}" >&2
  exit 1
fi
echo "      ✓ Python ${PY_VER}（${PYTHON}）"

# ---------------------------------------------------------------------------
# [1/5] 虛擬環境
#
# 重要：`python -m venv` 對住一個**已存在**嘅目錄唔會清走 site-packages，
# 只會換個 interpreter。如果舊 venv 係用另一個 Python 版本建嘅，
# 就會變成「新 interpreter 配舊二進位套件」，錯誤訊息極難理解
#（例如 numpy 報「_multiarray_umath.cp314-win_amd64.pyd 不兼容 cpython-311」）。
# 所以要先驗證既有 venv 嘅版本。
# ---------------------------------------------------------------------------
echo "[1/5] 虛擬環境 $VENV"
if [ -d "$VENV" ]; then
  EXISTING=""
  if [ -f "$VENV/pyvenv.cfg" ]; then
    EXISTING=$(sed -n 's/^version[[:space:]]*=[[:space:]]*\([0-9]*\.[0-9]*\).*/\1/p' \
                 "$VENV/pyvenv.cfg" | head -1)
  fi
  if [ "$EXISTING" != "$PY_VER" ]; then
    echo "      ❌ 既有 $VENV 係用 Python ${EXISTING:-未知} 建嘅，但今次要用 ${PY_VER}" >&2
    echo "         混合兩個版本嘅二進位套件會出現極難理解嘅錯誤。" >&2
    echo "         請徹底重建：" >&2
    echo "             rm -rf $VENV && ./bootstrap.sh ${PROFILE}" >&2
    exit 1
  fi
  echo "      ✓ 沿用現有虛擬環境（Python ${EXISTING}）"
else
  echo "      建立虛擬環境…"
  "$PYTHON" -m venv --clear "$VENV"
fi
PIP="$VENV/bin/pip"
PY="$VENV/bin/python"

echo "[2/5] 安裝 Python 套件"
"$PIP" install --upgrade pip --quiet
"$PIP" install -r "requirements-${PROFILE}.txt"

echo "[3/5] 安裝中文 NER 模型 ${MODEL}"
if "$PY" -c "import ${MODEL}" 2>/dev/null; then
  echo "      已安裝，略過"
else
  echo "      由 GitHub 下載（約 78MB）…"
  if ! "$PIP" install "$MODEL_URL"; then
    echo "" >&2
    echo "      ❌ 模型下載失敗。" >&2
    echo "" >&2
    echo "      公司網絡最常見嘅原因係 SSL 檢查（Zscaler / Netskope 之類）" >&2
    echo "      令 pip 信唔過個證書。瀏覽器會信公司根證書，所以：" >&2
    echo "" >&2
    echo "        1. 用瀏覽器開呢條連結下載個 .whl：" >&2
    echo "           ${MODEL_URL}" >&2
    echo "" >&2
    echo "        2. 由本機檔案安裝：" >&2
    echo "           $PIP install ~/Downloads/${MODEL}-${MODEL_VERSION}-py3-none-any.whl" >&2
    echo "" >&2
    echo "        3. 再跑自我檢查：" >&2
    echo "           $PY -m dm selfcheck" >&2
    exit 1
  fi
fi

echo "      英文 NER 模型 ${EN_MODEL}（英文段落用；可選）"
if "$PY" -c "import ${EN_MODEL}" 2>/dev/null; then
  echo "      已安裝，略過"
elif ! "$PIP" install "$EN_MODEL_URL"; then
  # 英文模型係可選：冇佢工具照用，只係英文人名／公司名靠規則同字典
  echo "      ⚠ 英文模型下載失敗（唔影響中文）。之後可以用瀏覽器下載再安裝：" >&2
  echo "           ${EN_MODEL_URL}" >&2
  echo "           $PIP install ~/Downloads/${EN_MODEL}-${MODEL_VERSION}-py3-none-any.whl" >&2
fi

echo "[4/5] 自我檢查"
"$PY" -m dm selfcheck

cat <<'TIP'

=== 安裝完成 ===

試跑 demo（全部假資料）：

    .venv/bin/python demo/generate_demo.py
    DM_VAULT_PASSWORD='你的密碼' .venv/bin/python -m dm mask \
        --input demo/fixtures --project DEMO
    .venv/bin/python -m dm restore --input output --project DEMO

⚠ vault/ 入面嘅 mapping table 係再識別嘅鑰匙，
   唔好同已脫敏文件一齊寄出，唔好上傳去任何雲端服務。

TIP
