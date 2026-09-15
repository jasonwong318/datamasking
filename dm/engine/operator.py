"""Deterministic 替換 operator（Presidio Anonymizer 擴充點）。

點解唔可以用 lambda
-------------------
Presidio 嘅 ``OperatorConfig("custom", {"lambda": fn})`` 只會將**文字**
傳俾 ``fn``，收唔到 entity type。咁就分唔到「陳大文」要變 ``PERSON_001``
定 ``VENDOR_001``——所有嘢會撞埋同一條序號。

正解係 subclass ``Operator``，經 ``params`` 攞到 entity_type 同 vault。
``AnonymizerEngine.anonymize()`` 嘅 ``operators`` dict 本身就係以
entity_type 做 key，所以逐個 type 起一個 ``OperatorConfig`` 就傳得到。
"""

from __future__ import annotations

from typing import Any

from dm.offline import harden

harden()

from presidio_anonymizer.operators import Operator, OperatorType  # noqa: E402


class DeterministicReplace(Operator):
    """將實體換成 vault 分配嘅穩定代號（``PERSON_001`` 等）。"""

    NAME = "dm_replace"

    def operate(self, text: str, params: dict[str, Any] | None = None) -> str:
        params = params or {}
        vault = params["vault"]
        entity_type = params["entity_type"]
        return vault.code_for(
            entity_type,
            text,
            score=params.get("score", 0.0),
            source_file=params.get("source_file"),
            locator=params.get("locator"),
            from_dictionary=params.get("from_dictionary", False),
        )

    def validate(self, params: dict[str, Any] | None = None) -> None:
        params = params or {}
        for required in ("vault", "entity_type"):
            if required not in params:
                raise ValueError(f"dm_replace operator 缺少參數：{required}")

    def operator_name(self) -> str:
        return self.NAME

    def operator_type(self) -> OperatorType:
        return OperatorType.Anonymize
