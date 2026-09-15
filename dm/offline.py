"""離線加固：確保整個流程零外連。

背景（實測發現）
----------------
Presidio 嘅 ``EmailRecognizer`` 內部用 ``tldextract`` 驗證電郵域名，
而 ``tldextract`` 預設會喺第一次呼叫時去 publicsuffix.org **下載**最新
public suffix list。呢個行為違反「本地執行、唔連任何外部 API」嘅要求，
而且喺離線／受限網絡環境會拋一大堆 exception 再 fallback。

同樣地 ``spacy-curated-transformers``（accurate profile 用嘅 trf 模型）
可能喺載入時去撞 HuggingFace Hub。

呢個 module 必須喺 **import presidio 之前** 呼叫 :func:`harden`。
"""

from __future__ import annotations

import os

_HARDENED = False


def harden() -> None:
    """關閉所有已知嘅隱性外連。呼叫多次安全（idempotent）。"""
    global _HARDENED
    if _HARDENED:
        return

    # 1) HuggingFace / transformers：強制離線，唔好去 Hub 攞 tokenizer
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

    # 2) tldextract：只用套件自帶嘅 snapshot，永遠唔好去 publicsuffix.org
    #    suffix_list_urls=() 就係「唔准 fetch」，fallback_to_snapshot=True
    #    令佢改用 wheel 入面 bundled 嗰份清單。
    try:
        import tldextract

        tldextract.extract = tldextract.TLDExtract(
            suffix_list_urls=(),
            fallback_to_snapshot=True,
        )
    except Exception:  # pragma: no cover - tldextract 唔一定裝到
        pass

    _HARDENED = True


def assert_offline_ready() -> list[str]:
    """回傳未能加固嘅項目清單（空 list = 一切正常）。供 --self-check 用。"""
    harden()
    problems: list[str] = []

    try:
        import tldextract

        # 已 patch 嘅 instance 嘅 suffix_list_urls 應該係空
        if getattr(tldextract.extract, "suffix_list_urls", None):
            problems.append("tldextract 仍會嘗試連 publicsuffix.org")
    except Exception as exc:  # pragma: no cover
        problems.append(f"tldextract 檢查失敗: {exc}")

    if os.environ.get("HF_HUB_OFFLINE") != "1":
        problems.append("HF_HUB_OFFLINE 未設為 1")

    return problems
