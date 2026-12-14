"""Presidio NlpEngine 建構（中文 spaCy pipeline）。

必須喺 import presidio 之前呼叫 ``dm.offline.harden()``。
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from dm.offline import harden

harden()  # 一定要喺 presidio import 之前

from presidio_analyzer.nlp_engine import NlpEngine, NlpEngineProvider  # noqa: E402

# Presidio 載入預設 recognizer 時，會為每個唔支援嘅語言噴一條 warning
#（「UsSsnRecognizer supported languages: en, registry supported languages: zh」）。
# 呢啲係預期行為、對使用者冇意義，靜咗佢免得淹沒真正需要注意嘅訊息。
logging.getLogger("presidio-analyzer").setLevel(logging.ERROR)

# ---------------------------------------------------------------------------
# spaCy（OntoNotes 5 標籤）→ Presidio entity type 映射
#
# 唔明確寫呢個 mapping，Presidio 就唔會將 spaCy 嘅 ORG / GPE 等標籤
# 轉成佢自己嘅 entity type，結果就係「乜都揪唔到」。
# ---------------------------------------------------------------------------
MODEL_TO_PRESIDIO_ENTITY = {
    "PERSON": "PERSON",
    "PER": "PERSON",
    "ORG": "ORGANIZATION",
    "NORP": "NRP",
    "GPE": "LOCATION",
    "LOC": "LOCATION",
    "FAC": "LOCATION",
    "DATE": "DATE_TIME",
    "TIME": "DATE_TIME",
    "MONEY": "MONEY",
    "PERCENT": "PERCENT",
}

# 呢啲標籤對脫敏冇價值，而且誤報率高（例如「7」被當成 CARDINAL）
LABELS_TO_IGNORE = [
    "CARDINAL",
    "ORDINAL",
    "QUANTITY",
    "LANGUAGE",
    "EVENT",
    "LAW",
    "PRODUCT",
    "WORK_OF_ART",
]


def build_nlp_configuration(
    model_name: str, language: str = "zh", extra_models: tuple[tuple[str, str], ...] = ()
) -> dict[str, Any]:
    models = [{"lang_code": language, "model_name": model_name}]
    models += [{"lang_code": lang, "model_name": name} for lang, name in extra_models]
    return {
        "nlp_engine_name": "spacy",
        "models": models,
        "ner_model_configuration": {
            "model_to_presidio_entity_mapping": dict(MODEL_TO_PRESIDIO_ENTITY),
            "low_score_entity_names": [],
            "labels_to_ignore": list(LABELS_TO_IGNORE),
        },
    }


def model_installed(model_name: str) -> bool:
    import spacy.util

    return bool(spacy.util.is_package(model_name))


def model_install_command(model_name: str) -> str:
    return (
        "pip install https://github.com/explosion/spacy-models/releases/"
        f"download/{model_name}-3.8.0/{model_name}-3.8.0-py3-none-any.whl"
    )


@lru_cache(maxsize=4)
def create_nlp_engine(
    model_name: str, language: str = "zh", extra_models: tuple[tuple[str, str], ...] = ()
) -> NlpEngine:
    """建立（並快取）Presidio NlpEngine。載入 trf 要幾秒，所以快取。

    ``extra_models`` 係額外語言嘅 ``(lang_code, model_name)``，例如英文模型。

    模型冇裝就即刻報錯：Presidio 自己會靜靜 ``spacy download``
    （成 GB、要上網），違反「本機執行」原則。
    """
    try:
        for name in [model_name] + [m for _, m in extra_models]:
            if not model_installed(name):
                raise OSError(f"未安裝 {name}")
        return NlpEngineProvider(
            nlp_configuration=build_nlp_configuration(model_name, language, extra_models)
        ).create_engine()
    except OSError as exc:
        raise RuntimeError(
            f"載入唔到 spaCy 模型 {model_name!r}。\n"
            f"請先執行 ./bootstrap.sh，或手動安裝：\n"
            f"  {model_install_command(model_name)}\n"
            f"原始錯誤：{exc}"
        ) from exc
