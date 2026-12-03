"""輸出檔名同資料夾名脫敏。

檔名係最容易忽略嘅洩漏點：``陳大文訪談記錄.docx`` 遮完內容，如果輸出叫
``陳大文訪談記錄_masked.md``，上載俾 AI 嘅時候個名已經講晒。所以輸出路徑
入面每一個由輸入衍生出嚟嘅部件（子資料夾名、檔名）都要過一次偵測。
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from dm.engine.analyzer import forced_matches
from dm.io.base import apply_replacements

_FORBIDDEN = '<>:"/\\|?*'
MAX_COMPONENT = 100


class OutputNamer:
    def __init__(self, analyzer, vault, out_dir: Path) -> None:
        self.analyzer = analyzer
        self.vault = vault
        self.out_dir = Path(out_dir)
        self._issued: set[Path] = set()

    def mask_component(
        self, text: str, *, source_file: str, forced: Optional[dict[str, str]] = None
    ) -> str:
        """所有偵測（唔理信心分數、唔理 hold 政策）都換成代號。

        ``forced`` —— 今個檔案一定要遮嘅寫法（例如批註人名），檔名有就照遮。
        """
        detections = list(self.analyzer.analyze(text))
        if forced:
            detections += forced_matches(text, forced, detections)
        reps = []
        for d in detections:
            code = self.vault.code_for(
                d.entity_type,
                d.text,
                score=d.score,
                source_file=source_file,
                locator="filename",
                from_dictionary=d.is_custom,
            )
            reps.append((d.start, d.end, code))
        return apply_replacements(text, reps)

    def path_for(
        self,
        src: Path,
        suffix: str,
        rel_dir: Optional[Path] = None,
        *,
        forced: Optional[dict[str, str]] = None,
    ) -> Path:
        src = Path(src)
        parts = []
        if rel_dir is not None:
            parts = [
                _safe(self.mask_component(p, source_file=src.name, forced=forced))
                for p in Path(rel_dir).parts
                if p not in ("", ".")
            ]
        stem = _safe(self.mask_component(src.stem, source_file=src.name, forced=forced)) or "file"
        base = self.out_dir.joinpath(*parts)
        candidate = base / f"{stem}_masked{suffix}"
        n = 2
        while candidate in self._issued:
            candidate = base / f"{stem}_masked_{n}{suffix}"
            n += 1
        self._issued.add(candidate)
        return candidate


def _safe(name: str) -> str:
    cleaned = "".join("_" if ch in _FORBIDDEN or ord(ch) < 32 else ch for ch in name)
    cleaned = cleaned.strip().rstrip(". ")
    return cleaned[:MAX_COMPONENT]
