"""脫敏 / 還原主流程。

完全唔知道自己處理緊邊種檔案——所有格式差異都被 ``dm.io`` 嘅
``TextSegment`` 抽象掉。
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dm.config import RecognizerConfig, Settings
from dm.engine.analyzer import (
    Detection,
    MaskingAnalyzer,
    TermSweeper,
    force_whole_span,
    forced_surfaces,
)
from dm.engine.operator import DeterministicReplace
from dm.engine.zh_normalize import normalize_key
from dm.export.model import ExportOptions
from dm.io.base import TextSegment, apply_replacements, get_handler
from dm.naming import OutputNamer
from dm.offline import harden
from dm.vault import Vault

harden()

from presidio_analyzer import RecognizerResult  # noqa: E402
from presidio_anonymizer import AnonymizerEngine  # noqa: E402
from presidio_anonymizer.entities import OperatorConfig  # noqa: E402


MODES = ("ai", "keep")

# 原格式模式唔會處理嘅位置——呢個模式已凍結，唔再補漏
KEEP_FORMAT_WARNING = (
    "原格式模式唔會處理圖片、內嵌物件、圖表數據、樞紐分析快取、批註人名清單"
    "（people.xml）、以數字儲存嘅電話號碼。唔建議將呢個輸出上載俾 AI；"
    "請改用預設嘅 AI 版本。"
)
_OFFICE_SUFFIXES = {".docx", ".xlsx", ".xlsm", ".pptx"}


# ---------------------------------------------------------------------------
# 結果資料結構
# ---------------------------------------------------------------------------

@dataclass
class DetectionRecord:
    """一次偵測嘅完整紀錄（供 log / 覆核清單 / mapping table 用）。"""

    code: str
    entity_type: str
    surface: str
    score: float
    locator: str
    source_file: str
    from_dictionary: bool
    decision: str


@dataclass
class MaskResult:
    source: Path
    output: Path | None = None
    records: list[DetectionRecord] = field(default_factory=list)
    stats: Counter = field(default_factory=Counter)
    review_items: list[DetectionRecord] = field(default_factory=list)
    held_items: list[DetectionRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata_actions: list[str] = field(default_factory=list)
    leaks: list[str] = field(default_factory=list)
    residual_warnings: list[str] = field(default_factory=list)
    dropped: Counter = field(default_factory=Counter)
    aborted: bool = False
    abort_reason: str = ""
    verify: "object | None" = None

    @property
    def ok(self) -> bool:
        return not self.aborted and not self.leaks and self.output is not None


@dataclass
class RestoreResult:
    source: Path
    output: Path | None = None
    restored: Counter = field(default_factory=Counter)
    unknown_codes: Counter = field(default_factory=Counter)

    @property
    def total(self) -> int:
        return sum(self.restored.values())


# ---------------------------------------------------------------------------
# 脫敏
# ---------------------------------------------------------------------------

class Masker:
    """一個 Masker 可以連續處理多個檔案，共用同一個 vault（跨檔案代號一致）。"""

    def __init__(
        self,
        settings: Settings,
        recognizer_config: RecognizerConfig,
        vault: Vault,
        *,
        mode: str = "ai",
        export_options: Optional[ExportOptions] = None,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"mode 必須係 {MODES} 其中之一，收到 {mode!r}")
        self.mode = mode
        self.export_options = export_options or ExportOptions()
        self.settings = settings
        self.policy = settings.policy
        self.vault = vault
        self.recognizer_config = recognizer_config
        self.analyzer = MaskingAnalyzer(settings, recognizer_config)
        self.namer = OutputNamer(self.analyzer, vault, settings.output_dir)
        self.anonymizer = AnonymizerEngine()
        # 註冊自訂 deterministic operator（Presidio 官方擴充點）
        self.anonymizer.add_anonymizer(DeterministicReplace)

    # ------------------------------------------------------------------
    def mask_file(
        self,
        input_path: str | Path,
        output_path: Path | None = None,
        *,
        rel_dir: Optional[Path] = None,
    ) -> MaskResult:
        src = Path(input_path)
        if not src.exists():
            raise FileNotFoundError(f"搵唔到輸入檔案：{src}")

        result = MaskResult(source=src)
        handler = get_handler(src, mode=self.mode, options=self.export_options)
        segments = handler.segments()
        result.dropped = Counter(getattr(handler, "dropped", None) or {})
        if self.mode == "keep" and src.suffix.lower() in _OFFICE_SUFFIXES:
            result.warnings.append(KEEP_FORMAT_WARNING)

        # ---- 第一輪：偵測全部段落，決定去留 ----
        planned: list[tuple[TextSegment, list[Detection]]] = []
        for seg in segments:
            detections = self.analyzer.analyze(seg.text)
            if seg.force_entity:
                detections = force_whole_span(seg.text, detections, seg.force_entity)
            # 保護區（Markdown code block / inline code）嘅語意：
            #
            #   豁免  規則式 regex 同 NER 猜測
            #         —— code block 入面嘅 ``V1``、``user_name`` 係程式
            #            識別碼，遮咗會搞爛你貼落去嘅範例程式
            #   唔豁免 精準名單（term_lists）
            #         —— 「陳大文」寫喺 ``` 入面一樣會隨文件送去雲端 AI，
            #            一樣係洩漏，冇得豁免
            #
            # 呢條界線同後掃驗證嘅判斷一致：驗證只將精準名單同 vault
            # 記錄過嘅實體當作硬洩漏，regex 殘留就出警告等你自己睇。
            detections = [
                d
                for d in detections
                if d.exact_term or not seg.is_protected(d.start, d.end)
            ]
            if detections:
                planned.append((seg, detections))

        # ---- 一致性掃描：已決定要遮嘅寫法（今個檔 + 專案 vault）一律遮 ----
        sweeper = self._sweeper(planned)
        if sweeper:
            by_seg = {id(seg): dets for seg, dets in planned}
            for seg in segments:
                dets = by_seg.setdefault(id(seg), [])
                dets.extend(sweeper.matches(seg.text, dets, seg.is_protected))
            planned = [(seg, by_seg[id(seg)]) for seg in segments if by_seg[id(seg)]]

        # ---- abort 政策：有低信心項目就唔出檔，逼人手覆核 ----
        if self.policy.low_score_policy == "abort":
            low = [
                d
                for _, dets in planned
                for d in dets
                if self.analyzer.is_low_confidence(d)
            ]
            if low:
                result.aborted = True
                result.abort_reason = (
                    f"low_score_policy=abort：有 {len(low)} 個低信心偵測未經人手覆核，"
                    f"拒絕輸出。請覆核後將確認嘅實體加入 custom_recognizers.yaml，"
                    f"或改用 --low-score-policy mask。"
                )
                for _, dets in planned:
                    for d in dets:
                        if self.analyzer.is_low_confidence(d):
                            result.review_items.append(
                                self._record(d, "", src, "abort")
                            )
                return result

        # ---- 第二輪：分配代號 + 替換 ----
        for seg, detections in planned:
            to_mask = [d for d in detections if d.decision == "mask"]
            for d in detections:
                if d.decision == "hold":
                    rec = self._record(d, "", src, "hold")
                    result.held_items.append(rec)
                    result.review_items.append(rec)
                    result.warnings.append(
                        f"[HOLD] {d.entity_type} '{d.text}' @ {seg.locator} "
                        f"(score={d.score:.2f}) 保留原文未遮蔽"
                    )

            if not to_mask:
                continue

            # 先分配代號（帶齊 metadata），operator 之後只做查表，唔會重複計數
            codes: dict[int, str] = {}
            for d in to_mask:
                code = self.vault.code_for(
                    d.entity_type,
                    d.text,
                    score=d.score,
                    source_file=src.name,
                    locator=seg.locator,
                    from_dictionary=d.is_custom,
                )
                codes[d.start] = code
                rec = self._record(d, code, src, "mask")
                result.records.append(rec)
                result.stats[d.entity_type] += 1
                if self.analyzer.is_low_confidence(d):
                    result.review_items.append(rec)

            seg.write([(d.start, d.end, codes[d.start]) for d in to_mask])

        # ---- metadata 清洗（docx 作者／公司係經典洩漏點）----
        result.metadata_actions = handler.scrub_metadata()

        # ---- 寫檔 ----
        suffix = getattr(handler, "output_suffix", src.suffix)
        out = (
            Path(output_path)
            if output_path
            else self.namer.path_for(src, suffix, rel_dir, sweeper=sweeper)
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        handler.save(out)
        result.output = out

        if self.analyzer.degraded_segments:
            result.warnings.append(
                f"有 {self.analyzer.degraded_segments} 段文字嘅繁簡轉換退化成逐字模式"
                f"（品質略降，offset 仍然對齊）"
            )

        formula_cells = getattr(handler, "formula_cells", None)
        if formula_cells:
            result.warnings.append(
                f"有 {len(formula_cells)} 個公式儲存格未處理（改動會爆咗條公式）："
                f"{', '.join(formula_cells[:8])}"
                f"{' …' if len(formula_cells) > 8 else ''}"
            )

        # ---- 後掃驗證：重新由磁碟讀返個輸出檔，獨立掃一次 ----
        if self.policy.post_mask_verify:
            from dm.verify import verify_output

            try:
                report = verify_output(
                    out,
                    self.settings,
                    self.recognizer_config,
                    self.vault,
                    readback=getattr(handler, "readback", None),
                    allowed_parts=getattr(handler, "allowed_parts", None),
                    extra_names=self._name_parts(out),
                )
            except Exception:
                # 驗證唔到 = 未經驗證，同揪到殘留一樣唔可以留低個輸出檔
                try:
                    out.unlink()
                except OSError:
                    pass
                raise
            result.verify = report
            result.residual_warnings = list(report.residual_warnings)
            if report.leaks:
                result.leaks = [str(leak) for leak in report.leaks]
                # ★ 揪到已知實體殘留 = 控制失效。刪走輸出檔，唔好俾人誤用。
                try:
                    out.unlink()
                except OSError:
                    pass
                result.output = None
        return result

    # ------------------------------------------------------------------
    def anonymize_text(
        self, text: str, detections: list[Detection], src: Path, locator: str = ""
    ) -> str:
        """用 Presidio Anonymizer + deterministic operator 替換一段**純文字**。

        ``mask_file()`` 嘅主路徑係用區間交俾各格式 handler 自己剪接
        （因為 docx/pptx 需要逐個 run 處理先保得住格式）。呢個方法係
        純文字捷徑，亦都係 Presidio Anonymizer 整合嘅參考實作，
        benchmark 同測試會用到。"""
        seg = TextSegment(text=text, locator=locator, write=lambda _: None)
        results = [
            RecognizerResult(
                entity_type=d.entity_type, start=d.start, end=d.end, score=d.score
            )
            for d in detections
        ]
        # operators dict 以 entity_type 為 key，所以 entity_type 可以經 params 傳入
        # ——呢個就係 lambda operator 做唔到、而必須 subclass Operator 嘅原因。
        by_type: dict[str, list[Detection]] = {}
        for d in detections:
            by_type.setdefault(d.entity_type, []).append(d)

        operators = {
            entity_type: OperatorConfig(
                DeterministicReplace.NAME,
                {
                    "vault": self.vault,
                    "entity_type": entity_type,
                    "score": max(d.score for d in group),
                    "source_file": src.name,
                    "locator": seg.locator,
                    "from_dictionary": any(d.is_custom for d in group),
                    # 代號已經喺上面分配咗，呢度淨係查表，唔好重複計數
                    "count": False,
                },
            )
            for entity_type, group in by_type.items()
        }
        return self.anonymizer.anonymize(
            text=seg.text, analyzer_results=results, operators=operators
        ).text

    # ------------------------------------------------------------------
    def _sweeper(self, planned: list[tuple[TextSegment, list[Detection]]]) -> TermSweeper:
        """要一致遮蔽嘅寫法：強制實體 → 今個檔決定遮嘅 → vault 以前遮過嘅。

        同後掃驗證嘅硬失敗範圍一致；短數字（``is_weak_term``）唔掃，
        否則「30 日」「第 31 條」呢啲商業內容會被成批遮走。
        """
        from dm.verify import is_weak_term

        terms = forced_surfaces(planned)
        for _seg, detections in planned:
            for d in detections:
                if d.decision == "mask":
                    terms.setdefault(d.text, d.entity_type)
        never = {normalize_key(t) for t in self.settings.never_mask if t}
        for entry in self.vault.entries():
            for form in entry.surface_forms:
                if normalize_key(form.strip()) not in never:
                    terms.setdefault(form.strip(), entry.entity_type)
        return TermSweeper({
            t: et for t, et in terms.items()
            if len(t.strip()) >= 2 and not is_weak_term(t, False)
        })

    def _record(
        self, d: Detection, code: str, src: Path, decision: str
    ) -> DetectionRecord:
        return DetectionRecord(
            code=code,
            entity_type=d.entity_type,
            surface=d.text,
            score=d.score,
            locator="",
            source_file=src.name,
            from_dictionary=d.is_custom,
            decision=decision,
        )

    def _name_parts(self, out: Path) -> tuple[str, ...]:
        """輸出路徑入面由我哋決定嘅部分（相對 output_dir），交俾後掃驗證查檔名。"""
        try:
            return Path(out).resolve().relative_to(
                Path(self.settings.output_dir).resolve()
            ).parts
        except ValueError:
            return (Path(out).name,)


# ---------------------------------------------------------------------------
# 還原
# ---------------------------------------------------------------------------

def build_code_pattern(entity_types: list[str]) -> re.Pattern[str]:
    """建構代號配對 regex。

    兩個關鍵細節：

    * **大小寫不敏感** —— 雲端 AI 有時會將 ``PERSON_001`` 寫成 ``Person_001``

    * **唔用 ``\\b``** —— ``\\b`` 對 CJK 無效：``PERSON_001的`` 入面
      ``1`` 同 ``的`` 之間冇 word boundary，用 ``\\b`` 會配對唔到。
      改用 ``(?![0-9])`` 尾部守衛，咁樣仍然防止 ``PERSON_001``
      誤配 ``PERSON_0011``，但容許中文緊貼喺後面。

    * **前導守衛只擋字母，唔擋數字** —— 兩個相鄰嘅實體會產生貼住嘅代號
      （``PERSON_001VENDOR_002``）。如果用 ``(?<![A-Za-z0-9])``，第二個
      代號前面係數字 ``1``，就會配對唔到而**靜靜地還原唔到**——
      呢種錯喺生產環境極難發現。用 ``(?<![A-Za-z])`` 就照樣擋到
      ``MYPERSON_001`` 呢類假陽性，同時容許代號相鄰。
    """
    if not entity_types:
        return re.compile(r"(?!x)x")  # 永不匹配
    # ``(?:\\)?_``：Markdown 會將 ``_`` 轉義做 ``\\_``，AI 回覆成日照抄——
    # 類型名入面嘅底線（``DATE\\_TIME``）都一樣
    alts = "|".join(
        re.escape(t).replace("_", r"(?:\\)?_")
        for t in sorted(entity_types, key=len, reverse=True)
    )
    return re.compile(
        rf"(?<![A-Za-z])({alts})(?:\\)?_([0-9]{{3,}})(?![0-9])", re.IGNORECASE
    )


class Restorer:
    """將已脫敏文件（或 AI 嘅輸出）入面嘅代號還原做真實名稱。"""

    def __init__(self, vault: Vault) -> None:
        self.vault = vault
        self.entity_types = sorted({e.entity_type for e in vault.entries()})
        self.pattern = build_code_pattern(self.entity_types)

    def restore_file(
        self, input_path: str | Path, output_path: Path | None = None
    ) -> RestoreResult:
        src = Path(input_path)
        if not src.exists():
            raise FileNotFoundError(f"搵唔到輸入檔案：{src}")

        result = RestoreResult(source=src)
        handler = get_handler(src)

        for seg in handler.segments():
            spans, restored, unknown = self._restore_spans(seg.text)
            result.restored.update(restored)
            result.unknown_codes.update(unknown)
            if spans:
                seg.write(spans)

        out = Path(output_path) if output_path else src.with_name(
            f"{src.stem.removesuffix('_masked')}_restored{src.suffix}"
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        handler.save(out)
        result.output = out
        return result

    def restore_text(self, text: str) -> tuple[str, Counter, Counter]:
        """還原一段貼上嚟嘅文字（例如 AI 回覆）。

        回傳（還原後文字、按類型還原數、未知代號）。
        """
        spans, restored, unknown = self._restore_spans(text)
        return apply_replacements(text, spans), restored, unknown

    def _restore_spans(
        self, text: str
    ) -> tuple[list[tuple[int, int, str]], Counter, Counter]:
        """搵出所有代號並算出替換區間（同 mask 側一樣嘅介面）。"""
        restored: Counter = Counter()
        unknown: Counter = Counter()
        spans: list[tuple[int, int, str]] = []

        for m in self.pattern.finditer(text):
            code = f"{m.group(1).replace(chr(92), '').upper()}_{m.group(2)}"
            entry = self.vault.lookup(code)
            if entry is None:
                # AI 幻覺出嚟嘅代號：原封不動保留，但記入警告
                unknown[code] += 1
                continue
            restored[entry.entity_type] += 1
            spans.append((m.start(), m.end(), entry.canonical))

        return spans, restored, unknown
