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
  light)    MODEL="zh_core_web_md"  ;;
  accurate) MODEL="zh_core_web_trf" ;;
  *) echo "未知 profile：$PROFILE（可選 light / accurate）" >&2; exit 1 ;;
esac
MODEL_VERSION="3.8.0"
MODEL_URL="${SPACY_MODELS_BASE}/${MODEL}-${MODEL_VERSION}/${MODEL}-${MODEL_VERSION}-py3-none-any.whl"

echo "=== 脫敏工具安裝（profile: ${PROFILE}）==="
echo

if [ ! -d "$VENV" ]; then
  echo "[1/4] 建立虛擬環境 $VENV"
  "$PYTHON" -m venv "$VENV"
else
  echo "[1/4] 沿用現有虛擬環境 $VENV"
fi
PIP="$VENV/bin/pip"
PY="$VENV/bin/python"

echo "[2/4] 安裝 Python 套件"
"$PIP" install --upgrade pip --quiet
"$PIP" install -r "requirements-${PROFILE}.txt"

echo "[3/4] 安裝中文 NER 模型 ${MODEL}"
if "$PY" -c "import ${MODEL}" 2>/dev/null; then
  echo "      已安裝，略過"
else
  echo "      由 ${MODEL_URL} 下載…"
  "$PIP" install "$MODEL_URL"
fi

echo "[4/4] 自我檢查"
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
