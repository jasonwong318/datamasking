"""命令列介面。

    python -m dm mask    --input 底稿.docx --project 2026Q1審計
    python -m dm restore --input AI輸出.docx --project 2026Q1審計
    python -m dm restore --text --project 2026Q1審計 < AI回覆.txt
    python -m dm review  --project 2026Q1審計
    python -m dm selfcheck

Exit code
---------
    0  成功
    1  執行錯誤（檔案唔存在、設定錯、有檔案處理失敗等）
    2  **控制失效**——後掃驗證揪到殘留，或者 low_score_policy=abort 觸發。
       輸出檔已經刪除／未產生。CI 或者批次腳本應該當呢個係硬失敗。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from dm import __version__
from dm.config import PROFILE_EN_MODELS, PROFILE_MODELS, RecognizerConfig, Settings
from dm.errors import failure_reason
from dm.io.base import SUPPORTED_SUFFIXES
from dm.offline import assert_offline_ready, harden

harden()

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CONTROL_FAILURE = 2


# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m dm",
        description="內部審計敏感文件脫敏工具（Presidio 引擎 + 中文強化）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # ---- 共用參數 ----
    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--project", default="default",
            help="專案名稱。同一專案跨檔案、跨日期共用同一套代號（強烈建議指定）",
        )
        p.add_argument("--settings", help="settings.yaml 路徑")
        p.add_argument("--config", help="custom_recognizers.yaml 路徑")
        p.add_argument("--vault-dir", help="vault 目錄（存放 mapping table 同 SQLite）")
        p.add_argument("--output-dir", help="輸出目錄")
        p.add_argument("-q", "--quiet", action="store_true", help="只輸出錯誤")

    # ---- mask ----
    m = sub.add_parser("mask", help="脫敏")
    add_common(m)
    m.add_argument(
        "--input", "-i", required=True, nargs="+",
        help=f"輸入檔案或目錄（支援 {', '.join(sorted(SUPPORTED_SUFFIXES))}）",
    )
    m.add_argument("--profile", choices=sorted(PROFILE_MODELS), help="NER 模型 profile")
    m.add_argument(
        "--low-score-policy", choices=["mask", "hold", "abort"],
        help="低信心實體處理方式（預設 mask：照遮再覆核）",
    )
    m.add_argument("--mask-floor", type=float, help="低過呢個分數當噪音（預設 0.35）")
    m.add_argument("--confident", type=float, help="高過呢個分數唔使覆核（預設 0.60）")
    m.add_argument("--mask-amounts", action="store_true", help="連金額都遮（預設唔遮）")
    m.add_argument("--mask-dates", action="store_true", help="連日期都遮（預設唔遮）")
    m.add_argument("--no-verify", action="store_true", help="略過後掃驗證（唔建議）")
    m.add_argument("--vault-password", help="mapping table AES-256 加密密碼")
    m.add_argument(
        "--keep-format", action="store_true",
        help="輸出原格式（docx/xlsx/pptx）。唔建議上載俾 AI——圖片、圖表數據等唔會處理",
    )
    m.add_argument(
        "--include-hidden", action="store_true",
        help="連隱藏文字／投影片／工作表都輸出（預設唔輸出）",
    )
    m.add_argument("--no-comments", action="store_true", help="唔輸出批註")

    # ---- restore ----
    r = sub.add_parser("restore", help="還原（輸入已脫敏文件或 AI 輸出）")
    add_common(r)
    src = r.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", "-i", nargs="+", help="輸入檔案或目錄")
    src.add_argument(
        "--text", action="store_true",
        help="由標準輸入讀一段文字（例如 AI 回覆），還原後印出嚟",
    )

    # ---- review ----
    v = sub.add_parser("review", help="列出 vault 內容同統計")
    add_common(v)
    v.add_argument("--entity-type", help="只顯示某個 entity type")

    # ---- selfcheck ----
    sub.add_parser("selfcheck", help="檢查離線加固同環境")
    return parser


# ---------------------------------------------------------------------------
# 工具自己產生嘅報告，唔應該當成待處理文件
# （尤其係 review_queue——還原佢等於將待覆核清單反遮蔽返做真名）
_TOOL_ARTEFACTS = (
    "processing_log", "review_queue", "mapping_table", "ground_truth", "AI使用說明",
)


def _is_tool_artefact(path: Path) -> bool:
    # ``~$`` 開頭係 Office 開住檔時留低嘅鎖定檔，唔係真文件
    return path.name.startswith("~$") or any(
        path.stem.startswith(prefix) for prefix in _TOOL_ARTEFACTS
    )


def _collect_inputs(
    paths: list[str], *, for_mask: bool
) -> list[tuple[Path, Optional[Path]]]:
    """展開檔案／目錄清單。

    mask 同 restore 對已脫敏檔嘅取態啱啱相反：

    * ``mask``    —— 要**跳過** ``_masked`` 檔，否則會將代號當成新實體再遮一次
    * ``restore`` —— ``_masked`` 檔正正就係要處理嘅對象

    回傳 ``(檔案, 相對子目錄)``：目錄輸入時保留子目錄結構（子目錄名之後會脫敏），
    直接喺目錄頂層或者單一檔案輸入時係 ``None``。
    """
    files: list[tuple[Path, Optional[Path]]] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            found = sorted(
                f for f in p.rglob("*")
                if f.is_file()
                and f.suffix.lower() in SUPPORTED_SUFFIXES
                and "_restored" not in f.stem
                and not (for_mask and "_masked" in f.stem)
                and not _is_tool_artefact(f)
            )
            for f in found:
                rel = f.parent.relative_to(p)
                files.append((f, None if rel == Path(".") else rel))
        elif p.is_file():
            files.append((p, None))
        else:
            raise FileNotFoundError(f"搵唔到：{p}")
    if not files:
        raise FileNotFoundError("冇搵到任何支援嘅檔案")
    return files


def _load(args: argparse.Namespace) -> tuple[Settings, RecognizerConfig]:
    settings = Settings.load(getattr(args, "settings", None))
    recognizers = RecognizerConfig.load(getattr(args, "config", None))

    for attr, target in (("profile", "profile"),):
        value = getattr(args, attr, None)
        if value:
            setattr(settings, target, value)
    for attr in ("mask_floor", "confident", "low_score_policy"):
        value = getattr(args, attr, None)
        if value is not None:
            setattr(settings.policy, attr, value)
    if getattr(args, "mask_amounts", False):
        settings.policy.mask_amounts = True
    if getattr(args, "mask_dates", False):
        settings.policy.mask_dates = True
    if getattr(args, "no_verify", False):
        settings.policy.post_mask_verify = False
    if getattr(args, "output_dir", None):
        settings.output_dir = Path(args.output_dir)
    if getattr(args, "vault_dir", None):
        settings.vault_dir = Path(args.vault_dir)
    return settings, recognizers


def _vault_path(settings: Settings, project: str) -> Path:
    safe = "".join(c for c in project if c.isalnum() or c in "-_") or "default"
    return settings.vault_dir / f"{safe}.db"


# ---------------------------------------------------------------------------
def cmd_mask(args: argparse.Namespace) -> int:
    from dm.ai_brief import write_ai_brief
    from dm.export.model import ExportOptions
    from dm.pipeline import KEEP_FORMAT_WARNING, Masker
    from dm.reporting import write_processing_log, write_review_queue
    from dm.vault import Vault
    from dm.vault.export import export_mapping_table, resolve_password

    settings, recognizers = _load(args)
    files = _collect_inputs(args.input, for_mask=True)
    say = _printer(args.quiet)

    say(f"專案 {args.project}  |  profile {settings.profile}（{settings.model_name}）")
    say("載入 NER 模型中…"
        + ("（transformer 模型首次載入需時數秒）"
           if settings.profile == "accurate" else ""))

    mode = "keep" if args.keep_format else "ai"
    if mode == "keep":
        say(f"⚠ {KEEP_FORMAT_WARNING}")
    vault = Vault(_vault_path(settings, args.project), args.project)
    masker = Masker(
        settings, recognizers, vault, mode=mode,
        export_options=ExportOptions(
            include_hidden=args.include_hidden,
            include_comments=not args.no_comments,
        ),
    )
    for notice in masker.analyzer.notices:
        say(f"⚠ {notice}")

    results = []
    failed = False
    errored = False
    for path, rel_dir in files:
        try:
            result = masker.mask_file(path, rel_dir=rel_dir)
        except Exception as exc:  # noqa: BLE001 - 一個檔出錯唔好拖死成批
            say(f"  ❌ {path.name} — 處理失敗：{failure_reason(exc)}")
            errored = True
            continue
        results.append((result, result.verify))
        if result.aborted:
            say(f"  ❌ {path.name} — 已中止：{result.abort_reason}")
            failed = True
        elif result.leaks:
            say(f"  ❌ {path.name} — 後掃驗證揪到 {len(result.leaks)} 處殘留，輸出檔已刪除：")
            for leak in result.leaks[:5]:
                say(f"       {leak}")
            failed = True
        else:
            total = sum(result.stats.values())
            review = len(result.review_items)
            say(
                f"  ✓ {path.name} → {result.output.name}  "
                f"遮蔽 {total} 項"
                + (f"，{review} 項待覆核" if review else "")
                + (f"，{len(result.residual_warnings)} 項殘留警告"
                   if result.residual_warnings else "")
            )

    # ---- 輸出 mapping table / log / 覆核清單 ----
    password = resolve_password(getattr(args, "vault_password", None))
    export = export_mapping_table(vault, settings.vault_dir, password=password)
    log_path = write_processing_log(
        settings.output_dir / "processing_log.txt",
        results, settings, args.project, vault=vault, mode=mode,
    )
    brief_path = write_ai_brief(settings.output_dir, vault.stats().keys())
    review_path = write_review_queue(
        settings.output_dir / "review_queue.xlsx", results
    )

    say("")
    say(f"mapping table : {export.xlsx_path}")
    say(f"                {export.encryption_note}")
    say(f"執行紀錄      : {log_path}")
    say(f"AI 使用說明  : {brief_path}（貼落 AI 對話開頭）")
    if review_path:
        say(f"待覆核清單    : {review_path}")
    say("")
    say("⚠ vault/ 入面嘅 mapping table 係再識別嘅鑰匙——")
    say("   唔好同已脫敏文件一齊寄出，唔好上傳去任何雲端服務。")

    vault.close()
    if failed:
        return EXIT_CONTROL_FAILURE
    return EXIT_ERROR if errored else EXIT_OK


def _read_stdin_text() -> str:
    """讀 stdin，優先當 UTF-8。

    Windows 管道 stdin 預設用系統編碼（cp950／cp936），但 AI 回覆存落嚟嘅檔
    通常係 UTF-8（可能帶 BOM），照預設讀會變亂碼。所以讀原始 bytes 自己解：
    UTF-8 解唔到先退返系統編碼。
    """
    import locale

    buffer = getattr(sys.stdin, "buffer", None)
    if buffer is None:  # 已經係文字流（例如測試用 StringIO）
        return sys.stdin.read()
    data = buffer.read()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode(locale.getpreferredencoding(False), errors="replace")


def _restore_stdin(restorer) -> int:
    """``restore --text``：stdin 入、stdout 出；未知代號警告去 stderr。"""
    text = _read_stdin_text()
    restored_text, _restored, unknown = restorer.restore_text(text)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, OSError):
        pass
    sys.stdout.write(restored_text)
    sys.stdout.flush()
    if unknown:
        print("⚠ 未知代號（vault 冇記錄，可能係 AI 幻覺）：", file=sys.stderr)
        for code, count in unknown.most_common(10):
            print(f"   {code} × {count}", file=sys.stderr)
    return EXIT_OK


def cmd_restore(args: argparse.Namespace) -> int:
    from dm.pipeline import Restorer
    from dm.vault import Vault

    settings, _ = _load(args)
    say = _printer(args.quiet or args.text)
    files = [] if args.text else _collect_inputs(args.input, for_mask=False)

    db = _vault_path(settings, args.project)
    if not db.exists():
        print(f"❌ 搵唔到專案 {args.project!r} 嘅 vault：{db}", file=sys.stderr)
        print("   還原需要脫敏時產生嘅 mapping vault。", file=sys.stderr)
        return EXIT_ERROR

    vault = Vault(db, args.project)
    restorer = Restorer(vault)
    if args.text:
        try:
            return _restore_stdin(restorer)
        finally:
            vault.close()
    for path, _rel_dir in files:
        result = restorer.restore_file(path)
        say(f"  ✓ {path.name} → {result.output.name}  還原 {result.total} 項")
        if result.unknown_codes:
            say(f"    ⚠ 未知代號（vault 冇記錄，可能係 AI 幻覺）：")
            for code, count in result.unknown_codes.most_common(10):
                say(f"       {code} × {count}")
    vault.close()
    return EXIT_OK


def cmd_review(args: argparse.Namespace) -> int:
    from dm.vault import Vault

    settings, _ = _load(args)
    db = _vault_path(settings, args.project)
    if not db.exists():
        print(f"❌ 搵唔到專案 {args.project!r} 嘅 vault：{db}")
        return EXIT_ERROR

    vault = Vault(db, args.project)
    entries = vault.entries()
    if args.entity_type:
        entries = [e for e in entries if e.entity_type == args.entity_type]

    print(f"專案 {args.project}  |  共 {len(entries)} 個實體")
    print(f"統計：{vault.stats()}")
    print()
    print(f"{'代號':<20}{'類型':<16}{'來源':<10}{'分數':>6}  真實內容")
    print("-" * 88)
    for e in entries:
        src = "字典" if e.from_dictionary else "NER"
        print(f"{e.code:<20}{e.entity_type:<16}{src:<10}{e.max_score:>6.2f}  {e.canonical}")
    vault.close()
    return EXIT_OK


# 本工具驗證過嘅 Python 版本範圍。
#
# 上限唔係保守——`spacy-pkuseg`（zh_core_web_md 嘅中文分詞器硬依賴）
# 最新版 1.0.1 只出到 cp313 wheel。喺 3.14 上 pip 會嘗試由原始碼編譯，
# 需要 C compiler，公司電腦基本上一定失敗。
MIN_PYTHON = (3, 9)
MAX_PYTHON_EXCLUSIVE = (3, 14)


def _check_python_version() -> list[str]:
    """回傳 Python 版本相關嘅問題（空 list = 冇問題）。"""
    v = sys.version_info
    print(f"Python     : {v.major}.{v.minor}.{v.micro}  ({sys.executable})")
    if (v.major, v.minor) >= MAX_PYTHON_EXCLUSIVE:
        return [
            f"Python {v.major}.{v.minor} 太新。`spacy-pkuseg`（中文分詞器）"
            f"未有對應嘅預編譯 wheel，安裝中文模型會失敗。"
            f"請用 Python 3.9–3.13（Windows：`py -3.12 -m venv --clear .venv`）。"
        ]
    if (v.major, v.minor) < MIN_PYTHON:
        return [
            f"Python {v.major}.{v.minor} 太舊，需要 3.9 或以上。"
        ]
    return []


def _check_model(profile: str, model: str, sample: str = "本次审计由陈大文主任负责",
                 optional: bool = False) -> list[str]:
    """檢查一個模型：係咪真係冇裝、定係裝咗但載入失敗。

    之前呢度用 `try: __import__(model) except ImportError:` 一概報「未安裝」，
    結果喺 venv 混合咗兩個 Python 版本時（numpy 二進位不兼容會拋
    ImportError），畫面顯示「未安裝」而把人推去重裝一個明明已經裝好嘅
    78MB 套件。**最需要資訊嘅時候隱藏咗資訊。**

    所以現在分三種狀態處理，並且真正 `spacy.load()` 跑一次偵測——
    import 成功唔代表模型用得。
    """
    import importlib.util

    if importlib.util.find_spec(model) is None:
        print(f"模型 {profile:<10}: · {model} 未安裝"
              + ("（可選：英文內容會只靠規則同字典）" if optional else ""))
        return []

    try:
        import spacy

        nlp = spacy.load(model)
        doc = nlp(sample)
        names = [e.text for e in doc.ents]
        print(
            f"模型 {profile:<10}: ✓ {model} 已安裝並載入成功"
            + (f"（試偵測：{', '.join(names)}）" if names else "（試偵測：無結果）")
        )
        return []
    except Exception as exc:  # noqa: BLE001 - 要把真正錯誤顯示出嚟
        print(f"模型 {profile:<10}: ❌ {model} 已安裝但**載入失敗**")
        print(f"             {type(exc).__name__}: {exc}".replace("\n", " ")[:400])
        hint = (
            "             提示：venv 可能混合咗兩個 Python 版本嘅二進位套件。"
            "用 `python -m venv --clear .venv` 徹底重建再重裝。"
            if "numpy" in str(exc) or "C-extension" in str(exc)
            else "             用上面嘅錯誤訊息排查；唔係「未安裝」問題。"
        )
        print(hint)
        return [f"{model} 載入失敗：{type(exc).__name__}"]


def cmd_selfcheck(args: argparse.Namespace) -> int:
    print(f"脫敏工具 v{__version__}")
    print()

    problems = _check_python_version()
    print()

    offline_problems = assert_offline_ready()
    print("離線加固：", "✓ 正常" if not offline_problems else "❌ 有問題")
    for p in offline_problems:
        print("   -", p)
    problems += offline_problems

    print()
    for profile, model in PROFILE_MODELS.items():
        problems += _check_model(profile, model)
    for profile, model in PROFILE_EN_MODELS.items():
        problems += _check_model(f"{profile}-en", model,
                                 sample="The audit was led by Peter Wong of Acme Ltd.",
                                 optional=True)

    print()
    try:
        import pyzipper  # noqa: F401

        print("pyzipper   : ✓ 已安裝（mapping table 可加密）")
    except ImportError:
        print("pyzipper   : ❌ 未安裝，mapping table 只會出明文")

    try:
        from opencc import OpenCC

        OpenCC("t2s")
        print("OpenCC     : ✓ 已安裝（繁簡正規化可用）")
    except Exception:
        print("OpenCC     : ❌ 未安裝，繁體文件準確率會明顯下降")
        problems.append("OpenCC 未安裝")

    if problems:
        print()
        print(f"❌ 發現 {len(problems)} 個問題，見上面說明")
    return EXIT_OK if not problems else EXIT_ERROR


def _printer(quiet: bool):
    def say(msg: str = "") -> None:
        if not quiet:
            print(msg)

    return say


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {
        "mask": cmd_mask,
        "restore": cmd_restore,
        "review": cmd_review,
        "selfcheck": cmd_selfcheck,
    }
    try:
        return handlers[args.command](args)
    except (FileNotFoundError, ValueError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("\n已中斷", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
