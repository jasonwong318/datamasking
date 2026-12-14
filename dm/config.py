"""設定檔載入（config/settings.yaml + config/custom_recognizers.yaml）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SETTINGS = REPO_ROOT / "config" / "settings.yaml"
DEFAULT_RECOGNIZERS = REPO_ROOT / "config" / "custom_recognizers.yaml"

# profile → spaCy 模型名
PROFILE_MODELS = {
    "light": "zh_core_web_md",
    "accurate": "zh_core_web_trf",
}

# profile → 英文 spaCy 模型名（英文段落用；未安裝就退回只用中文模型 + 規則）
PROFILE_EN_MODELS = {
    "light": "en_core_web_md",
    "accurate": "en_core_web_trf",
}


# 「用預設使用者字典」嘅標記（``None`` = 唔合併任何使用者字典）
USE_DEFAULT = object()


def _load_user_dict(user_dict: Any):
    from dm.user_dictionary import UserDictionary, load_user_dictionary, user_dict_path

    if user_dict is None:
        return UserDictionary()
    return load_user_dictionary(user_dict_path() if user_dict is USE_DEFAULT else user_dict)


@dataclass
class Policy:
    mask_floor: float = 0.35
    confident: float = 0.60
    low_score_policy: str = "mask"       # mask | hold | abort
    traditional_to_simplified: bool = True
    mask_amounts: bool = False
    mask_dates: bool = False
    builtin_rules: bool = True         # 公司後綴、稱謂人名（dm/engine/builtin_rules.py）
    english_ner: bool = True           # 英文段落用英文模型（未安裝會自動略過）
    post_mask_verify: bool = True

    def __post_init__(self) -> None:
        if self.low_score_policy not in {"mask", "hold", "abort"}:
            raise ValueError(
                f"low_score_policy 必須係 mask/hold/abort，收到 {self.low_score_policy!r}"
            )
        if not 0.0 <= self.mask_floor <= self.confident <= 1.0:
            raise ValueError(
                f"門檻不合理：需要 0 <= mask_floor({self.mask_floor}) "
                f"<= confident({self.confident}) <= 1"
            )


@dataclass
class Settings:
    profile: str = "light"
    language: str = "zh"
    policy: Policy = field(default_factory=Policy)
    entities: list[str] = field(default_factory=list)
    amount_entities: list[str] = field(default_factory=list)
    date_entities: list[str] = field(default_factory=list)
    never_mask: list[str] = field(default_factory=list)
    output_dir: Path = field(default_factory=lambda: REPO_ROOT / "output")
    vault_dir: Path = field(default_factory=lambda: REPO_ROOT / "vault")

    @property
    def model_name(self) -> str:
        if self.profile not in PROFILE_MODELS:
            raise ValueError(
                f"未知 profile {self.profile!r}，可選：{list(PROFILE_MODELS)}"
            )
        return PROFILE_MODELS[self.profile]

    @property
    def en_model_name(self) -> str:
        self.model_name  # 同一個 profile 檢查
        return PROFILE_EN_MODELS[self.profile]

    @classmethod
    def load(cls, path: str | Path | None = None, user_dict: Any = USE_DEFAULT) -> "Settings":
        """``user_dict``：使用者字典路徑（預設 config/user_dictionary.yaml；None = 唔合併）。"""
        p = Path(path) if path else DEFAULT_SETTINGS
        raw: dict[str, Any] = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        paths = raw.get("paths") or {}

        def _resolve(key: str, default: str) -> Path:
            v = Path(paths.get(key, default))
            return v if v.is_absolute() else REPO_ROOT / v

        return cls(
            profile=raw.get("profile", "light"),
            language=raw.get("language", "zh"),
            policy=Policy(**(raw.get("policy") or {})),
            entities=list(raw.get("entities") or []),
            amount_entities=list(raw.get("amount_entities") or []),
            date_entities=list(raw.get("date_entities", ["DATE_TIME"]) or []),
            never_mask=list(raw.get("never_mask") or [])
            + _load_user_dict(user_dict).never_mask,
            output_dir=_resolve("output_dir", "output"),
            vault_dir=_resolve("vault_dir", "vault"),
        )


@dataclass
class RecognizerConfig:
    """custom_recognizers.yaml 嘅內容。"""

    term_lists: list[dict[str, Any]] = field(default_factory=list)
    patterns: list[dict[str, Any]] = field(default_factory=list)
    amount_patterns: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def load(
        cls, path: str | Path | None = None, user_dict: Any = USE_DEFAULT
    ) -> "RecognizerConfig":
        """``user_dict``：使用者字典路徑（預設 config/user_dictionary.yaml；None = 唔合併）。"""
        from dm.user_dictionary import merge_term_lists

        p = Path(path) if path else DEFAULT_RECOGNIZERS
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        return cls(
            term_lists=merge_term_lists(
                list(raw.get("term_lists") or []), _load_user_dict(user_dict)
            ),
            patterns=list(raw.get("patterns") or []),
            amount_patterns=list(raw.get("amount_patterns") or []),
        )

    def entity_types(self, include_amounts: bool = False) -> list[str]:
        """呢個 config 涵蓋嘅所有 entity type。"""
        groups = [self.term_lists, self.patterns]
        if include_amounts:
            groups.append(self.amount_patterns)
        seen: list[str] = []
        for group in groups:
            for item in group:
                et = item.get("entity_type")
                if et and et not in seen:
                    seen.append(et)
        return seen
