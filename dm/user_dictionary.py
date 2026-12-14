"""使用者字典：``config/user_dictionary.yaml``。

點解唔直接改 ``custom_recognizers.yaml``
--------------------------------------
* 嗰個檔跟工具一齊發佈（入面係示範假資料同 regex 規則），更新工具時會被覆蓋；
  使用者自己加嘅真實名單唔可以因為更新而消失
* 介面要改寫個檔，用 YAML 重寫會洗走嗰度所有說明註解
* 呢個檔入面係**真實名稱**，所以喺 ``.gitignore`` 度排除，永遠唔入 git

載入時會合併入 ``RecognizerConfig``（term_lists）同 ``Settings``（never_mask）。
同一個詞如果示範字典都有，以使用者嘅類型為準。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from dm.engine.zh_normalize import normalize_key

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_USER_DICT = REPO_ROOT / "config" / "user_dictionary.yaml"

TYPE_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,29}$")
MIN_TERM_LENGTH = 2

# 介面顯示用；新類型冇 label 就顯示類型名
DEFAULT_LABELS = {
    "VENDOR": "供應商／客戶",
    "CLIENT": "客戶",
    "EMPLOYEE": "員工姓名及花名",
    "DEPARTMENT": "部門名稱",
    "SITE_NAME": "廠區／地點",
    "PROJECT": "項目代號",
    "PERSON": "人名",
    "ORGANIZATION": "機構名稱",
    "LOCATION": "地址／地點",
}

_HEADER = """\
# ===========================================================================
# 使用者字典 —— 入面係真實名稱：唔好上傳、唔好寄出、唔好放入 git
# 由介面「字典」分頁管理（亦可以用記事本改，格式跟下面）。
# 更新工具唔會覆蓋呢個檔。
# ===========================================================================
"""


def user_dict_path() -> Path:
    """預設路徑；``DM_USER_DICT`` 環境變數可以改（測試用嚟隔離開發者自己嘅字典）。"""
    env = os.environ.get("DM_USER_DICT")
    return Path(env) if env else DEFAULT_USER_DICT


def _clean(terms: Any) -> list[str]:
    out: list[str] = []
    for t in terms or []:
        t = str(t).strip()
        if t and t not in out:
            out.append(t)
    return out


@dataclass
class UserDictionary:
    terms: dict[str, list[str]] = field(default_factory=dict)   # 類型 → 詞
    labels: dict[str, str] = field(default_factory=dict)
    never_mask: list[str] = field(default_factory=list)

    def label(self, entity_type: str) -> str:
        return self.labels.get(entity_type) or DEFAULT_LABELS.get(entity_type, entity_type)

    def problems(self, shipped: Any = None) -> list[str]:
        """儲存前要修正嘅問題（空 list = 可以儲存）。

        示範字典（``custom_recognizers.yaml``）嘅詞唔算衝突：合併時以使用者為準。
        """
        errors: list[str] = []
        seen: dict[str, tuple[str, str]] = {}   # normalize key → (類型, 原文)
        for entity_type, terms in self.terms.items():
            if not TYPE_NAME_RE.match(entity_type):
                errors.append(
                    f"類型名「{entity_type}」唔啱：要用大楷英文字母開頭，"
                    "只可以有大楷英文、數字同底線，2–30 個字元（例如 BOSS、VENDOR）"
                )
                continue
            for term in _clean(terms):
                if len(term) < MIN_TERM_LENGTH:
                    errors.append(
                        f"「{term}」太短：單一個字會遮晒文件入面所有同樣嘅字，最少要 2 個字"
                    )
                    continue
                key = normalize_key(term)
                if key in seen and seen[key][0] != entity_type:
                    other_type, other_term = seen[key]
                    errors.append(
                        f"「{term}」同時喺 {other_type}（{other_term}）同 {entity_type}："
                        "一個詞只可以屬於一個類型"
                    )
                seen.setdefault(key, (entity_type, term))
        for term in _clean(self.never_mask):
            if normalize_key(term) in seen:
                errors.append(
                    f"「{term}」同時喺「要遮」同「唔使遮」清單：請刪走其中一邊"
                )
        return errors


def load_user_dictionary(path: str | Path | None = None) -> UserDictionary:
    p = Path(path) if path else user_dict_path()
    if not p.exists():
        return UserDictionary()
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    ud = UserDictionary(never_mask=_clean(raw.get("never_mask")))
    for spec in raw.get("term_lists") or []:
        entity_type = str(spec.get("entity_type", "")).strip()
        if not entity_type:
            continue
        ud.terms.setdefault(entity_type, [])
        for t in _clean(spec.get("terms")):
            if t not in ud.terms[entity_type]:
                ud.terms[entity_type].append(t)
        if spec.get("label"):
            ud.labels[entity_type] = str(spec["label"])
    return ud


def save_user_dictionary(ud: UserDictionary, path: str | Path | None = None) -> Path:
    """寫入（先寫暫存檔再替換，寫到一半斷電都唔會爛檔）。"""
    p = Path(path) if path else user_dict_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "term_lists": [
            {
                "entity_type": entity_type,
                "label": ud.label(entity_type),
                "terms": _clean(terms),
            }
            for entity_type, terms in ud.terms.items()
            if _clean(terms)
        ],
        "never_mask": _clean(ud.never_mask),
    }
    body = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(_HEADER + body, encoding="utf-8")
    os.replace(tmp, p)
    return p


def merge_term_lists(
    shipped: list[dict[str, Any]], ud: UserDictionary
) -> list[dict[str, Any]]:
    """將使用者字典併入 custom_recognizers.yaml 嘅 term_lists。

    * 同一類型 → 詞加落同一個 spec（一個類型一個 recognizer）
    * 同一個詞示範字典都有但類型唔同 → 由示範字典刪走，以使用者為準
    """
    user_keys = {
        normalize_key(t) for terms in ud.terms.values() for t in _clean(terms)
    }
    merged: list[dict[str, Any]] = []
    index: dict[str, dict[str, Any]] = {}
    for spec in shipped:
        spec = dict(spec)
        spec["terms"] = [
            t for t in (spec.get("terms") or [])
            if normalize_key(str(t)) not in user_keys
        ]
        merged.append(spec)
        index[spec.get("entity_type", "")] = spec
    for entity_type, terms in ud.terms.items():
        terms = [t for t in _clean(terms) if len(t) >= MIN_TERM_LENGTH]
        if not terms:
            continue
        if entity_type in index:
            existing = index[entity_type]["terms"]
            existing.extend(t for t in terms if t not in existing)
        else:
            spec = {
                "entity_type": entity_type,
                "label": ud.label(entity_type),
                "score": 1.0,
                "terms": terms,
            }
            merged.append(spec)
            index[entity_type] = spec
    return [s for s in merged if s.get("terms")]
