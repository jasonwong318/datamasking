# AI 版本輸出：第一期（核心）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 將 `dm mask` 嘅預設輸出改為「AI 版本」——docx／pptx 轉成脫敏 Markdown、xlsx 轉成全新乾淨 xlsx，連埋檔名脫敏、完整後掃驗證、貼文字還原同 AI 說明。

**Architecture:** 新增 `dm/export/` 套件：抽取器將 docx／pptx 轉成有序 Block 清單（`BlockDocument`），每個帶文字嘅欄位（`Field`）變成一個 `TextSegment`，所以 `Masker` 現有嘅偵測、代號、abort、覆核邏輯原封不動；遮完再由渲染器寫成 `.md`。xlsx 由 `CleanXlsxHandler` 讀數值、寫全新 workbook。`get_handler(path, mode="ai")` 揀新 handler；`mode="keep"` 就係現有原格式 handler（凍結）。

**Tech Stack:** Python 3.9–3.13、python-docx、python-pptx、openpyxl、lxml、Presidio、spaCy、pytest、Streamlit（GUI）。

**Spec:** `docs/superpowers/specs/2026-12-03-ai-export-design.md`（第一期 = spec 第 7 節「第一期」）

## Global Constraints

- Python 3.9–3.13：唔用 `match`；runtime 用到嘅 type union 用 `typing.Union`；每個新 module 開頭 `from __future__ import annotations`
- 執行時零外連；任何 import presidio 嘅新 module 要先 `from dm.offline import harden; harden()`（照現有寫法）
- 第一期**唔加新 runtime 依賴**（python-docx、python-pptx、openpyxl、lxml、Pillow 已經有）
- 代號格式 `TYPE_NNN` 要原樣出現喺輸出；渲染器**永遠唔轉義 `_`**
- 介面文字用廣東話繁體（同 repo 一致）；`AI使用說明.txt` 用書面語繁體 + 英文
- 測試 fixture 全部虛構，人名公司名用 `config/custom_recognizers.yaml` 現有 demo 字典（陳大文、李小明、黃美儀、周志強、何嘉欣、鴻運電子有限公司、順昌精密…）
- Exit code 維持：0 成功、1 執行錯誤、2 控制失效
- 現有 98 個測試要繼續過；佢哋描述嘅係原格式模式，所以 `tests/conftest.py` 嘅 `masker` fixture 改用 `mode="keep"`
- 跑測試：`.venv/bin/python -m pytest tests/ -q`（venv 已建好，light profile）
- 分支：`claude/brave-galileo-oakhok`

## Review Focus

1. 文字以 `=` 開頭嘅儲存格（例如原文「=見附件」，或者遮完變成 `=PERSON_001`）寫入新 xlsx 時會被 openpyxl 當成公式 → 要保持係文字。測試喺 Task 7
2. 同一次執行入面兩個輸入檔遮完撞同一個名、或者檔名含 Windows 唔准嘅字元 → 唔可以互相覆蓋，唔可以寫檔失敗。測試喺 Task 3
3. docx 文字框用 `mc:AlternateContent`（DrawingML + VML 兩份）→ 內容只可以出現一次。測試喺 Task 5
4. 批次入面有一個有密碼或者損壞嘅 Office 檔 → 清楚報錯、其他檔照處理、exit 1，唔可以成個 traceback 收工。測試喺 Task 9
5. AI 回覆入面嘅代號變體：`PERSON\_001`、`**PERSON_001**`、緊貼中文 `PERSON_001的`、Windows 換行 → 都要還原到。測試喺 Task 8

---

## File Structure

| 檔案 | 責任 |
|---|---|
| `dm/export/__init__.py` | 套件標記 |
| `dm/export/model.py` | `Field`、Block 類別、`BlockDocument`、`ExportOptions`、`DROP_*` 標籤 |
| `dm/export/markdown.py` | `render_markdown(doc) -> str` |
| `dm/export/numbering.py` | Word 自動編號：`format_number()`、`NumberingResolver` |
| `dm/export/docx_extract.py` | `extract_docx(path, options) -> BlockDocument` |
| `dm/export/pptx_extract.py` | `extract_pptx(path, options) -> BlockDocument` |
| `dm/export/xlsx_export.py` | `CleanXlsxHandler`（讀數值、寫全新 xlsx、readback、允許嘅 zip part） |
| `dm/export/handlers.py` | `MarkdownExportHandler`、`get_export_handler()` |
| `dm/naming.py` | `OutputNamer`：輸出路徑每個部件脫敏 |
| `dm/ai_brief.py` | `build_ai_brief()`、`write_ai_brief()` |
| `dm/io/base.py` | 改：`TextSegment.force_entity`；`get_handler(path, mode, options)` |
| `dm/engine/analyzer.py` | 改：加 `force_whole_span()` |
| `dm/pipeline.py` | 改：`Masker(mode, export_options)`、`rel_dir`、強制實體、命名、verify 掛鈎、`MaskResult.dropped`；`Restorer.restore_text()`；代號 regex 容許 `\_` |
| `dm/verify.py` | 改：`readback`、`allowed_parts`、`extra_names` 參數 |
| `dm/reporting.py` | 改：輸出模式、「冇輸出俾 AI 嘅內容」一節 |
| `dm/cli.py` | 改：新開關、逐檔錯誤處理、`rel_dir`、AI 說明、`restore --text` |
| `gui/app.py` | 改：模式剔選、冇輸出報告、AI 說明複製框、貼文字還原 |
| `README.md` | 改：預設流程、AI 版本輸出範圍、原格式模式移去附錄 |
| `tests/make_numbered_docx.py`、`tests/make_media_docx.py`、`tests/make_rich_pptx.py`、`tests/make_rich_xlsx.py` | 新 fixture 生成器 |
| `tests/test_export_*.py`、`tests/test_naming.py`、`tests/test_ai_brief.py`、`tests/test_cli.py`、`tests/test_gui.py`、`tests/test_e2e_ai.py` | 新測試 |

---

### Task 1: 文件模型同 Markdown 渲染

**Files:**
- Create: `dm/export/__init__.py`、`dm/export/model.py`、`dm/export/markdown.py`
- Test: `tests/test_export_markdown.py`

**Interfaces:**
- Consumes: `dm.io.base.TextSegment`、`apply_replacements`（現有）
- Produces（`dm/export/model.py`）：
  - `@dataclass Field(text: str, locator: str, force_entity: Optional[str] = None)`
  - `@dataclass Heading(level: int, text: Field, prefix: str = "")`
  - `@dataclass Paragraph(text: Field, prefix: str = "")`
  - `@dataclass Table(rows: list[list[Optional[Field]]])`（`None` = 合併／空格）
  - `@dataclass Quote(label: str, text: Field)`
  - `@dataclass Placeholder(text: str)`（固定文字，唔遮）
  - `@dataclass Note(label: str, text: Field, author: Optional[Field] = None)`
  - `Block = Union[Heading, Paragraph, Table, Quote, Placeholder, Note]`
  - `@dataclass BlockDocument(body: list[Block], appendix: list[tuple[str, list[Block]]], dropped: Counter)`，方法 `fields() -> list[Field]`（body 先、appendix 後；`Note` 先 author 後 text；`Table` 逐行逐格）、`segments() -> list[TextSegment]`（每個非空白 `Field` 一段，`write` 用 `apply_replacements` 改返 `Field.text`，帶 `force_entity`）
  - `@dataclass(frozen=True) ExportOptions(include_hidden: bool = False, include_comments: bool = True)`
  - 標籤常數（固定文字，後面 task 同報告都用）：`DROP_IMAGE="圖片"`、`DROP_CHART="圖表"`、`DROP_SMARTART="SmartArt"`、`DROP_EMBEDDED="內嵌物件"`、`DROP_MEDIA="影音"`、`DROP_HIDDEN_TEXT="隱藏文字（段）"`、`DROP_HIDDEN_SLIDE="隱藏投影片"`、`DROP_HIDDEN_SHEET="隱藏工作表"`、`DROP_DELETED_REVISION="已刪修訂"`、`DROP_COMMENTS="批註（--no-comments）"`、`DROP_PPTX_COMMENT="PPT 批註"`、`DROP_FORMULA_NO_CACHE="冇快取值嘅公式格"`、`DROP_NUMBERING_FALLBACK="唔支援嘅編號格式（已退回 1, 2, 3）"`、`DROP_DATA_VALIDATION="資料驗證清單"`、`DROP_PIVOT="樞紐分析表"`、`DROP_HYPERLINK="超連結網址"`、`DROP_DEFINED_NAME="已定義名稱"`、`NOTE_HIDDEN_ROWCOL="隱藏行／列（已照輸出）"`
- Produces（`dm/export/markdown.py`）：`render_markdown(doc: BlockDocument) -> str`

渲染規則（全部要有測試）：
- `Heading` → `"#" * level + " " + prefix + text`
- `Paragraph` → `prefix + text`；block 之間一個空行；檔尾一個 `\n`
- `Table` → 第一行做表頭，之後 `| --- |` 分隔行；格內 `|` → `\|`、`\n` → `<br>`；`None` → 空；行唔齊就補空格到最多欄數
- `Quote` → 第一行 `> {label}：{第一行}`，其餘每行 `> {行}`
- `Placeholder` → 原文
- `Note` → `{label} {author}：{text}`（有 author）或 `{label} {text}`
- `appendix` 非空時先輸出 `---`，然後每節 `## {title}` 加該節 blocks
- `_` 唔轉義

- [ ] **Step 1: 寫失敗測試** `tests/test_export_markdown.py`

```python
from collections import Counter
from dm.export.model import (BlockDocument, Field, Heading, Note, Paragraph,
                             Placeholder, Quote, Table)
from dm.export.markdown import render_markdown

def F(t, **kw): return Field(t, "t", **kw)

def test_heading_paragraph_and_codes_not_escaped():
    doc = BlockDocument([Heading(2, F("定義"), prefix="第一條 "), Paragraph(F("由 PERSON_001 負責"))], [], Counter())
    assert render_markdown(doc) == "## 第一條 定義\n\n由 PERSON_001 負責\n"

def test_table_escapes_pipe_newline_and_pads():
    doc = BlockDocument([Table([[F("供應商"), F("備註")], [F("A|B"), None], [F("x\ny")]])], [], Counter())
    out = render_markdown(doc)
    assert "| 供應商 | 備註 |\n| --- | --- |\n| A\\|B |  |\n| x<br>y |  |" in out

def test_quote_multiline_and_note_with_author():
    doc = BlockDocument([Quote("講者備註", F("一\n二"))],
                        [("批註", [Note("[批註1]", F("請跟進"), author=F("PERSON_002"))])], Counter())
    out = render_markdown(doc)
    assert "> 講者備註：一\n> 二" in out
    assert "---\n\n## 批註\n\n[批註1] PERSON_002：請跟進" in out

def test_placeholder_verbatim():
    assert "[圖片 1 已移除]" in render_markdown(BlockDocument([Placeholder("[圖片 1 已移除]")], [], Counter()))

def test_segments_write_back_and_carry_force_entity():
    author = F("Keith", force_entity="PERSON")
    doc = BlockDocument([Paragraph(F("陳大文到場")), Paragraph(F("   "))], [("批註", [Note("[批註1]", F("ok"), author=author)])], Counter())
    segs = doc.segments()
    assert [s.text for s in segs] == ["陳大文到場", "Keith", "ok"]   # 空白 Field 唔出 segment；author 先過 text
    assert segs[1].force_entity == "PERSON"
    segs[0].write([(0, 3, "EMPLOYEE_001")])
    assert doc.body[0].text.text == "EMPLOYEE_001到場"
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_export_markdown.py -q`
Expected: FAIL（`ModuleNotFoundError: dm.export`）

- [ ] **Step 3: 實作 `dm/export/model.py`、`dm/export/markdown.py`**；`TextSegment` 未有 `force_entity` 欄位，喺 `dm/io/base.py` 加 `force_entity: Optional[str] = None`（放最後，有預設值，現有 handler 唔使改）

- [ ] **Step 4: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/test_export_markdown.py -q && .venv/bin/python -m pytest tests/ -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add dm/export dm/io/base.py tests/test_export_markdown.py
git commit -m "feat(export): block document model and markdown renderer"
```

---

### Task 2: Pipeline 接駁：模式、強制實體、verify 掛鈎

**Files:**
- Modify: `dm/io/base.py`（`get_handler`）、`dm/engine/analyzer.py`、`dm/pipeline.py`、`dm/verify.py`、`tests/conftest.py`
- Create: `dm/export/handlers.py`
- Test: `tests/test_export_pipeline.py`

**Interfaces:**
- Consumes: Task 1 嘅 `BlockDocument`、`ExportOptions`、`render_markdown`
- Produces:
  - `dm/export/handlers.py`：`class MarkdownExportHandler`：`__init__(self, doc: BlockDocument)`；`output_suffix = ".md"`；`segments()`、`save(path)`（寫 `render_markdown`，UTF-8）、`scrub_metadata() -> []`、`dropped` property（`doc.dropped`）、`@staticmethod readback(path: Path) -> list[TextSegment]`（整份檔一段、`locator="md:body"`、**冇** protected range）、`allowed_parts = None`
  - `get_export_handler(path: Path, options: ExportOptions) -> Optional[DocumentHandler]`：`.docx` → `MarkdownExportHandler(extract_docx(...))`、`.pptx` → `MarkdownExportHandler(extract_pptx(...))`、`.xlsx/.xlsm` → `CleanXlsxHandler(...)`、其他 → `None`。今個 task 只接 docx／pptx／xlsx 嘅 import 位（lazy import），抽取器喺之後 task 先有
  - `dm/io/base.py`：`get_handler(path, mode: str = "keep", options: Optional[ExportOptions] = None)`；`mode="ai"` 時先試 `get_export_handler`，`None` 就落返現有邏輯
  - `dm/engine/analyzer.py`：`force_whole_span(text: str, detections: list[Detection], entity_type: str) -> list[Detection]`：去頭尾空白後嘅範圍如果有一個偵測啱啱好覆蓋晒，就淨係留佢（`decision="mask"`）；否則回傳一個覆蓋全範圍嘅 `Detection(entity_type=entity_type, score=1.0, recognizer="forced", tier=CUSTOM_TIER, decision="mask")`；空白文字回傳 `[]`
  - `dm/pipeline.py`：
    - `Masker(settings, recognizer_config, vault, *, mode: str = "ai", export_options: Optional[ExportOptions] = None)`；`mode` 唔係 `"ai"`／`"keep"` 就 `ValueError`
    - `mask_file(input_path, output_path=None, *, rel_dir: Optional[Path] = None) -> MaskResult`
    - `MaskResult.dropped: Counter`（由 `getattr(handler, "dropped", Counter())` 抄過嚟）
    - 偵測後：`seg.force_entity` 有值就 `detections = force_whole_span(seg.text, detections, seg.force_entity)`
    - `mode="keep"` 而副檔名係 docx／xlsx／xlsm／pptx：`result.warnings` 加 `KEEP_FORMAT_WARNING = "原格式模式唔會處理圖片、內嵌物件、圖表數據、樞紐分析快取、批註人名清單（people.xml）、以數字儲存嘅電話號碼。唔建議將呢個輸出上載俾 AI；請改用預設嘅 AI 版本。"`
    - 預設輸出副檔名用 `getattr(handler, "output_suffix", src.suffix)`（今個 task 先沿用現有 `_default_output` 命名；Task 3 換成 `OutputNamer`）
    - verify 呼叫：`verify_output(out, settings, recognizer_config, vault, readback=getattr(handler, "readback", None), allowed_parts=getattr(handler, "allowed_parts", None), extra_names=<輸出路徑相對 output_dir 嘅 parts；唔喺 output_dir 底下就 (out.name,)>)`
  - `dm/verify.py`：`verify_output(output_path, settings, recognizer_config, vault, *, readback: Optional[Callable[[Path], list[TextSegment]]] = None, allowed_parts: Optional[Sequence[re.Pattern]] = None, extra_names: Sequence[str] = ()) -> VerifyReport`
    - `readback` 有就用佢攞 segments，冇就照舊 `get_handler(path).segments()`
    - `extra_names` 每個名都用已知實體 regex 掃，命中 → `Leak(term, "filename", name)`
    - `allowed_parts` 有就當輸出係 zip：唔符合任何 pattern 嘅 part → `Leak("<unexpected part>", f"zip:{name}", "")`；所有 part 解碼（UTF-8，`errors="ignore"`）後再用已知實體 regex 掃，命中 → `Leak(term, f"zip:{name}", context)`
  - `tests/conftest.py`：`masker` fixture 改 `Masker(local, recognizers, vault, mode="keep")`；新增 `ai_masker` fixture（`mode="ai"`，其餘一樣）

- [ ] **Step 1: 寫失敗測試** `tests/test_export_pipeline.py`

```python
# 用 monkeypatch 令 get_handler 回傳一個假 handler，唔使等抽取器
class FakeHandler:  # segments: 一段正文 + 一段 force_entity="PERSON" 嘅作者名
    output_suffix = ".md"; allowed_parts = None
    dropped = Counter({"圖片": 2})
    ...

def test_forced_author_masked_even_if_ner_misses(ai_masker, monkeypatch, tmp_path):
    # 作者 "Keith Lam"（唔喺字典）→ 輸出冇 "Keith Lam"，有 PERSON_00N
def test_forced_author_reuses_dictionary_code(ai_masker, monkeypatch, tmp_path):
    # 作者 "陳大文" → 用字典嘅 EMPLOYEE 代號，唔係 PERSON
def test_dropped_counter_reaches_result(...):
    assert result.dropped == Counter({"圖片": 2})
def test_output_suffix_from_handler(...):
    assert result.output.suffix == ".md"
def test_keep_mode_warns_for_office(masker, tmp_path):
    # 用 tests/make_rich_docx.build → result.warnings 有 KEEP_FORMAT_WARNING
def test_invalid_mode_rejected(settings, recognizers, vault):
    with pytest.raises(ValueError): Masker(settings, recognizers, vault, mode="x")
def test_force_whole_span_empty_text():
    assert force_whole_span("  ", [], "PERSON") == []
def test_verify_flags_known_term_in_filename(ai_masker, vault, tmp_path):
    # vault 記低陳大文後，verify_output(..., extra_names=("陳大文_masked.md",)) → leak.locator == "filename"
def test_verify_zip_unexpected_part_and_raw_scan(tmp_path, ...):
    # 整一個 zip：a.xml 含「陳大文」、b.bin；allowed_parts=[re.compile(r"a\.xml")]
    # → leaks 有 "<unexpected part>" @ zip:b.bin，同埋 陳大文 @ zip:a.xml
```

`FakeHandler.readback` 用 `MarkdownExportHandler.readback` 嘅同一個做法（讀成一段）。

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_export_pipeline.py -q`
Expected: FAIL（`ai_masker` fixture／`force_whole_span` 未存在）

- [ ] **Step 3: 實作上面 Interfaces 列出嘅改動**

- [ ] **Step 4: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: 全部 PASS（現有 98 個 + 新測試）

- [ ] **Step 5: Commit**

```bash
git add dm tests
git commit -m "feat(pipeline): ai/keep modes, forced entities and verify hooks"
```

---

### Task 3: 輸出檔名同資料夾名脫敏

**Files:**
- Create: `dm/naming.py`
- Modify: `dm/pipeline.py`（`Masker` 用 `OutputNamer`）、`dm/cli.py`（`_collect_inputs` 回傳 `rel_dir`）
- Test: `tests/test_naming.py`

**Interfaces:**
- Consumes: `MaskingAnalyzer.analyze()`、`Vault.code_for()`（現有）
- Produces:
  - `class OutputNamer(analyzer: MaskingAnalyzer, vault: Vault, out_dir: Path)`
    - `mask_component(text: str, *, source_file: str) -> str`：所有偵測（唔理 decision）都換成 vault 代號（`locator="filename"`）
    - `path_for(src: Path, suffix: str, rel_dir: Optional[Path] = None) -> Path`：`out_dir / <rel_dir 每部件脫敏> / f"{脫敏後 stem}_masked{suffix}"`；字元 `<>:"/\|?*` 換 `_`；去頭尾空白同尾部 `.`；每個部件最長 100 字元；同一個 `OutputNamer` 已經發過嘅路徑就加 `_2`、`_3`（喺 `_masked` 之後、副檔名之前）；**唔理**磁碟上已存在嘅舊檔（重跑會覆蓋上次輸出）
  - `Masker.namer: OutputNamer`；`mask_file()` 冇 `output_path` 時用 `self.namer.path_for(src, suffix, rel_dir)`；兩個模式都用
  - `dm/cli.py`：`_collect_inputs(paths, *, for_mask) -> list[tuple[Path, Optional[Path]]]`；目錄輸入時 `rel_dir = f.parent.relative_to(目錄)`（`Path(".")` 當 `None`）；檔案輸入 `None`。`_TOOL_ARTEFACTS` 加 `"AI使用說明"`

- [ ] **Step 1: 寫失敗測試** `tests/test_naming.py`

```python
def test_stem_with_dictionary_name_is_masked(analyzer, vault, tmp_path):
    p = OutputNamer(analyzer, vault, tmp_path).path_for(Path("陳大文訪談記錄.docx"), ".md")
    assert "陳大文" not in str(p) and p.name.endswith("_masked.md") and "EMPLOYEE_" in p.name

def test_rel_dir_components_masked(analyzer, vault, tmp_path):
    p = OutputNamer(analyzer, vault, tmp_path).path_for(Path("合同.docx"), ".md", rel_dir=Path("鴻運電子/2026"))
    rel = p.relative_to(tmp_path)
    assert "鴻運電子" not in str(rel) and rel.parts[1] == "2026"

def test_collision_within_run_gets_suffix(analyzer, vault, tmp_path):
    n = OutputNamer(analyzer, vault, tmp_path)
    a = n.path_for(Path("x/陳大文.docx"), ".md"); b = n.path_for(Path("y/陳大文.docx"), ".md")
    assert a != b and b.name.endswith("_masked_2.md")

def test_windows_forbidden_chars_replaced(analyzer, vault, tmp_path):
    p = OutputNamer(analyzer, vault, tmp_path).path_for(Path('a:b?c.docx'), ".md")
    assert not any(ch in p.name for ch in '<>:"/\\|?*')

def test_masker_uses_namer(ai_masker, tmp_path):
    src = tmp_path / "陳大文筆記.txt"; src.write_text("ok", encoding="utf-8")
    assert "陳大文" not in ai_masker.mask_file(src).output.name
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_naming.py -q`
Expected: FAIL（`dm.naming` 未存在）

- [ ] **Step 3: 實作 `dm/naming.py`，接入 `Masker` 同 `cli._collect_inputs`**（`cmd_mask` 將 `rel_dir` 傳入 `mask_file`；`cmd_restore` 淨係用 path）

- [ ] **Step 4: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add dm/naming.py dm/pipeline.py dm/cli.py tests/test_naming.py
git commit -m "feat: mask output file and folder names"
```

---

### Task 4: Word 自動編號

**Files:**
- Create: `dm/export/numbering.py`、`tests/make_numbered_docx.py`
- Test: `tests/test_export_numbering.py`

**Interfaces:**
- Produces:
  - `format_number(n: int, num_fmt: str) -> Optional[str]`（唔支援回傳 `None`）
  - `class NumberingResolver(numbering_root: Optional[etree._Element], styles_root: Optional[etree._Element])`
    - `label_for(p: etree._Element) -> Optional[str]`：按文件次序逐段呼叫；有編號就推進計數器並回傳顯示文字（例如 `"第一條"`、`"1.1"`、`"(a)"`、`"-"`），冇就 `None`
    - `unsupported: int`：退回 decimal 嘅次數（Task 5 計入 `DROP_NUMBERING_FALLBACK`）
  - `tests/make_numbered_docx.py`：`build(dest: Path) -> Path`，用 python-docx 開新文件後**直接替換** `word/numbering.xml`，砌出下面嘅編號定義同段落

`format_number` 支援表（全部要測）：

| numFmt | 例子 |
|---|---|
| `decimal` | 1, 2, 10 |
| `decimalZero` | 01, 09, 10 |
| `lowerLetter` / `upperLetter` | a…z，27 → aa（Word 做法：重複字母） |
| `lowerRoman` / `upperRoman` | iv, ix, xiv |
| `chineseCounting`、`chineseCountingThousand`、`taiwaneseCounting` | 一, 十, 十一, 二十, 二十一, 一百, 一百零一, 一百一十 |
| `ideographTraditional` | 甲…癸（1–10），>10 → `None` |
| `decimalFullWidth` | １, １２ |
| `decimalEnclosedCircle` | ①…⑳（1–20），>20 → `None` |
| `bullet` | `"-"` |
| `none` | `""` |
| 其他（`ordinal`、`cardinalText`…） | `None` |

`NumberingResolver` 規則：
- 編號來源：段落 `w:pPr/w:numPr`；冇就沿段落樣式（同 `w:basedOn` 鏈）搵 `w:numPr`；`numId == 0` = 冇編號
- `ilvl`：段落 → 樣式 → `abstractNum` 入面 `w:pStyle` 等於段落樣式嗰層 → 0
- 計數器：`w:num` 有 `w:lvlOverride/w:startOverride` 就以 `numId` 獨立計數；否則同一 `abstractNumId` 共用
- 某層推進時，比佢深嘅層重設（`w:lvlRestart w:val="0"` 嘅層唔重設）
- `w:lvlText` 嘅 `%1`…`%9` 換成對應層嘅當前值（按該層 `numFmt`）；該層 `w:isLgl` 存在時所有 `%n` 用 decimal
- `bullet` 一律回傳 `"-"`；唔支援格式用 decimal 並 `unsupported += 1`

- [ ] **Step 1: 寫失敗測試** `tests/test_export_numbering.py`

```python
@pytest.mark.parametrize("n,fmt,exp", [
    (1,"chineseCounting","一"),(10,"chineseCounting","十"),(11,"chineseCounting","十一"),
    (21,"chineseCounting","二十一"),(101,"chineseCounting","一百零一"),(110,"chineseCounting","一百一十"),
    (3,"ideographTraditional","丙"),(11,"ideographTraditional",None),(27,"lowerLetter","aa"),
    (14,"upperRoman","XIV"),(9,"decimalZero","09"),(12,"decimalFullWidth","１２"),
    (3,"decimalEnclosedCircle","③"),(5,"bullet","-"),(2,"none",""),(2,"cardinalText",None)])
def test_format_number(n, fmt, exp): assert format_number(n, fmt) == exp

def test_contract_numbering_matches_word(tmp_path):
    # make_numbered_docx：abstractNum 0 = lvl0 chineseCounting「第%1條」、lvl1 decimal「%1.%2」+ isLgl、lvl2 lowerLetter「(%3)」
    #                     abstractNum 1 = ideographTraditional「%1、」
    #                     abstractNum 2 = decimal「%1.」，num 3 對佢 startOverride=5
    #                     樣式 "ClauseHeading"（basedOn Normal）pPr 有 numPr numId=1 ilvl=0
    labels = [...]  # 逐段 resolver.label_for(p)
    assert labels == ["第一條","1.1","(a)","(b)","1.2","第二條","2.1","甲、","乙、","5.",None,"第三條"]
    # 最後一段用 "ClauseHeading" 樣式（冇直接 numPr）→ 繼承得到「第三條」；倒數第二段冇編號
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_export_numbering.py -q`
Expected: FAIL（`dm.export.numbering` 未存在）

- [ ] **Step 3: 實作 `format_number`、`NumberingResolver`、`tests/make_numbered_docx.py`**

- [ ] **Step 4: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/test_export_numbering.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add dm/export/numbering.py tests/make_numbered_docx.py tests/test_export_numbering.py
git commit -m "feat(export): resolve Word auto-numbering labels"
```

---

### Task 5: docx → Markdown 抽取器

**Files:**
- Create: `dm/export/docx_extract.py`、`tests/make_media_docx.py`
- Test: `tests/test_export_docx.py`

**Interfaces:**
- Consumes: Task 1 model；Task 4 `NumberingResolver`；Task 2 `get_export_handler`（`.docx` 分支已指向 `extract_docx`）
- Produces: `extract_docx(path: Path, options: ExportOptions) -> BlockDocument`
- Produces: `tests/make_media_docx.py`：`build(dest: Path) -> Path`，內容見 Step 1

抽取規則（spec 6.3 docx 表，具體化）：
- 逐個 `w:body` child：`w:p` → 段落；`w:tbl` → 表格；`w:sdt` → 處理 `w:sdtContent` 入面嘅 children；`w:altChunk` → `Placeholder("[內嵌物件 N 已移除]")` + `DROP_EMBEDDED`
- 段落文字：收 `w:t`；`w:tab` → `"\t"`；`w:br`／`w:cr` → `"\n"`（`w:type="page"` 忽略）；`w:noBreakHyphen` → `"-"`；**唔收** `w:instrText`、`w:delText`、`w:del` 同 `w:moveFrom` 底下任何嘢；`w:ins`、`w:moveTo`、`w:hyperlink`、`w:smartTag`、`w:fldSimple`、行內 `w:sdt` 照遞迴
- `w:del`／`w:moveFrom` 有文字 → 每個 element `DROP_DELETED_REVISION += 1`
- 隱藏：run 嘅 `w:rPr/w:vanish`（冇 `w:val` 或者 `w:val` 唔係 `0`／`false`）→ 唔收；有被跳過 run 嘅段落 `DROP_HIDDEN_TEXT += 1`；`options.include_hidden` 就照收
- 標題：樣式名（經 python-docx 樣式表）符合 `^(heading|標題|标题)\s*(\d)$`（唔分大小寫）→ 該 level；`Title` → 1；否則 `w:outlineLvl` 值 + 1；都冇就普通段落
- 編號：`NumberingResolver.label_for(p)`；有就 `prefix = label + " "`
- `mc:AlternateContent`：只處理 `mc:Choice`，**忽略** `mc:Fallback`
- 文字框（`w:txbxContent`，不論 DrawingML `wps:txbx` 定 VML `v:textbox`）：段落本身唔收佢嘅文字；喺段落之後加 `Quote("[文字框]", Field(文字框內所有段落用 "\n" 連埋))`
- 圖形（喺 `w:drawing`／`w:pict`／`w:object`）按 `a:graphicData/@uri` 或 element 分類，喺段落之後加 Placeholder，同類別內按文件次序編號：
  - `.../picture` 或 VML `v:imagedata` → `[圖片 N 已移除]`、`DROP_IMAGE`
  - `.../chart` → `[圖表 N 已移除]`、`DROP_CHART`
  - `.../diagram` → `[SmartArt N 已移除]`、`DROP_SMARTART`
  - `w:object`（OLE）→ `[內嵌物件 N 已移除]`、`DROP_EMBEDDED`
  - 圖片嘅 alt text（`wp:docPr/@descr`、`@title`）唔輸出
- 表格：逐 `w:tr`／`w:tc`；`w:gridSpan` = k → 一個 Field 加 k-1 個 `None`；`w:vMerge`（冇 `w:val` 或 `continue`）→ `None`；格內段落（連編號 prefix）用 `"\n"` 連埋；巢狀表格每行用 `" / "` 連格、行與行 `"\n"`，接喺格文字後面
- 註腳／尾註引用：段落文字入面插入 `[^N]`（註腳）／`[^eN]`（尾註）；appendix `"註腳"` 節：`Note("[^N]:", Field(內容))`（`type="separator"`／`continuationSeparator` 跳過）
- 批註：`options.include_comments` 時，`w:commentReference` 位置插入 `[批註N]`（N 按首次出現次序）；appendix `"批註"` 節：`Note("[批註N]", Field(內容), author=Field(w:author, force_entity="PERSON"))`；`w:initials` 唔輸出。`include_comments=False` 時唔插標記、冇 appendix，`DROP_COMMENTS += 批註數`
- 頁眉頁腳：所有 section 嘅 header／footer part 段落文字，去重（完全相同就一次），appendix `"頁眉／頁腳"` 節做 `Paragraph`；入面嘅圖形淨係計數，唔出 Placeholder
- Appendix 次序：頁眉／頁腳、註腳、尾註、批註（冇內容嘅節唔出）
- 空段落（冇文字又冇 Quote／Placeholder）唔出
- Locator：`docx:body.p[i]`、`docx:body.tbl[i].r{r}c{c}`、`docx:textbox[i]`、`docx:footnote[N]`、`docx:comment[N]`、`docx:comment[N]@author`、`docx:header[i]`
- 數編號 fallback：`doc.dropped[DROP_NUMBERING_FALLBACK] = resolver.unsupported`（>0 先寫）

- [ ] **Step 1: 寫失敗測試** `tests/test_export_docx.py`

`tests/make_media_docx.py` 要生成：一段「本段由陳大文撰寫」+ 一張 1×1 PNG（Pillow 生成，`add_picture`）；注入一個 `uri=".../chart"` 嘅 `w:drawing`；一個 `w:object`；一個 `mc:AlternateContent`（Choice = `wps:txbx` 文字框「文字框：周志強跟進」，Fallback = VML `v:textbox` 同一句）；一個含 `w:vanish` run「隱藏：何嘉欣」嘅段落；一個 `w:moveFrom` 含「搬走：李小明」；一個 `w:hyperlink` 顯示「鴻運電子網站」連去 `https://hongwan.example/陳大文`；一個欄位 `w:instrText` 「MERGEFIELD 黃美儀」+ 結果文字「（合併欄位）」；一個 3×3 表格：第 1 行「項目」（`gridSpan=2`）、「狀態」；第 2 行「付款」（`vMerge w:val="restart"`）、「鴻運」、「完成」；第 3 行（`vMerge` 繼續）、「順昌」、「待定」。

```python
def md(path, **opt): return render_markdown(extract_docx(path, ExportOptions(**opt)))

def test_rich_docx_structure(tmp_path):            # tests/make_rich_docx.build
    out = md(build_rich(tmp_path / "r.docx"))
    assert "# 內部審計底稿" in out
    assert "> [文字框]：文字框內：周志強負責跟進鴻運電子有限公司嘅付款。" in out
    assert "已刪除" not in out                     # delText 唔出
    assert "## 頁眉／頁腳" in out and "## 註腳" in out and "## 批註" in out
    assert "[批註1] 陳大文：批註內容" in out          # 未遮之前，作者喺 Note 度
    assert "巢狀表格：周志強" in out

def test_media_placeholders_and_counts(tmp_path):
    doc = extract_docx(build_media(tmp_path / "m.docx"), ExportOptions())
    out = render_markdown(doc)
    for s in ("[圖片 1 已移除]", "[圖表 1 已移除]", "[內嵌物件 1 已移除]"): assert s in out
    assert doc.dropped[DROP_IMAGE] == 1 and doc.dropped[DROP_CHART] == 1 and doc.dropped[DROP_EMBEDDED] == 1
    assert out.count("文字框：周志強跟進") == 1      # Review Focus 3
    assert "何嘉欣" not in out and doc.dropped[DROP_HIDDEN_TEXT] == 1
    assert "李小明" not in out and doc.dropped[DROP_DELETED_REVISION] >= 1
    assert "hongwan.example" not in out and "鴻運電子網站" in out
    assert "MERGEFIELD" not in out and "（合併欄位）" in out

def test_include_hidden_option(tmp_path):
    assert "何嘉欣" in md(build_media(tmp_path / "m.docx"), include_hidden=True)

def test_no_comments_option(tmp_path):
    doc = extract_docx(build_rich(tmp_path / "r.docx"), ExportOptions(include_comments=False))
    out = render_markdown(doc)
    assert "批註" not in out.split("---")[0] and "## 批註" not in out and doc.dropped[DROP_COMMENTS] == 1

def test_merged_cells(tmp_path):
    out = md(build_media(tmp_path / "m.docx"))
    assert "| 項目 |  | 狀態 |\n| --- | --- | --- |\n| 付款 | 鴻運 | 完成 |\n|  | 順昌 | 待定 |" in out

def test_numbered_contract(tmp_path):  # Task 4 fixture
    out = md(build_numbered(tmp_path / "n.docx"))
    assert "第一條 " in out and "\n1.1 " in out and "\n(a) " in out and "\n甲、" in out

def test_ai_mode_end_to_end_no_leak(ai_masker, tmp_path):
    r = ai_masker.mask_file(build_rich(tmp_path / "r.docx"))
    assert r.ok and r.output.suffix == ".md"
    text = r.output.read_text(encoding="utf-8")
    for name in ("陳大文","李小明","黃美儀","周志強","鴻運電子","順昌精密","A123456","91234567","EMP-10234","PO-2025-00147"):
        assert name not in text
    assert "[批註1] EMPLOYEE_" in text               # 作者用字典代號（Task 2 規則）
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_export_docx.py -q`
Expected: FAIL（`dm.export.docx_extract` 未存在）

- [ ] **Step 3: 實作 `extract_docx` 同 `tests/make_media_docx.py`**

- [ ] **Step 4: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add dm/export/docx_extract.py tests/make_media_docx.py tests/test_export_docx.py
git commit -m "feat(export): docx to markdown extractor"
```

---

### Task 6: pptx → Markdown 抽取器

**Files:**
- Create: `dm/export/pptx_extract.py`、`tests/make_rich_pptx.py`
- Test: `tests/test_export_pptx.py`

**Interfaces:**
- Consumes: Task 1 model；Task 2 `get_export_handler`（`.pptx` 分支）
- Produces: `extract_pptx(path: Path, options: ExportOptions) -> BlockDocument`；`tests/make_rich_pptx.py`：`build(dest: Path) -> Path`

抽取規則：
- 每張投影片 N（由 1 起，隱藏嘅都計數）：`slide._element.get("show") == "0"` 係隱藏 → `DROP_HIDDEN_SLIDE += 1` 並跳過（`include_hidden` 就照出，標題加 `（隱藏投影片）`）
- 標題：`Heading(2, Field(標題文字), prefix=f"第 {N} 頁：")`；冇標題 → `Heading(2, Field(""), prefix=f"第 {N} 頁")`（空 Field 唔出 segment，渲染成 `## 第 N 頁`）
- 其他形狀按 `(top, left)` 排（`None` 排最尾），標題形狀唔再出；群組遞迴，群組內同樣排序
- 文字框：非空段落 ≥ 2 個時每段 `Paragraph(prefix="  " * level + "- ")`；淨係 1 段就冇 prefix
- 表格 → `Table`（`cell.is_spanned` → `None`）
- 圖片（`MSO_SHAPE_TYPE.PICTURE` 或 placeholder 含圖）→ `[圖片 N 已移除]`、`DROP_IMAGE`
- 圖表：有標題 → `Quote(f"[圖表 N 已移除] 標題", Field(標題))`；冇 → `Placeholder(f"[圖表 N 已移除]")`；`DROP_CHART`
- SmartArt（graphicFrame `a:graphicData/@uri` 以 `/diagram` 結尾）：沿 `dgm:relIds/@r:dm` 關係搵 data part，收所有 `a:t` 非空文字，每個做 `Paragraph(prefix="- ")`；搵唔到 part → `[SmartArt N 已移除]` + `DROP_SMARTART`
- OLE（graphicFrame 含 `p:oleObj`）→ `[內嵌物件 N 已移除]`、`DROP_EMBEDDED`；影片／聲音 → `DROP_MEDIA`（唔出 Placeholder）
- 講者備註：`Quote("講者備註", Field(notes 文字))`，放投影片最尾
- pptx 批註：該投影片 part 嘅 comments 關係數量計入 `DROP_PPTX_COMMENT`
- 母片／版面配置：唔輸出
- Locator：`pptx:slide[N].title`、`pptx:slide[N].shape[i].p[j]`、`pptx:slide[N].shape[i].table.r{r}c{c}`、`pptx:slide[N].smartart[i]`、`pptx:slide[N].notes`

`tests/make_rich_pptx.py` 生成 4 張投影片：
1. 標題「鴻運電子盡調」；文字框兩段「負責人：陳大文」「覆核：黃美儀」；一張 PNG；一個有標題「順昌精密採購額」嘅棒形圖（python-pptx `add_chart`）
2. 標題「明細」；2×2 表格（「供應商」「聯絡人」／「順昌精密」「周志強」）；一個群組（兩個文字框：「群組甲：李小明」位置較低、「群組乙：何嘉欣」位置較高）；講者備註「備註：EMP-10234」
3. 隱藏投影片（`show="0"`），標題「隱藏頁：恒基五金貿易行」
4. 注入 SmartArt：graphicFrame（`uri=".../diagram"`，`r:dm` 指向新加嘅 `ppt/diagrams/data1.xml`，入面 `a:t`「SmartArt：Kathy Ho」），連 relationship 同 content type（做法參考 `tests/make_rich_docx._inject_parts`）

- [ ] **Step 1: 寫失敗測試** `tests/test_export_pptx.py`

```python
def test_slide_headings_and_bullets(tmp_path):
    out = render_markdown(extract_pptx(build(tmp_path / "p.pptx"), ExportOptions()))
    assert "## 第 1 頁：鴻運電子盡調" in out and "- 負責人：陳大文\n\n- 覆核：黃美儀" in out
def test_group_children_sorted_by_position(tmp_path):
    out = ...; assert out.index("群組乙：何嘉欣") < out.index("群組甲：李小明")
def test_table_notes_placeholders(tmp_path):
    doc = extract_pptx(...); out = render_markdown(doc)
    assert "| 供應商 | 聯絡人 |" in out and "> 講者備註：備註：EMP-10234" in out
    assert "[圖片 1 已移除]" in out and "> [圖表 1 已移除] 標題：順昌精密採購額" in out
    assert doc.dropped[DROP_IMAGE] == 1 and doc.dropped[DROP_CHART] == 1
def test_hidden_slide_skipped_and_counted(tmp_path):
    doc = extract_pptx(...); assert "恒基五金" not in render_markdown(doc) and doc.dropped[DROP_HIDDEN_SLIDE] == 1
    assert "## 第 4 頁" in render_markdown(doc)             # 頁碼唔會因為隱藏頁而移位
def test_include_hidden(tmp_path):
    assert "恒基五金" in render_markdown(extract_pptx(..., ExportOptions(include_hidden=True)))
def test_smartart_text_extracted(tmp_path):
    assert "- SmartArt：Kathy Ho" in render_markdown(extract_pptx(...))
def test_ai_mode_end_to_end_no_leak(ai_masker, tmp_path):
    r = ai_masker.mask_file(build(tmp_path / "p.pptx")); text = r.output.read_text(encoding="utf-8")
    assert r.ok and r.output.suffix == ".md"
    for s in ("陳大文","黃美儀","周志強","李小明","何嘉欣","鴻運電子","順昌精密","EMP-10234","Kathy Ho"): assert s not in text
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_export_pptx.py -q`
Expected: FAIL

- [ ] **Step 3: 實作 `extract_pptx` 同 `tests/make_rich_pptx.py`**

- [ ] **Step 4: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add dm/export/pptx_extract.py tests/make_rich_pptx.py tests/test_export_pptx.py
git commit -m "feat(export): pptx to markdown extractor"
```

---

### Task 7: xlsx → 乾淨 xlsx

**Files:**
- Create: `dm/export/xlsx_export.py`、`tests/make_rich_xlsx.py`
- Test: `tests/test_export_xlsx.py`

**Interfaces:**
- Consumes: Task 1 `Field`／`ExportOptions`／`DROP_*`；Task 2 `get_export_handler`（`.xlsx/.xlsm` 分支）、`verify_output` 嘅 `readback`／`allowed_parts`
- Produces: `class CleanXlsxHandler(path: Path, options: ExportOptions)`：`output_suffix = ".xlsx"`、`segments()`、`save(path)`、`scrub_metadata() -> []`、`dropped: Counter`、`@staticmethod readback(path) -> list[TextSegment]`、`allowed_parts: tuple[re.Pattern, ...]`
- Produces: `SENSITIVE_HEADER_RE`（module 常數）；`count_unsupported(ws) -> Counter`（計資料驗證、樞紐分析、圖表、圖片、超連結）

規則：
- 讀兩次：`data_only=True`（數值同公式快取值）、`data_only=False`（認公式）。公式格冇快取值 → 留空，`DROP_FORMULA_NO_CACHE += 1`
- 工作表 `sheet_state` 唔係 `"visible"` → `DROP_HIDDEN_SHEET += 1` 並跳過（`include_hidden` 就照出）
- 每張輸出工作表：名稱做 `Field`（脫敏後 `[]:*?/\` 換 `_`、截 31 字元、撞名加 ` (2)`）；字串格做 `Field`；數字、日期、布林原樣；合併範圍、欄寬、數字格式、行列隱藏旗照搬
- **數字敏感欄**：每欄頭 5 行入面第一個字串格做表頭；表頭符合 `SENSITIVE_HEADER_RE = r"電話|手機|手机|傳真|传真|Tel|Phone|Mobile|Fax|身份證|身份证|身分證|HKID|ID ?No|帳號|账号|帳戶|账户|戶口|Account|A/C|工號|工号|員工編號|员工编号|Staff ?No"`（唔分大小寫）嘅欄，入面整數（或者整數值嘅 float）做 `Field(str(int(v)))`；遮完冇變就寫返原本數字，有變就寫字串。其他欄嘅數字一律唔掃
- 儲存格註解：輸出脫敏後內容，作者 `""`；如果註解文字以 `f"{comment.author}:"` 開頭，呢個前綴（唔包冒號）做 `Field(force_entity="PERSON")`，其餘做另一個 `Field`，寫出時砌返 `f"{前綴}:{其餘}"`
- 寫字串入儲存格後一律 `cell.data_type = "s"`（Review Focus 1）
- 唔輸出，但要計數：資料驗證（`DROP_DATA_VALIDATION`，按 `ws.data_validations.dataValidation` 數）、樞紐分析表（`DROP_PIVOT`，`ws._pivots`）、圖表（`DROP_CHART`，`ws._charts`）、圖片（`DROP_IMAGE`，`ws._images`）、超連結（`DROP_HYPERLINK`，有 hyperlink 嘅格數）、defined names（`DROP_DEFINED_NAME`）。有隱藏行／列 → `NOTE_HIDDEN_ROWCOL` 計隱藏行列總數
- 冇任何可見工作表 → 輸出一張空白 `Sheet1`
- 隱藏工作表喺報告只計數、唔列名（spec 6.10 寫「名稱（脫敏後）」，但隱藏表冇經過脫敏，列名等於將原名寫入報告；改為只計數）
- `wb.properties.creator = None`、`lastModifiedBy = None`
- `.xlsm` 輸出 `.xlsx`
- `readback`：重新開輸出檔，每張工作表名、每個字串格、每個整數格（`str(int(v))`）、每個註解各一段；locator `xlsx:{sheet}!{ref}` 等
- `allowed_parts`（`re.fullmatch`）：`\[Content_Types\]\.xml`、`_rels/\.rels`、`docProps/(app|core)\.xml`、`xl/workbook\.xml`、`xl/_rels/workbook\.xml\.rels`、`xl/styles\.xml`、`xl/theme/theme\d+\.xml`、`xl/sharedStrings\.xml`、`xl/worksheets/sheet\d+\.xml`、`xl/worksheets/_rels/sheet\d+\.xml\.rels`、`xl/comments/comment\d+\.xml`、`xl/drawings/commentsDrawing\d+\.vml`（已實測 openpyxl 3.1 寫值同註解時只產生呢啲 part）

`tests/make_rich_xlsx.py` 生成：
- 可見工作表「陳大文底稿」：A1「供應商」B1「聯絡電話」C1「金額」D1「備註」；A2「鴻運電子有限公司」B2 數字 `91234567` C2 數字 `12345678` D2 字串「=見附件」；A3 公式 `="經辦："&"黃美儀"`（冇快取值）；B3 數字 `13812345678`；A4 帶註解（author「李小明」，text「李小明:\n請覆核順昌精密」）；A5 超連結；一個資料驗證清單「鴻運電子,順昌精密」；第 6 行隱藏；A7 日期 `2026-03-15`
- 隱藏工作表「hidden_周志強」，A1「周志強」
- 一張圖片（Pillow PNG）
- 樞紐分析表 openpyxl 整唔到，所以計數邏輯抽成 `count_unsupported(ws) -> Counter`（module 函數，`CleanXlsxHandler` 用佢），用假 worksheet 物件單元測試

- [ ] **Step 1: 寫失敗測試** `tests/test_export_xlsx.py`

```python
def test_clean_output_values_and_masking(ai_masker, tmp_path):
    r = ai_masker.mask_file(build(tmp_path / "w.xlsx")); assert r.ok and r.output.suffix == ".xlsx"
    wb = openpyxl.load_workbook(r.output); ws = wb.worksheets[0]
    assert "陳大文" not in ws.title and len(wb.worksheets) == 1        # 隱藏表冇出
    assert ws["B2"].value != 91234567 and "PHONE" in str(ws["B2"].value)   # 電話欄數字被遮
    assert ws["C2"].value == 12345678                                   # 金額欄唔郁
    assert ws["D2"].value == "=見附件" and ws["D2"].data_type == "s"    # Review Focus 1
    assert ws["A3"].value is None                                       # 公式冇快取
    assert isinstance(ws["A7"].value, datetime.datetime)
    assert ws.row_dimensions[6].hidden
    c = ws["A4"].comment; assert c.author == "" and "李小明" not in c.text and "順昌精密" not in c.text
    d = r.dropped
    assert d[DROP_HIDDEN_SHEET] == 1 and d[DROP_FORMULA_NO_CACHE] == 1 and d[DROP_DATA_VALIDATION] == 1
    assert d[DROP_IMAGE] == 1 and d[DROP_HYPERLINK] == 1 and d[NOTE_HIDDEN_ROWCOL] == 1

def test_output_zip_only_allowed_parts(ai_masker, tmp_path):
    r = ai_masker.mask_file(build(tmp_path / "w.xlsx"))
    names = zipfile.ZipFile(r.output).namelist()
    assert all(any(p.fullmatch(n) for p in CleanXlsxHandler.allowed_parts) for n in names)
    raw = b"".join(zipfile.ZipFile(r.output).read(n) for n in names).decode("utf-8", "ignore")
    for s in ("陳大文", "李小明", "鴻運電子", "順昌精密", "周志強", "黃美儀"): assert s not in raw

def test_only_hidden_sheets_gives_blank_sheet(ai_masker, tmp_path): ...   # 輸出有一張空白 Sheet1，r.ok
def test_xlsm_becomes_xlsx(ai_masker, tmp_path): ...                       # 輸出副檔名 .xlsx
def test_count_unsupported_pivots():
    ws = SimpleNamespace(_pivots=[object(), object()], _charts=[], _images=[],
                         data_validations=SimpleNamespace(dataValidation=[]), iter_rows=lambda: iter(()))
    assert count_unsupported(ws)[DROP_PIVOT] == 2
def test_verify_catches_leak_in_clean_xlsx(...):
    # 遮完之後用 openpyxl 將一格改返「陳大文」→ verify_output(..., readback=CleanXlsxHandler.readback, allowed_parts=...) 有 leak
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_export_xlsx.py -q`
Expected: FAIL

- [ ] **Step 3: 實作 `CleanXlsxHandler` 同 `tests/make_rich_xlsx.py`**

- [ ] **Step 4: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add dm/export/xlsx_export.py tests/make_rich_xlsx.py tests/test_export_xlsx.py
git commit -m "feat(export): rebuild xlsx with values only"
```

---

### Task 8: 還原貼文字 + AI 說明

**Files:**
- Modify: `dm/pipeline.py`（`build_code_pattern`、`Restorer`）
- Create: `dm/ai_brief.py`
- Test: `tests/test_pipeline.py`（加）、`tests/test_ai_brief.py`

**Interfaces:**
- Produces:
  - `build_code_pattern()`：類型同數字之間接受 `_` 或 `\_`（`(?:\\)?_`）；其餘規則不變
  - `Restorer.restore_text(text: str) -> tuple[str, Counter, Counter]`：回傳（還原後文字、按類型還原數、未知代號）
  - `dm/ai_brief.py`：`TYPE_DESCRIPTIONS: dict[str, str]`；`build_ai_brief(entity_types: Iterable[str]) -> str`；`write_ai_brief(out_dir: Path, entity_types: Iterable[str]) -> Path`（寫 `out_dir / "AI使用說明.txt"`，UTF-8）

`build_ai_brief` 固定文字（照抄），之後列類型：

```
【給 AI 的說明 / Note for the AI】

以下文件已經脫敏。文件中類似 PERSON_001、VENDOR_003 的代號代表真實的人名、公司名或其他識別資料。同一個代號在所有文件中都指同一個實體。

回覆時請：
1. 原樣保留代號，包括大寫、底線和數字（例如 PERSON_001）。不要加反斜線，不要翻譯，不要改寫成「第一位員工」之類的描述。
2. 不要合併或拆開代號。
3. 不要嘗試推測代號背後的真實身份。

These documents have been de-identified. Codes such as PERSON_001 or VENDOR_003 stand for real names of people, companies or other identifiers. The same code refers to the same entity in every document.

When you reply:
1. Keep every code exactly as written (uppercase, underscore and digits, e.g. PERSON_001). Do not escape the underscore, translate it, or paraphrase it.
2. Do not merge or split codes.
3. Do not try to guess the real identity behind a code.

本批文件出現的代號類型 / Code types in these documents:
```

之後每個類型一行 `- {TYPE}：{描述}`，按字母排序；`TYPE_DESCRIPTIONS` 冇嘅類型寫 `- {TYPE}：自訂類型 / custom type`。`TYPE_DESCRIPTIONS`：PERSON 人名 / person name；ORGANIZATION 機構名稱 / organisation；LOCATION 地點 / location；EMAIL_ADDRESS 電郵地址 / email address；PHONE_NUMBER、PHONE_LOCAL 電話號碼 / phone number；DATE_TIME 日期時間 / date or time；IP_ADDRESS IP 地址 / IP address；IBAN_CODE、BANK_ACCOUNT 銀行帳戶號碼 / bank account number；CREDIT_CARD 信用卡號碼 / credit card number；URL 網址 / URL；AMOUNT、MONEY 金額 / amount；EMPLOYEE 員工 / employee；VENDOR 供應商或客戶 / vendor or customer；DEPARTMENT 部門 / department；SITE_NAME 廠區或地點 / site；SITE_CODE 廠區代號 / site code；HK_ID 香港身份證號碼 / HK identity card number；CN_ID 中國居民身份證號碼 / PRC resident ID number；USCC 統一社會信用代碼 / unified social credit code；EMPLOYEE_ID 員工編號 / staff number；CONTRACT_NO 合約或採購單編號 / contract or PO number。

**絕對唔可以**讀 `custom_recognizers.yaml` 嘅 `label`（可能含敏感資料）。

- [ ] **Step 1: 寫失敗測試**

```python
# tests/test_pipeline.py 加
def test_escaped_underscore_restored(vault):
    code = vault.code_for("PERSON", "陳大文")
    text, restored, unknown = Restorer(vault).restore_text(f"由 {code.replace('_', chr(92) + '_')} 負責")
    assert text == "由 陳大文 負責"
@pytest.mark.parametrize("tmpl", ["**{c}**", "{c}的意見", "第一行\r\n{c}\r\n", "`{c}`"])
def test_restore_text_variants(vault, tmpl):                 # Review Focus 5
    code = vault.code_for("PERSON", "陳大文")
    assert "陳大文" in Restorer(vault).restore_text(tmpl.format(c=code))[0]
def test_restore_text_reports_unknown(vault):
    vault.code_for("PERSON", "陳大文")
    assert Restorer(vault).restore_text("PERSON_999")[2]["PERSON_999"] == 1

# tests/test_ai_brief.py
def test_brief_lists_types_and_fixed_rules():
    b = build_ai_brief(["VENDOR", "PERSON", "ZZZ_CUSTOM"])
    assert "不要加反斜線" in b and "Do not escape the underscore" in b
    assert b.index("- PERSON：") < b.index("- VENDOR：") and "- ZZZ_CUSTOM：自訂類型 / custom type" in b
def test_brief_never_uses_yaml_labels(recognizers):
    b = build_ai_brief(["SITE_CODE"]); assert "河源" not in b and "V1=" not in b
def test_write_ai_brief(tmp_path):
    p = write_ai_brief(tmp_path, ["PERSON"]); assert p.name == "AI使用說明.txt" and "PERSON" in p.read_text(encoding="utf-8")
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_pipeline.py tests/test_ai_brief.py -q`
Expected: FAIL

- [ ] **Step 3: 實作**（`restore_text` 用現有 `_restore_spans` + `apply_replacements`）

- [ ] **Step 4: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add dm/pipeline.py dm/ai_brief.py tests/test_pipeline.py tests/test_ai_brief.py
git commit -m "feat: paste-text restore and AI instruction note"
```

---

### Task 9: CLI 同執行紀錄

**Files:**
- Modify: `dm/cli.py`、`dm/reporting.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: Task 2 `Masker(mode, export_options)`；Task 3 `_collect_inputs` tuple；Task 8 `write_ai_brief`、`Restorer.restore_text`
- Produces:
  - `dm mask` 新開關：`--keep-format`（`mode="keep"`）、`--include-hidden`、`--no-comments`
  - `cmd_mask`：逐檔 `try/except Exception`；失敗印 `❌ {name} — 處理失敗：{原因}`（`zipfile.BadZipFile`、`docx.opc.exceptions.PackageNotFoundError`、`KeyError` 等 Office 開唔到嘅情況，原因寫「檔案有密碼保護或已損壞」），繼續下一個；有處理失敗 → exit 1（有控制失效就 exit 2 優先）
  - mask 完寫 `write_ai_brief(settings.output_dir, vault.stats().keys())`，印 `AI 使用說明  : {path}（貼落 AI 對話開頭）`
  - `dm restore`：`--input` 同 `--text` 互斥、必須揀一個；`--text` 由 stdin 讀全部（`sys.stdin.read()`），還原結果寫 stdout（先 `sys.stdout.reconfigure(encoding="utf-8")`，做唔到就算），未知代號警告寫 stderr
  - `write_processing_log(..., mode: str = "ai")`：開頭加 `輸出模式         : AI 版本` 或 `原格式（--keep-format，唔建議上載俾 AI）`；每個檔案 `result.dropped` 非空時加：

```
冇輸出俾 AI 嘅內容（AI 睇唔到）:
    圖片  3
```

- [ ] **Step 1: 寫失敗測試** `tests/test_cli.py`（直接 call `dm.cli.main([...])`，用 `--output-dir`／`--vault-dir` 指去 tmp_path；`capsys` 攞輸出）

```python
def test_mask_default_ai_mode_outputs_md_and_brief(tmp_path, capsys):
    src = build_rich(tmp_path / "in" / "r.docx")
    assert main(["mask", "-i", str(src), "--project", "t", "--output-dir", str(tmp_path/"out"), "--vault-dir", str(tmp_path/"v")]) == 0
    assert list((tmp_path/"out").glob("*_masked.md")) and (tmp_path/"out"/"AI使用說明.txt").exists()
    log = (tmp_path/"out"/"processing_log.txt").read_text(encoding="utf-8")
    assert "輸出模式         : AI 版本" in log
def test_keep_format_flag(tmp_path): ...            # 輸出 .docx，log 有「原格式」
def test_corrupt_office_file_in_batch(tmp_path, capsys):   # Review Focus 4
    d = tmp_path / "in"; d.mkdir(); (d / "bad.docx").write_bytes(b"not a zip"); (d / "ok.txt").write_text("陳大文", encoding="utf-8")
    code = main(["mask", "-i", str(d), ...])
    assert code == 1 and "處理失敗" in capsys.readouterr().out and list((tmp_path/"out").glob("*_masked.txt"))
def test_dropped_section_in_log(tmp_path): ...       # 用 make_media_docx → log 有「冇輸出俾 AI 嘅內容」同「圖片」
def test_restore_text_from_stdin(tmp_path, monkeypatch, capsys):
    # 先 mask 一個含陳大文嘅 txt；再 monkeypatch sys.stdin = io.StringIO("EMPLOYEE_001 跟進")
    assert main(["restore", "--text", "--project", "t", "--vault-dir", ...]) == 0
    assert "陳大文 跟進" in capsys.readouterr().out
def test_restore_requires_input_or_text(): 
    with pytest.raises(SystemExit): main(["restore", "--project", "t"])
```

（`dm.cli.main(argv)` 已經收 `argv`，直接用。）

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_cli.py -q`
Expected: FAIL

- [ ] **Step 3: 實作**

- [ ] **Step 4: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add dm/cli.py dm/reporting.py tests/test_cli.py
git commit -m "feat(cli): ai mode by default, per-file errors, restore --text"
```

---

### Task 10: GUI

**Files:**
- Modify: `gui/app.py`
- Test: `tests/test_gui.py`

**Interfaces:**
- Consumes: Task 2 `Masker(mode, export_options)`；Task 8 `build_ai_brief`、`Restorer.restore_text`
- Produces（GUI 行為）：
  - 側欄：`st.checkbox("保留原格式（唔建議上載俾 AI）", value=False, key="keep_format")`、`st.checkbox("包括隱藏內容", value=False, key="include_hidden")`、`st.checkbox("輸出批註", value=True, key="include_comments")`；現有專案輸入加 `key="project"`、vault 目錄輸入加 `key="vault_dir"`；`_load_masker` 快取 key 包埋三個新值
  - 脫敏頁：每個檔案顯示 `result.dropped`（標題「AI 睇唔到嘅內容」，表格「項目／數量」）；批次完成後顯示 `st.code(build_ai_brief(vault.stats().keys()), language=None)`，上面一行說明「複製呢段，貼落 AI 對話開頭」
  - 還原頁：新增 `st.text_area("貼上 AI 回覆", key="restore_paste")` + `st.button("還原文字", key="restore_paste_btn")` → `st.code(還原結果, language=None)` + `st.download_button("下載 .md", data=還原結果, file_name="restored.md")`；有未知代號用 `st.warning` 列出
  - 保留原格式時，結果旁邊 `st.warning(KEEP_FORMAT_WARNING)`

- [ ] **Step 1: 安裝 GUI 依賴**

Run: `.venv/bin/pip install -q -r requirements-gui.txt`
Expected: 無錯誤

- [ ] **Step 2: 寫失敗測試** `tests/test_gui.py`（`pytest.importorskip("streamlit")`；用 `streamlit.testing.v1.AppTest`）

```python
def test_app_loads_without_error():
    at = AppTest.from_file("gui/app.py", default_timeout=60).run(); assert not at.exception
def test_paste_restore(tmp_path):
    v = Vault(tmp_path / "t.db", "t"); code = v.code_for("PERSON", "陳大文"); v.close()
    at = AppTest.from_file("gui/app.py", default_timeout=60).run()
    at.text_input(key="project").set_value("t"); at.text_input(key="vault_dir").set_value(str(tmp_path))
    at.text_area(key="restore_paste").set_value(f"{code} 跟進"); at.button(key="restore_paste_btn").click().run()
    assert any("陳大文 跟進" in c.value for c in at.code)
```

（vault 檔名要同 GUI 嘅 `_safe(project)` 規則一致：`"t"` → `t.db`。）

- [ ] **Step 3: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_gui.py -q`
Expected: FAIL（`restore_paste` widget 未存在）

- [ ] **Step 4: 實作**

- [ ] **Step 5: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: 全部 PASS

- [ ] **Step 6: Commit**

```bash
git add gui/app.py tests/test_gui.py
git commit -m "feat(gui): ai mode options, dropped report, paste restore"
```

---

### Task 11: 端到端驗收 + README

**Files:**
- Create: `tests/test_e2e_ai.py`
- Modify: `README.md`

**Interfaces:**
- Consumes: 全部之前嘅 task；`demo/generate_demo.main(out_dir)`（回傳 `ground_truth.json` 路徑）

- [ ] **Step 1: 寫測試** `tests/test_e2e_ai.py`

```python
def test_demo_fixtures_ai_mode_zero_residue(ai_masker, tmp_path):
    gt = json.loads(generate_demo.main(tmp_path / "fx").read_text(encoding="utf-8"))
    spans = {s["text"] for seg in gt["segments"] for s in seg["spans"] if len(s["text"]) >= 2}
    for name in ("訪談記錄.docx", "匯報簡報.pptx", "底稿明細.xlsx"):
        r = ai_masker.mask_file(tmp_path / "fx" / name); assert r.ok, r.leaks
        text = (r.output.read_text(encoding="utf-8") if r.output.suffix == ".md"
                else "\n".join(s.text for s in CleanXlsxHandler.readback(r.output)))
        assert not [s for s in spans if s in text]
        assert not [s for s in spans if s in r.output.name]
```

- [ ] **Step 2: 跑測試**

Run: `.venv/bin/python -m pytest tests/test_e2e_ai.py -q`
Expected: PASS。如果 FAIL，用 `superpowers:systematic-debugging` 搵原因（通常係抽取器分段同 benchmark 唔同），修正抽取器，唔好改測試

- [ ] **Step 3: 跑效能檢查**（spec 第 7 節：50 頁合同或 5,000 個文字格，一分鐘內）

Run: 用 `tests/make_rich_xlsx.py` 嘅做法臨時砌一個 5,000 個文字格嘅 workbook（scratchpad 入面，唔 commit），`time .venv/bin/python -m dm mask -i <檔> --project perf --output-dir <tmp>`
Expected: `real` < 60s。超過就喺 `Masker` 對相同文字做偵測快取（同一個 `seg.text` 只 analyze 一次），再量

- [ ] **Step 4: 改寫 `README.md`**
  - 第 1 節流程圖改為 AI 版本（輸出 `.md`／`.xlsx`、`AI使用說明.txt`）
  - 第 3 節快速開始：輸出例子改為 `EMPLOYEE_001訪談_masked.md`；加 `restore --text`、GUI 貼文字還原；常用選項表加 `--keep-format`、`--include-hidden`、`--no-comments`
  - 新一節「AI 版本會輸出乜、唔會輸出乜」：照 spec 6.3（docx／pptx／xlsx）同 6.4 表格寫成用戶睇得明嘅版本
  - 加一句：脫敏移除嘅係身份資料，金額、條款、日期等商業內容仍然喺輸出入面，上載前要符合公司政策
  - 第 9 節「各格式覆蓋範圍」改名為附錄「原格式模式（`--keep-format`）」，開頭貼 `KEEP_FORMAT_WARNING` 嘅內容
  - 專案結構樹加 `dm/export/`、`dm/naming.py`、`dm/ai_brief.py`

- [ ] **Step 5: 跑全部測試同 selfcheck**

Run: `.venv/bin/python -m pytest tests/ -q && .venv/bin/python -m dm selfcheck`
Expected: 全部 PASS；selfcheck 冇 ❌

- [ ] **Step 6: Commit 同 push**

```bash
git add tests/test_e2e_ai.py README.md
git commit -m "test: end-to-end ai export acceptance; docs: README for ai mode"
git push -u origin claude/brave-galileo-oakhok
```
