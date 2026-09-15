"""對比報告：逐層加強對偵測率嘅影響。

四組配置（逐層疊加，睇清楚每一層貢獻幾多）
------------------------------------------
A. Presidio 完全預設      —— pip install presidio 之後乜都唔改，英文模型
B. + 中文 NlpEngine       —— 接上 zh_core_web_*，但無任何中文強化
C. + 中文強化             —— 繁簡正規化、HK/CN 電話區碼、虛詞誤報過濾
D. + 公司字典             —— 完整方案（自訂 term_lists + regex）

評分方法
--------
唔用 entity type 比對——因為同一個實體喺 A 組叫 PERSON、喺 D 組叫
EMPLOYEE，用類型比對會不公平地懲罰自訂字典。改為用**字元覆蓋**衡量，
因為實際重要嘅係「應該遮嘅字元有冇被遮」：

* **實體召回率**：ground truth 實體被**完整**覆蓋嘅比率
* **漏報數**：完全冇覆蓋到嘅實體數（最關鍵指標——每一個都係潛在洩漏）
* **部分遮蔽數**：只遮咗一半嘅實體（仍然係洩漏，而且更隱蔽）
* **字元精確率**：被遮字元入面，真係屬於敏感實體嘅比例（衡量過度遮蔽）
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dm.config import RecognizerConfig, Settings  # noqa: E402
from dm.offline import harden  # noqa: E402

harden()

from presidio_analyzer import AnalyzerEngine  # noqa: E402
from presidio_analyzer.nlp_engine import NlpEngineProvider  # noqa: E402

GT_PATH = REPO / "demo" / "fixtures" / "ground_truth.json"
REPORT_PATH = REPO / "benchmark" / "COMPARISON_REPORT.md"


# ---------------------------------------------------------------------------
@dataclass
class Score:
    total_entities: int = 0
    fully_covered: int = 0
    partially_covered: int = 0
    missed: int = 0
    masked_chars: int = 0
    sensitive_chars_masked: int = 0
    total_sensitive_chars: int = 0
    by_type: dict[str, list[int]] = field(default_factory=dict)  # type → [命中, 總數]
    missed_examples: list[str] = field(default_factory=list)
    elapsed: float = 0.0

    @property
    def recall(self) -> float:
        return self.fully_covered / self.total_entities if self.total_entities else 0.0

    @property
    def char_precision(self) -> float:
        return (
            self.sensitive_chars_masked / self.masked_chars
            if self.masked_chars
            else 0.0
        )

    @property
    def char_recall(self) -> float:
        return (
            self.sensitive_chars_masked / self.total_sensitive_chars
            if self.total_sensitive_chars
            else 0.0
        )

    @property
    def f1(self) -> float:
        p, r = self.char_precision, self.char_recall
        return 2 * p * r / (p + r) if (p + r) else 0.0


def evaluate(segments: list[dict], detect) -> Score:
    """用 ``detect(text) -> [(start, end), ...]`` 評分。"""
    score = Score()
    start_time = time.time()

    for seg in segments:
        text = seg["text"]
        spans = seg["spans"]
        try:
            detected = detect(text)
        except Exception:
            detected = []

        masked_chars: set[int] = set()
        for s, e in detected:
            masked_chars.update(range(s, e))
        score.masked_chars += len(masked_chars)

        sensitive_chars: set[int] = set()
        for span in spans:
            sensitive_chars.update(range(span["start"], span["end"]))
        score.total_sensitive_chars += len(sensitive_chars)
        score.sensitive_chars_masked += len(masked_chars & sensitive_chars)

        for span in spans:
            score.total_entities += 1
            entity_type = span["entity_type"]
            bucket = score.by_type.setdefault(entity_type, [0, 0])
            bucket[1] += 1

            covered = sum(
                1 for i in range(span["start"], span["end"]) if i in masked_chars
            )
            length = span["end"] - span["start"]
            if covered == length:
                score.fully_covered += 1
                bucket[0] += 1
            elif covered > 0:
                score.partially_covered += 1
                if len(score.missed_examples) < 12:
                    score.missed_examples.append(f"[部分] {span['text']!r}")
            else:
                score.missed += 1
                if len(score.missed_examples) < 12:
                    score.missed_examples.append(f"[漏報] {span['text']!r}")

    score.elapsed = time.time() - start_time
    return score


# ---------------------------------------------------------------------------
def make_presidio_baseline(model: str, language: str):
    """A / B 組：原汁原味嘅 Presidio，唔加任何嘢。"""
    conf = {
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": language, "model_name": model}],
    }
    engine = AnalyzerEngine(
        nlp_engine=NlpEngineProvider(nlp_configuration=conf).create_engine(),
        supported_languages=[language],
    )

    def detect(text: str) -> list[tuple[int, int]]:
        return [
            (r.start, r.end)
            for r in engine.analyze(text=text, language=language)
            if r.score >= 0.35
        ]

    return detect


def make_dm_detector(*, with_dictionary: bool, profile: str):
    """C / D 組：本工具嘅偵測層。"""
    from dm.engine.analyzer import MaskingAnalyzer

    settings = Settings.load()
    settings.profile = profile
    recognizers = (
        RecognizerConfig.load() if with_dictionary else RecognizerConfig()
    )
    analyzer = MaskingAnalyzer(settings, recognizers)

    def detect(text: str) -> list[tuple[int, int]]:
        return [(d.start, d.end) for d in analyzer.analyze(text)]

    return detect


# ---------------------------------------------------------------------------
def make_stale_dictionary_detector(profile: str, drop: set[str]):
    """模擬「字典未更新」：將指定實體由字典移走。

    D 組喺 demo 上攞到 100%，係因為字典啱啱好覆蓋晒所有 demo 實體。
    但實際運作中一定會有**啱啱先出現、字典未收錄**嘅供應商或者新同事。
    呢組就係量度嗰陣時仲剩返幾多保護。
    """
    from dm.engine.analyzer import MaskingAnalyzer

    settings = Settings.load()
    settings.profile = profile
    full = RecognizerConfig.load()
    stale = RecognizerConfig(
        term_lists=[
            {**spec, "terms": [t for t in (spec.get("terms") or []) if t not in drop]}
            for spec in full.term_lists
        ],
        patterns=full.patterns,
        amount_patterns=full.amount_patterns,
    )
    stale.term_lists = [s for s in stale.term_lists if s["terms"]]
    analyzer = MaskingAnalyzer(settings, stale)

    def detect(text: str) -> list[tuple[int, int]]:
        return [(d.start, d.end) for d in analyzer.analyze(text)]

    return detect


# 模擬「上季之後先加入嘅供應商同新同事」——字典仲未收錄
STALE_DROP = {
    "恒基五金貿易行", "恒基五金",
    "何嘉欣", "Kathy Ho",
    "周志強", "Keith Chow",
}


def run(profile: str = "light") -> list[tuple[str, Score]]:
    data = json.loads(GT_PATH.read_text(encoding="utf-8"))
    segments = data["segments"]
    model = Settings.load().model_name if profile == "light" else "zh_core_web_trf"
    if profile == "light":
        model = "zh_core_web_md"

    configs = [
        ("A. Presidio 完全預設（英文模型）", lambda: make_presidio_baseline("en_core_web_sm", "en")),
        ("B. + 中文 NlpEngine", lambda: make_presidio_baseline(model, "zh")),
        ("C. + 中文強化（繁簡／區碼／虛詞過濾）", lambda: make_dm_detector(with_dictionary=False, profile=profile)),
        ("D. + 公司字典（完整方案）", lambda: make_dm_detector(with_dictionary=True, profile=profile)),
        ("E. 字典過期（新供應商／新同事未收錄）", lambda: make_stale_dictionary_detector(profile, STALE_DROP)),
    ]

    results = []
    for label, factory in configs:
        print(f"  跑緊 {label} …", flush=True)
        results.append((label, evaluate(segments, factory())))
    return results


def format_report(all_results: dict[str, list[tuple[str, Score]]], total: int) -> str:
    lines = [
        "# 對比報告：逐層強化對偵測率嘅影響",
        "",
        "> 本報告由 `benchmark/run_benchmark.py` 自動生成。",
        "> 測試資料係 `demo/generate_demo.py` 程式化生成嘅**虛構假資料**，",
        "> 因為文件由程式砌出嚟，每個實體嘅確切字元位置都係已知嘅，",
        "> 所以以下數字係自動計算，唔係肉眼數。",
        "",
        f"測試集：**{total} 個標註實體**，涵蓋訪談記錄、供應商盡調、",
        "關連交易文件、審計底稿表格四種文件類型（全部繁體中文）。",
        "",
        "## 四組配置",
        "",
        "| 組別 | 內容 |",
        "|---|---|",
        "| **A** | Presidio 完全預設——`pip install presidio-analyzer` 之後乜都唔改 |",
        "| **B** | 加上中文 spaCy NlpEngine，但無任何中文強化 |",
        "| **C** | 加上繁簡正規化、HK/CN 電話區碼、中文虛詞誤報過濾 |",
        "| **D** | 加上公司專屬字典（`custom_recognizers.yaml`）——完整方案 |",
        "",
        "## 評分方法",
        "",
        "唔用 entity type 比對：同一個實體喺 A 組叫 `PERSON`、喺 D 組叫 `EMPLOYEE`，",
        "用類型比對會不公平地懲罰自訂字典。改為用**字元覆蓋**衡量，",
        "因為實際重要嘅係「應該遮嘅字元有冇被遮」。",
        "",
        "- **實體召回率** — ground truth 實體被**完整**覆蓋嘅比率",
        "- **漏報** — 完全冇覆蓋到（每一個都係潛在洩漏，**最關鍵指標**）",
        "- **部分遮蔽** — 只遮咗一半（仍然係洩漏，而且更隱蔽）",
        "- **字元精確率** — 被遮字元入面真係敏感嘅比例（衡量過度遮蔽）",
        "",
    ]

    for profile, results in all_results.items():
        model = "zh_core_web_md" if profile == "light" else "zh_core_web_trf"
        lines += [
            f"## Profile `{profile}`（{model}）",
            "",
            "| 配置 | 實體召回率 | 漏報 | 部分遮蔽 | 字元精確率 | 字元 F1 | 耗時 |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for label, score in results:
            lines.append(
                f"| {label} | **{score.recall:.1%}** | "
                f"**{score.missed}** | {score.partially_covered} | "
                f"{score.char_precision:.1%} | {score.f1:.3f} | "
                f"{score.elapsed:.1f}s |"
            )
        lines.append("")

        baseline = results[0][1]
        full = results[3][1]
        stale = results[4][1]
        lines += [
            f"**由 A 到 D**：實體召回率 {baseline.recall:.1%} → {full.recall:.1%}，"
            f"漏報由 **{baseline.missed} 個減到 {full.missed} 個**"
            f"（{total} 個實體之中）。",
            "",
            "### ⚠ 關於 D 組嘅 100%——必須睇埋 E 組",
            "",
            f"D 組攞到 {full.recall:.1%} 召回率，係因為 demo 用嘅字典啱啱好",
            "覆蓋晒所有測試實體。**呢個唔係你日常會遇到嘅情況。**",
            "",
            "實際運作中一定會出現啱啱先接觸、字典未收錄嘅供應商同新同事。",
            "E 組就係模擬呢個情況：將 3 個實體（一間供應商 + 兩位同事，",
            "連埋佢哋嘅簡稱同花名）由字典移走，其他嘢完全唔變。",
            "",
            f"結果：召回率跌到 **{stale.recall:.1%}**，漏報 **{stale.missed} 個**。",
            "",
            "**對內部審計嘅意思**：",
            "",
            "- `custom_recognizers.yaml` 唔係一次性設定，係**需要持續維護嘅控制**。",
            "  字典過期 = 控制失效。建議每個審計項目開始前更新一次供應商同人員名單。",
            "- 正因為字典一定會有缺口，所以**後掃驗證同待覆核清單唔可以慳**。",
            "  NER 仍然會揪到部分未收錄嘅實體（低信心分數），",
            "  照遮之後入覆核清單——你確認咗就加返入字典，形成閉環。",
            "",
        ]

        # 逐個 entity type 睇
        types = sorted({t for _, s in results for t in s.by_type})
        lines += [
            "### 按實體類型嘅召回率",
            "",
            "| 實體類型 | 總數 | " + " | ".join(l.split(".")[0] for l, _ in results) + " |",
            "|---|---:|" + "---:|" * len(results),
        ]
        for entity_type in types:
            total_n = next(
                (s.by_type[entity_type][1] for _, s in results if entity_type in s.by_type),
                0,
            )
            cells = []
            for _, s in results:
                hit, n = s.by_type.get(entity_type, [0, 0])
                cells.append(f"{hit / n:.0%}" if n else "—")
            lines.append(f"| {entity_type} | {total_n} | " + " | ".join(cells) + " |")
        lines.append("")

        for idx, heading in ((3, "完整方案（D）"), (4, "字典過期（E）")):
            lines += [f"### {heading} 仍然遮唔到嘅實體", ""]
            missed = results[idx][1].missed_examples
            if missed:
                lines += [f"- {m}" for m in missed]
            else:
                lines.append("（無——全部標註實體都完整遮蔽咗）")
            lines.append("")

        lines += [
            "> 註：部門名（採購部、供應鏈中心等）本質上係通用名詞，",
            "> 中文 NER 喺任何配置下都基本上揪唔到——表入面 B 組嘅命中",
            "> 係長句之中 NER 合併咗更大範圍而偶然覆蓋到，唔係真係識別到部門。",
            "> 呢類實體只可以靠字典。",
            "",
        ]

    lines += [
        "## 點解每一層都有必要",
        "",
        "### A → B：接上中文 NlpEngine",
        "",
        "英文模型完全唔識中文分詞，中文人名同公司名基本上一個都揪唔到。",
        "剩返嘅命中全部來自語言無關嘅 regex（電郵、URL）。",
        "",
        "### B → C：中文強化",
        "",
        "三個具體缺口：",
        "",
        "1. **繁簡** — spaCy 所有 `zh_core_web_*` 都係用簡體 OntoNotes 訓練。",
        "   實測繁體「本次審計由陳大文主任負責」會**完全漏咗「陳大文」**，",
        "   `zh_core_web_trf` 就更加將佢錯切成「陳」＋「大文」兩個實體。",
        "2. **電話區碼** — Presidio 嘅 `PhoneRecognizer` 預設區碼係",
        "   `(US, GB, DE, FR, IL, IN, CA, BR)`，**唔包香港同中國**。",
        "   裸本地號碼（`91234567`、`(852) 2345 6789`、`13812345678`）全部漏報，",
        "   而訪談記錄入面絕大部分電話都係咁寫。",
        "3. **虛詞誤報** — 中文 NER 會將「張單係」切成人名（因為「張」係常見姓氏），",
        "   唔單止誤報，仲會將原文語意搞亂，令收到文件嘅 AI 讀唔明。",
        "",
        "### C → D：公司專屬字典",
        "",
        "呢一層先係真正拉高召回率嘅關鍵，因為佢處理嘅係**模型永遠估唔到**嘅嘢：",
        "",
        "- **花名／簡稱**（阿文、Ming哥、儀姐）— 訪談記錄成日用，NER 冇可能識",
        "- **廠區代號**（V1 / V2 / V8）— 純內部編碼",
        "- **公司格式識別碼** — 員工編號、合約編號、統一社會信用代碼",
        "- **供應商簡稱** — 「順昌精密」係「順昌精密製造（深圳）有限公司」嘅簡稱",
        "",
        "亦都順帶提高精確率：字典命中係**確定**嘅，唔會好似 NER 咁見到",
        "似姓氏嘅字就當人名。",
        "",
        "## 對內部審計嘅啟示",
        "",
        "1. **唔好淨係靠模型。** 由 C 到 D 嘅跳升顯示，公司專屬字典貢獻",
        "   大過任何模型調校。維護 `custom_recognizers.yaml` 係最高回報嘅工作。",
        "2. **漏報先係風險，唔係誤報。** 過度遮蔽只係令 AI 分析準確度輕微下降；",
        "   漏遮一個名就係一宗資料外洩事故。所以預設門檻定得低（0.35）。",
        "3. **一定要有獨立驗證。** 即使係 D 組都未必 100%，所以本工具會喺",
        "   寫檔之後重新讀返個檔掃一次，揪到殘留就刪檔唔出。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    if not GT_PATH.exists():
        print("搵唔到 ground truth，先跑 demo/generate_demo.py")
        sys.exit(1)

    data = json.loads(GT_PATH.read_text(encoding="utf-8"))
    total = sum(len(s["spans"]) for s in data["segments"])
    print(f"測試集：{len(data['segments'])} 段、{total} 個標註實體")

    profiles = sys.argv[1:] or ["light"]
    all_results = {}
    for profile in profiles:
        print(f"\n=== profile {profile} ===")
        all_results[profile] = run(profile)

    REPORT_PATH.write_text(format_report(all_results, total), encoding="utf-8")
    print(f"\n報告已寫入 {REPORT_PATH}")

    for profile, results in all_results.items():
        print(f"\n--- {profile} ---")
        for label, score in results:
            print(
                f"  {label:<38} 召回 {score.recall:6.1%}  "
                f"漏報 {score.missed:3d}  部分 {score.partially_covered:3d}  "
                f"精確 {score.char_precision:6.1%}"
            )


if __name__ == "__main__":
    main()
