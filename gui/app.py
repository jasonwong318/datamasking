"""本地 GUI（Streamlit）。

啟動：

    streamlit run gui/app.py --server.address 127.0.0.1 --server.headless true

⚠ **唔好用 --server.address 0.0.0.0** ——
   咁樣會將個介面（連埋你上載緊嘅敏感文件）開放俾同一網段嘅人。

刻意冇提供嘅功能
----------------
**mapping table 冇下載按鈕。** 佢係再識別嘅鑰匙，唔應該可以喺瀏覽器
順手㩒一下就落咗去 Downloads 資料夾（然後好可能同已脫敏文件一齊寄出）。
介面只會顯示佢喺磁碟嘅路徑，要你有意識咁去攞。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import streamlit as st

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dm import __version__  # noqa: E402
from dm.ai_brief import build_ai_brief  # noqa: E402
from dm.config import PROFILE_MODELS, RecognizerConfig, Settings  # noqa: E402
from dm.errors import failure_reason  # noqa: E402
from dm.io.base import SUPPORTED_SUFFIXES  # noqa: E402
from dm.offline import assert_offline_ready  # noqa: E402
from dm.pipeline import KEEP_FORMAT_WARNING  # noqa: E402

UPLOAD_TYPES = sorted(s.lstrip(".") for s in SUPPORTED_SUFFIXES)


# ---------------------------------------------------------------------------
# 模型載入好慢（trf 約 6 秒），所以快取住，唔好每次互動都重新載入
# ---------------------------------------------------------------------------
@st.cache_resource(show_spinner="載入 NER 模型中…")
def _load_masker(profile: str, mask_floor: float, confident: float,
                 policy: str, mask_amounts: bool, mask_dates: bool, project: str,
                 output_dir: str, vault_dir: str, keep_format: bool,
                 include_hidden: bool, include_comments: bool):
    from dm.export.model import ExportOptions
    from dm.pipeline import Masker
    from dm.vault import Vault

    settings = Settings.load()
    settings.profile = profile
    settings.policy.mask_floor = mask_floor
    settings.policy.confident = confident
    settings.policy.low_score_policy = policy
    settings.policy.mask_amounts = mask_amounts
    settings.policy.mask_dates = mask_dates
    settings.output_dir = Path(output_dir)
    settings.vault_dir = Path(vault_dir)

    vault = Vault(Path(vault_dir) / f"{_safe(project)}.db", project)
    masker = Masker(
        settings, RecognizerConfig.load(), vault,
        mode="keep" if keep_format else "ai",
        export_options=ExportOptions(
            include_hidden=include_hidden, include_comments=include_comments,
        ),
    )
    return masker, settings, vault


def _load_restorer(project: str, vault_dir: str):
    """開 vault 好平（SQLite + 一條 regex），所以唔快取。

    快取咗反而會出事：第一次開介面時個 vault 未存在，
    快取住個「搵唔到」結果之後，就算跟住做完脫敏都仲係話搵唔到。
    """
    from dm.pipeline import Restorer
    from dm.vault import Vault

    db = Path(vault_dir) / f"{_safe(project)}.db"
    if not db.exists():
        return None, db
    vault = Vault(db, project)
    return Restorer(vault), db


def _safe(project: str) -> str:
    return "".join(c for c in project if c.isalnum() or c in "-_") or "default"


def _save_upload(uploaded) -> Path:
    tmp_dir = Path(tempfile.mkdtemp(prefix="dm_upload_"))
    path = tmp_dir / uploaded.name
    path.write_bytes(uploaded.getbuffer())
    return path


# ---------------------------------------------------------------------------
st.set_page_config(page_title="內部審計文件脫敏工具", page_icon="🔒", layout="wide")

st.title("🔒 內部審計文件脫敏工具")
st.caption(
    f"v{__version__} ｜ 本地執行、零外連 ｜ "
    "送文件去雲端 AI 前先脫敏，分析完再還原"
)

problems = assert_offline_ready()
if problems:
    st.error("⚠ 離線加固檢查未通過：" + "；".join(problems))

# ---- 側邊欄設定 ----
with st.sidebar:
    st.header("設定")

    project = st.text_input(
        "專案名稱", value="DEFAULT", key="project",
        help="同一專案跨檔案、跨日期共用同一套代號。"
             "分批餵文件俾 AI 嘅話，一定要用同一個專案名。",
    )
    _profiles = sorted(PROFILE_MODELS)
    _default_profile = Settings.load().profile
    profile = st.selectbox(
        "NER profile", _profiles, key="profile",
        index=_profiles.index(_default_profile) if _default_profile in _profiles else 0,
        help="light = zh_core_web_md + en_core_web_md（快）｜"
             "accurate = zh_core_web_trf + en_core_web_trf（準，需 torch）",
    )

    st.subheader("信心分數門檻")
    st.caption(
        "低過 floor 當噪音唔遮；floor 到 confident 之間照遮但入覆核清單；"
        "高過 confident 靜靜遮。"
    )
    mask_floor = st.slider("mask_floor", 0.0, 1.0, 0.35, 0.05)
    confident = st.slider("confident", 0.0, 1.0, 0.60, 0.05)
    if mask_floor > confident:
        st.warning("mask_floor 唔可以大過 confident，已自動調整")
        mask_floor = confident

    policy = st.radio(
        "低分實體處理", ["mask", "hold", "abort"], index=0,
        help="mask = 照遮再覆核（建議）｜hold = 保留原文（原文會外洩）｜"
             "abort = 有低分項目就唔出檔",
    )
    mask_amounts = st.checkbox(
        "連金額都遮", value=False,
        help="預設唔遮：遮咗銀碼，個 AI 就做唔到分析性覆核",
    )
    mask_dates = st.checkbox(
        "連日期都遮", value=False, key="mask_dates",
        help="預設唔遮：合同同底稿分析靠日期（生效日、付款時序）",
    )

    st.subheader("輸出")
    st.caption(
        "預設輸出「AI 版本」：Word／PPT 變 Markdown、Excel 變淨係有值嘅乾淨檔。"
        "圖片、圖表數據、內嵌物件唔會輸出。"
    )
    keep_format = st.checkbox(
        "保留原格式（唔建議上載俾 AI）", value=False, key="keep_format",
        help="輸出原本嘅 docx／xlsx／pptx。圖片、圖表數據、內嵌物件等唔會處理，"
             "可能仲有敏感資料。",
    )
    include_hidden = st.checkbox(
        "包括隱藏內容", value=False, key="include_hidden",
        help="隱藏文字、隱藏投影片、隱藏工作表都輸出（照樣脫敏）",
    )
    include_comments = st.checkbox(
        "輸出批註", value=True, key="include_comments",
        help="Word 批註放喺文件尾；批註人名會脫敏",
    )

    st.divider()
    output_dir = st.text_input("輸出目錄", value=str(REPO / "output"))
    vault_dir = st.text_input("Vault 目錄", value=str(REPO / "vault"), key="vault_dir")

    st.divider()
    st.caption(
        "⚠ vault 入面嘅 mapping table 係再識別嘅鑰匙。"
        "唔好同已脫敏文件一齊寄出，唔好上傳去任何雲端服務。"
    )


tab_mask, tab_restore, tab_vault = st.tabs(["脫敏", "還原", "Vault"])

# ---------------------------------------------------------------------------
with tab_mask:
    uploaded = st.file_uploader(
        "揀檔案", type=UPLOAD_TYPES, accept_multiple_files=True,
        key="mask_upload",
    )

    if uploaded and st.button("開始脫敏", type="primary"):
        masker, settings, vault = _load_masker(
            profile, mask_floor, confident, policy, mask_amounts, mask_dates,
            project, output_dir, vault_dir, keep_format,
            include_hidden, include_comments,
        )
        for notice in masker.analyzer.notices:
            st.warning(notice)
        results = []
        for item in uploaded:
            src = _save_upload(item)
            with st.spinner(f"處理 {item.name} …"):
                try:
                    result = masker.mask_file(src)
                except Exception as exc:  # 一個壞檔唔可以拖死成批
                    st.error(f"**{item.name}** — 處理失敗：{failure_reason(exc)}")
                    continue
            results.append((item.name, result))

        for name, result in results:
            if result.aborted:
                st.error(f"**{name}** — 已中止")
                st.caption(result.abort_reason)
            elif result.leaks:
                st.error(
                    f"**{name}** — 後掃驗證揪到 {len(result.leaks)} 處殘留，"
                    f"輸出檔已刪除"
                )
                for leak in result.leaks[:5]:
                    st.code(leak, language=None)
                st.caption(
                    "呢個係控制正常運作。代表有位置脫敏流程冇覆蓋到，"
                    "或者字典有缺口。睇上面 locator 定位後處理，再跑過。"
                )
            else:
                st.success(
                    f"**{name}** → `{result.output.name}` ｜ "
                    f"遮蔽 {sum(result.stats.values())} 項"
                )
            if KEEP_FORMAT_WARNING in result.warnings:
                st.warning(KEEP_FORMAT_WARNING)
            if result.dropped:
                st.caption("AI 睇唔到嘅內容（冇輸出）")
                st.dataframe(
                    [{"項目": k, "數量": v} for k, v in result.dropped.most_common()],
                    hide_index=True, use_container_width=True,
                )

            col1, col2 = st.columns([1, 1])
            with col1:
                if result.stats:
                    st.caption("偵測統計")
                    st.dataframe(
                        [
                            {"實體類型": k, "數量": v}
                            for k, v in result.stats.most_common()
                        ],
                        hide_index=True, use_container_width=True,
                    )
            with col2:
                if result.review_items:
                    st.caption(f"待人手覆核（{len(result.review_items)} 項）")
                    st.dataframe(
                        [
                            {
                                "類型": r.entity_type,
                                "內容": r.surface,
                                "分數": round(r.score, 2),
                                "處理": "保留原文" if r.decision == "hold" else "已遮蔽",
                            }
                            for r in result.review_items[:50]
                        ],
                        hide_index=True, use_container_width=True,
                    )

            if result.residual_warnings:
                with st.expander(f"殘留警告（{len(result.residual_warnings)} 項）"):
                    for warning in result.residual_warnings:
                        st.text(warning)
            other = [w for w in result.warnings if w != KEEP_FORMAT_WARNING]
            if other:
                with st.expander(f"其他警告（{len(other)} 項）"):
                    for warning in other:
                        st.text(warning)
            if result.metadata_actions:
                with st.expander("Metadata 清洗"):
                    for action in result.metadata_actions:
                        st.text(action)

            if result.output and result.output.exists():
                st.download_button(
                    f"下載 {result.output.name}",
                    data=result.output.read_bytes(),
                    file_name=result.output.name,
                    key=f"dl_{name}",
                )
            st.divider()

        # mapping table + log
        from dm.reporting import write_processing_log, write_review_queue
        from dm.vault.export import export_mapping_table, resolve_password

        export = export_mapping_table(
            vault, settings.vault_dir, password=resolve_password(None)
        )
        write_processing_log(
            settings.output_dir / "processing_log.txt",
            [(r, r.verify) for _, r in results],
            settings, project, vault=vault,
            mode="keep" if keep_format else "ai",
        )
        write_review_queue(
            settings.output_dir / "review_queue.xlsx",
            [(r, r.verify) for _, r in results],
        )

        st.info(
            "**對照表同紀錄已寫入磁碟**（刻意冇提供下載按鈕——"
            "mapping table 係再識別嘅鑰匙，唔應該㩒一下就落咗去 Downloads）\n\n"
            f"- 對照表：`{export.xlsx_path}`\n"
            f"- {export.encryption_note}\n"
            f"- 執行紀錄：`{settings.output_dir / 'processing_log.txt'}`\n"
            f"- 覆核清單：`{settings.output_dir / 'review_queue.xlsx'}`"
        )

        st.subheader("俾 AI 嘅使用說明")
        st.caption("複製呢段，貼落 AI 對話開頭")
        st.code(build_ai_brief(vault.stats().keys()), language=None)

# ---------------------------------------------------------------------------
with tab_restore:
    st.caption(
        "將已脫敏文件、或者雲端 AI 嘅輸出，入面嘅代號還原做真實名稱。"
        "需要脫敏時產生嘅同一個專案 vault。"
    )
    st.subheader("貼上 AI 回覆")
    paste = st.text_area(
        "貼上 AI 回覆", key="restore_paste", height=200,
        help="直接貼 Claude／Gemini 嘅回覆，代號會還原做真實名稱（只喺本機處理）",
    )
    if st.button("還原文字", key="restore_paste_btn") and paste.strip():
        restorer, db = _load_restorer(project, vault_dir)
        if restorer is None:
            st.error(f"搵唔到專案 `{project}` 嘅 vault：`{db}`")
        else:
            restored_text, _counts, unknown = restorer.restore_text(paste)
            restorer.vault.close()
            st.code(restored_text, language=None)
            st.download_button(
                "下載 .md", data=restored_text, file_name="restored.md",
                key="restore_paste_dl",
            )
            if unknown:
                st.warning(
                    "有代號喺 vault 搵唔到（可能係 AI 幻覺出嚟嘅），原封不動保留咗："
                    + "、".join(f"{code} × {n}" for code, n in unknown.most_common())
                )

    st.divider()
    st.subheader("還原檔案")
    restore_upload = st.file_uploader(
        "揀檔案", type=UPLOAD_TYPES, accept_multiple_files=True,
        key="restore_upload",
    )

    if restore_upload and st.button("開始還原", type="primary"):
        restorer, db = _load_restorer(project, vault_dir)
        if restorer is None:
            st.error(f"搵唔到專案 `{project}` 嘅 vault：`{db}`")
        else:
            for item in restore_upload:
                src = _save_upload(item)
                with st.spinner(f"還原 {item.name} …"):
                    result = restorer.restore_file(src)
                st.success(f"**{item.name}** ｜ 還原 {result.total} 項")
                if result.restored:
                    st.dataframe(
                        [
                            {"實體類型": k, "數量": v}
                            for k, v in result.restored.most_common()
                        ],
                        hide_index=True, use_container_width=True,
                    )
                if result.unknown_codes:
                    st.warning(
                        "有代號喺 vault 搵唔到（可能係 AI 幻覺出嚟嘅）。"
                        "呢啲代號原封不動保留咗："
                    )
                    st.dataframe(
                        [
                            {"代號": k, "出現次數": v}
                            for k, v in result.unknown_codes.most_common()
                        ],
                        hide_index=True, use_container_width=True,
                    )
                st.download_button(
                    f"下載 {result.output.name}",
                    data=result.output.read_bytes(),
                    file_name=result.output.name,
                    key=f"rdl_{item.name}",
                )
                st.divider()

# ---------------------------------------------------------------------------
with tab_vault:
    st.caption(f"專案 `{project}` 已記錄嘅實體。")
    restorer, db = _load_restorer(project, vault_dir)
    if restorer is None:
        st.info(f"專案 `{project}` 仲未有 vault（`{db}` 未存在）。先做一次脫敏。")
    else:
        entries = restorer.vault.entries()
        st.metric("實體總數", len(entries))
        st.dataframe(
            [
                {
                    "代號": e.code,
                    "類型": e.entity_type,
                    "真實內容": e.canonical,
                    "其他寫法": " / ".join(e.surface_forms[1:]),
                    "來源": "公司字典" if e.from_dictionary else "自動偵測（模型／規則）",
                    "分數": round(e.max_score, 2),
                    "出現次數": e.hit_count,
                    "首次出現": f"{e.first_seen_file or ''} {e.first_seen_locator or ''}",
                }
                for e in entries
            ],
            hide_index=True, use_container_width=True,
        )
        st.caption(
            "⚠ 呢一頁顯示緊真實名稱。唔好截圖、唔好貼落任何雲端服務。"
        )
