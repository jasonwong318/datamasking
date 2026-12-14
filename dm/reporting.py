"""執行紀錄（processing_log.txt）同人手覆核清單（review_queue.xlsx）。"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from dm.config import Settings
from dm.engine.nlp import model_installed
from dm.pipeline import MaskResult
from dm.verify import VerifyReport

LINE = "=" * 78



def _english_status(settings: Settings) -> str:
    if not settings.policy.english_ner:
        return "關閉"
    model = settings.en_model_name
    return f"開啟（{model}）" if model_installed(model) else f"未安裝（{model}）"

def _merged_variants(vault) -> list[tuple[str, list[str]]]:
    """搵出有多過一種原始寫法嘅實體。"""
    if vault is None:
        return []
    return [
        (e.code, e.surface_forms)
        for e in vault.entries()
        if len(e.surface_forms) > 1
    ]


def write_processing_log(
    log_path: str | Path,
    results: list[tuple[MaskResult, VerifyReport | None]],
    settings: Settings,
    project: str,
    *,
    vault=None,
    append: bool = True,
    mode: str = "ai",
) -> Path:
    """寫一份人睇得明嘅執行紀錄。"""
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    out: list[str] = [
        "",
        LINE,
        f"脫敏執行紀錄  |  {now}",
        LINE,
        f"專案             : {project}",
        "輸出模式         : "
        + ("AI 版本" if mode == "ai" else "原格式（--keep-format，唔建議上載俾 AI）"),
        f"NER profile      : {settings.profile}（{settings.model_name}）",
        f"英文 NER         : {_english_status(settings)}",
        f"內建規則         : {'開啟' if settings.policy.builtin_rules else '關閉'}",
        f"門檻             : mask_floor={settings.policy.mask_floor} "
        f"confident={settings.policy.confident} "
        f"policy={settings.policy.low_score_policy}",
        f"繁簡正規化       : {'開啟' if settings.policy.traditional_to_simplified else '關閉'}",
        f"金額脫敏         : {'開啟' if settings.policy.mask_amounts else '關閉（預設）'}",
        f"日期脫敏         : {'開啟' if settings.policy.mask_dates else '關閉（預設）'}",
        f"後掃驗證         : {'開啟' if settings.policy.post_mask_verify else '關閉'}",
        "",
    ]

    grand = Counter()
    for result, verify in results:
        out.append("-" * 78)
        out.append(f"輸入檔案 : {result.source}")
        out.append(f"輸出檔案 : {result.output if result.output else '（未輸出）'}")

        if result.aborted:
            out.append(f"狀態     : ❌ 已中止 — {result.abort_reason}")
        elif result.leaks:
            out.append(f"狀態     : ❌ 後掃驗證失敗，輸出檔已刪除")
        else:
            out.append("狀態     : ✓ 完成")

        out.append("")
        out.append("偵測統計（按 entity type）:")
        if result.stats:
            width = max(len(k) for k in result.stats)
            for entity_type, count in result.stats.most_common():
                out.append(f"    {entity_type:<{width}}  {count:>4d}")
            out.append(f"    {'合計':<{width}}  {sum(result.stats.values()):>4d}")
        else:
            out.append("    （未偵測到任何實體）")
        grand.update(result.stats)

        if result.metadata_actions:
            out.append("")
            out.append("Metadata 清洗:")
            out.extend(f"    - {a}" for a in result.metadata_actions)

        if result.dropped:
            out.append("")
            out.append("冇輸出俾 AI 嘅內容（AI 睇唔到）:")
            for label, count in result.dropped.most_common():
                out.append(f"    {label}  {count}")

        if result.warnings:
            out.append("")
            out.append("警告:")
            out.extend(f"    - {w}" for w in result.warnings)

        if result.leaks:
            out.append("")
            out.append("❌ 洩漏（已知實體仍然存喺輸出檔）:")
            out.extend(f"    - {leak}" for leak in result.leaks)

        if result.review_items:
            out.append("")
            out.append(f"待人手覆核（{len(result.review_items)} 項，詳見 review_queue.xlsx）:")
            for item in result.review_items[:15]:
                note = "保留原文未遮" if item.decision == "hold" else "已遮蔽，請確認是否過度"
                out.append(
                    f"    - [{item.entity_type}] {item.surface!r} "
                    f"score={item.score:.2f} → {note}"
                )
            if len(result.review_items) > 15:
                out.append(f"    … 另外 {len(result.review_items) - 15} 項")

        if verify is not None:
            out.append("")
            out.append(
                f"後掃驗證 : 掃描 {verify.segments_scanned} 段  "
                f"洩漏 {len(verify.leaks)}  殘留警告 {len(verify.residual_warnings)}"
            )
            for warning in verify.residual_warnings[:20]:
                out.append(f"    ! {warning}")
            if len(verify.residual_warnings) > 20:
                out.append(f"    … 另外 {len(verify.residual_warnings) - 20} 項殘留警告")
        out.append("")

    merged = _merged_variants(vault)
    if merged:
        out.append(LINE)
        out.append("同一實體嘅多種寫法（已合併成同一代號）:")
        out.append("")
        out.append("  正規化會將以下寫法視為同一個實體，所以佢哋共用一個代號。")
        out.append("  還原時會統一寫成**第一個**寫法——呢個係刻意設計（令雲端 AI")
        out.append("  見到一致嘅代號），但代表還原唔係逐字還原原文。")
        out.append("  如果你需要區分呢啲寫法，請調整 dm/engine/zh_normalize.py")
        out.append("  嘅 normalize_key()。")
        out.append("")
        for code, forms in merged:
            out.append(f"    {code:<20} {forms[0]!r}  ←  {', '.join(repr(f) for f in forms[1:])}")
        out.append("")

    if len(results) > 1:
        out.append(LINE)
        out.append("本次執行總計:")
        for entity_type, count in grand.most_common():
            out.append(f"    {entity_type:<20}{count:>5d}")
        out.append(f"    {'合計':<20}{sum(grand.values()):>5d}")
        out.append("")

    with path.open("a" if append else "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
    return path


def write_review_queue(
    out_path: str | Path,
    results: list[tuple[MaskResult, VerifyReport | None]],
) -> Path | None:
    """輸出人手覆核清單。冇嘢覆核就唔出檔。"""
    rows: list[list[object]] = []
    for result, verify in results:
        for item in result.review_items:
            rows.append([
                result.source.name,
                item.entity_type,
                item.surface,
                round(item.score, 3),
                "保留原文（未遮蔽）" if item.decision == "hold" else "已遮蔽",
                item.code or "—",
                "確認係敏感 → 加入 custom_recognizers.yaml；"
                "確認唔敏感 → 加入 settings.yaml 嘅 never_mask",
            ])
        if verify is not None:
            for warning in verify.residual_warnings:
                rows.append([
                    result.source.name, "殘留警告", warning, "", "", "",
                    "檢查係咪漏咗脫敏；如屬誤報可忽略",
                ])

    if not rows:
        return None

    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "待覆核"
    headers = ["來源檔案", "類型", "內容", "信心分數", "處理", "代號", "建議動作"]
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor="C55A11")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center")
    for row in rows:
        ws.append(row)
    for i, width in enumerate([22, 16, 52, 10, 18, 16, 46], start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = width
    ws.freeze_panes = "A2"
    wb.save(str(path))
    return path
