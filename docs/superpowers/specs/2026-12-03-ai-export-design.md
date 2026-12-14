# 設計文件：「AI 版本」輸出模式

- 日期：2026-12-03
- 狀態：草稿，待用戶批核
- 範圍：項目級改動（分五期）

---

## 1. 目的同背景

用戶做內部審計／顧問工作，手上有合同、同事嘅 working paper、訪談記錄等
敏感文件。佢想將呢啲文件**上載俾雲端 AI（Claude、Gemini 等）分析整理**，
但唔可以令任何人名、公司名、身份證號之類嘅資料外洩。

用戶嘅要求（佢自己講嘅）：

- 要處理 Word、Excel、PPT、PDF，內容有繁中、簡中、英文
- 喺本機執行，**唔用 LLM**。本地細模型（spaCy NER、OCR）可以接受
- 目標係「脫敏 → 上載俾 AI → 唔會外洩」
- 還原（將 AI 回覆入面嘅代號換返真名）最好有，冇都可以自己對返

呢個 repo 已經有一套成熟嘅脫敏引擎（Presidio + 中文強化 + 公司字典 +
vault 代號 + 後掃驗證），支援 docx / xlsx / pptx / csv / txt / md，
做法係**原格式就地替換**（Word 出 Word）。今次嘅改動係將預設輸出改為
「AI 版本」：抽出內容、脫敏、寫成一個全新嘅乾淨檔案。

### 點解要改

原格式就地替換係「黑名單」做法：要逐個搵出檔案入面所有收埋文字嘅位置，
漏一個就外洩。代碼審閱發現以下位置現時冇處理，而後掃驗證用同一套讀取
邏輯，所以一樣睇唔到：

- Word／PPT 入面嘅圖片、截圖
- `word/people.xml`（批註人姓名）
- Word 圖表同佢連住嘅內嵌 Excel 數據、內嵌 OLE 物件
- Excel 公式入面嘅字串（只警告，唔遮）、樞紐分析表快取、以數字儲存嘅電話號碼
- **輸出檔名**：`陳大文訪談記錄.docx` 會輸出成 `陳大文訪談記錄_masked.docx`，
  上載時檔名直接洩漏

「AI 版本」係「白名單」做法：輸出檔係全新砌出嚟嘅，入面只有我哋明確抽出
並脫敏過嘅內容，冇任何收埋嘅位置。抽漏咗嘅內容只會令 AI 睇少咗嘢
（質素問題），唔會變成外洩（保安問題）。

---

## 2. 用戶工作流程

```
原始文件（docx/xlsx/pptx/pdf…）
   │  dm mask（預設 AI 版本）
   ▼
output/
   VENDOR_001_合同_masked.md        ← 上載俾 AI
   working_paper_masked.xlsx        ← 上載俾 AI
   AI使用說明.txt                   ← 貼落 AI 對話開頭
   processing_log.txt / review_queue.xlsx
vault/（對照表，絕對唔上載）
   │
   ▼  AI 回覆（通常喺對話框）
dm restore --text  或  GUI「貼文字還原」
   ▼
代號換返真名，喺本機睇
```

---

## 3. 目標、非目標、反目標

### 目標

1. 預設輸出「AI 版本」：
   - docx / pptx / pdf → Markdown（`.md`）
   - xlsx / xlsm → 全新乾淨 `.xlsx`（只有數值）
   - csv / txt / md → 同格式（現有 handler 本身已經係純文字，維持不變）
2. 支援 PDF：電子版直接抽字；掃描版用本機 OCR（第四期）
3. 英文文件有 NER 後備（而家只有中文模型）
4. 為合同加規則式後備識別（當事方、公司後綴、稱謂人名、地址），減少對字典嘅依賴
5. 輸出檔名、資料夾名都要脫敏
6. 還原支援「貼文字」，並附一段俾 AI 嘅說明，令 AI 原樣保留代號
7. 每個檔案報告「有咩冇輸出」（圖片幾多張、隱藏工作表幾多張等），等用戶知道 AI 睇唔到乜

### 非目標

- 保留原本嘅排版、字型、顏色
- 遮蔽圖片入面嘅內容（圖片一律移除，第四期可選擇 OCR 抽字）
- 將 AI 改過嘅內容寫返入原格式檔案
- 用 LLM 做偵測
- 令商業內容變成可以公開：金額、條款、日期等商業資料仍然喺輸出入面。
  脫敏只係移除身份資料，上載與否仍然要符合公司政策

### 反目標（技術上做到但都算失敗）

- 執行時有任何外連
- 已知實體（字典詞或者 vault 記錄過嘅寫法）出現喺任何輸出檔或者輸出檔名入面
- 內容靜靜地冇咗而用戶唔知（例如合同條款號消失，AI 講唔出「第 3.2 條」，
  但報告冇提）
- AI 版本入面嘅代號被 Markdown 轉義（`PERSON\_001`），令還原失效

---

## 4. 限制

- 完全本機執行，執行時零外連；`dm selfcheck` 要驗證到
- Python 3.9 – 3.13（現有限制，來自 `spacy-pkuseg`）。新依賴要喺呢個範圍
  有 Windows wheel；做唔到嘅（例如 OCR 依賴），只限該 profile 收窄版本，並喺 bootstrap 講明
- 公司電腦常見 SSL 檢查同受限網絡，安裝流程要支援離線 wheel（現有 README 2.5 / 11 節做法）
- 依賴要用寬鬆授權（MIT / BSD / Apache / MPL）。**唔用 AGPL**（例如 PyMuPDF），
  避免公司法務問題
- 現有十條「已知陷阱」（README 第 10 節）全部仍然適用，唔可以退步

---

## 5. 做法比較（用戶已揀 B）

| | 做法 | 取捨 |
|---|---|---|
| A | 保留原格式，逐個補漏 | 個樣同原檔一樣；但要補嘅位置冇盡頭，PDF 要真係刪底層文字再填代號，掃描 PDF 要喺圖片上遮，難做得穩 |
| **B** | **一律輸出 AI 版本（Markdown / 乾淨 xlsx）** | **白名單，驗證可以完全覆蓋；PDF 易做；AI 讀 Markdown 更準。代價係失去排版，Word 自動編號要自己砌返** |
| C | A 同 B 並存並繼續投資 A | 維護兩條路，A 嘅補漏工作照樣要做 |

**用戶揀咗 B。**

### Repo 策略（設計者決定，用戶問過意見）

喺現有 repo 上改，唔開新 repo。理由：識別、代號、vault、還原、驗證呢啲
同格式無關嘅核心已經做好並經過實測；要改嘅只係格式讀寫層，而現有
`TextSegment` / `DocumentHandler` 介面啱啱好容得落新嘅輸出模式。

現有原格式模式保留做 `--keep-format`（非預設），**凍結**：唔再補漏，
執行時印出警告列明佢唔處理嘅位置（見 6.9）。

---

## 6. 設計

### 6.1 架構

核心想法：**AI 版本 handler 實作同一個 `DocumentHandler` 介面**
（`segments()` / `save()` / `scrub_metadata()`），所以 `Masker.mask_file()`
嘅偵測、代號分配、abort 政策、覆核清單全部唔使改。

```
get_handler(path, mode="ai")          mode="keep" → 現有 handler（凍結）
   │
   ├─ 抽取器（每種格式一個）──► 文件模型：有序 Block 清單
   │                              Heading / Paragraph / Table / Note /
   │                              PageMarker / Placeholder …
   ├─ segments()：每個帶文字嘅欄位一個 TextSegment，
   │              write callback 改返 Block 入面嘅文字
   └─ save()：渲染器將 Block 清單寫成 .md，或者寫成全新 .xlsx
```

需要嘅改動：

- `get_handler()` 加 `mode` 參數；handler 提供 `output_suffix`
  （docx → `.md`），`Masker._default_output()` 用佢
- AI 版本 handler 嘅 `scrub_metadata()` 係 no-op（新檔案冇繼承任何 metadata），
  但要確保渲染器寫出嘅檔案冇作者等欄位
- 抽取器同時記低「冇輸出嘅嘢」（見 6.10），經 `MaskResult` 帶出去報告
- 文件模型同渲染器係所有 Markdown 輸出格式（docx / pptx / pdf）共用

偵測係逐個 segment 做（段落、表格儲存格各自一段），保留現有嘅 locator
精度（`docx:p[12]`、`pptx:slide[3]`、`pdf:page[5]`），覆核清單先有用。

### 6.2 Markdown 渲染規則（所有格式共用）

- **唔好轉義 `_`**。代號 `PERSON_001` 一定要原樣出現。CommonMark 對字內底線
  唔當強調，所以安全
- 表格儲存格內：`|` 轉義成 `\|`，換行轉成 `<br>`
- 圖片、圖表、內嵌物件等換成佔位：`[圖片 3 已移除]`、`[圖表 1 已移除：<標題>]`、
  `[內嵌物件 2（Excel）已移除]`。編號喺同一份檔案內遞增
- 檔案開頭唔寫原檔名（原檔名可能含敏感資料）

### 6.3 各格式規格

#### docx → .md

| 內容 | 處理 |
|---|---|
| 正文段落、表格 | 按文件次序輸出（逐個 body child 行：`w:p`、`w:tbl`、`w:sdt`） |
| 標題 | 段落樣式 Heading N／標題 N／Title，或者 `w:outlineLvl` → `#` × N |
| **自動編號** | **按 Word 顯示嘅樣輸出編號**（見下面） |
| 表格 | Markdown 表格；合併儲存格內容寫一次，其餘留空；巢狀表格由 builder 決定點攤平 |
| 文字框 | 喺錨點位置輸出為 `> [文字框] …`。**注意 `mc:AlternateContent`**：同一個文字框有 DrawingML 同 VML 兩份，只可以取一份，否則內容重複 |
| 頁眉／頁腳 | 收集所有 section 嘅版本，去重後喺文末「頁眉／頁腳」一節輸出一次 |
| 註腳／尾註 | `[^n]` 加文末定義 |
| 批註 | 包括（審閱意見對分析有用）。喺錨點後加 `[批註1]`，文末列出 `[批註1] <作者代號>：內容`。**作者名一定要遮**：先用偵測層睇吓成個作者名係咪已知實體（例如字典嘅 EMPLOYEE），係就用嗰個代號，令 AI 知道批註人同正文嗰個人係同一個；唔係就強制當 PERSON 遮蔽（作者按定義就係人名，單獨一個名 NER 好易漏）。`--no-comments` 可以剔走 |
| 修訂 | 以「接受全部修訂」嘅樣輸出：包括 `w:ins`、`w:moveTo`；**唔包括** `w:delText`、`w:moveFrom`。作者屬性唔輸出 |
| 欄位 | 輸出欄位結果；`w:instrText`（欄位指令，例如 MERGEFIELD、mailto）唔輸出 |
| 隱藏文字（`w:vanish`） | 預設唔輸出（見 6.4） |
| 超連結 | 只輸出顯示文字，唔輸出 URL |
| 圖片、圖表、SmartArt、內嵌物件、`altChunk` | 佔位 + 計數。圖片 alt text 唔輸出 |
| metadata、`people.xml`、`settings.xml`、`custom.xml` | 唔輸出（白名單自然排除） |

**自動編號**（合同場景嘅重點，做錯 AI 就引用唔到條款）：

- 解析 `numbering.xml`：`w:num` → `w:abstractNum` → `w:lvl`（`w:start`、`w:numFmt`、
  `w:lvlText`、`w:lvlRestart`、`w:isLgl`），支援 `w:lvlOverride` / `w:startOverride`
- 段落編號來源：直接 `w:numPr`，或者由段落樣式繼承
- 按文件次序維護計數器，正確處理多層（`%1.%2`）同上層變動時下層重設
- 要支援嘅 `numFmt`：`decimal`、`lowerLetter`、`upperLetter`、`lowerRoman`、
  `upperRoman`、`chineseCounting`、`chineseCountingThousand`、`ideographTraditional`
  （甲乙丙）、`taiwaneseCounting`、`decimalFullWidth`、`decimalEnclosedCircle`、
  `bullet`（輸出 `-`）、`none`
- 唔支援嘅格式退回 `decimal`，並計入報告

#### pptx → .md

- 每張投影片：`## 第 N 頁：<標題>`，標題 placeholder 行先，其餘形狀按位置
  （上至下、左至右）排序；群組遞迴
- 表格 → Markdown 表格
- 圖表：佔位 + 圖表標題
- SmartArt：輸出文字做項目清單（經 graphicFrame 關係搵返屬於邊張投影片）；
  做唔到就佔位 + 計數
- 講者備註：投影片尾 `> 講者備註：…`
- 母片／版面配置文字：唔輸出（範本樣板字）
- 隱藏投影片：預設唔輸出（見 6.4）
- pptx 批註：唔輸出，計數

#### xlsx / xlsm → 全新 .xlsx

- 用 `data_only=True` 讀，攞公式嘅快取值。輸出**只有數值**，唔輸出公式。
  公式冇快取值（檔案唔係由 Excel 儲存）→ 該格留空並計數
- 全新 workbook：工作表次序不變；工作表名稱脫敏（31 字元上限、唯一性）；
  儲存格值、合併範圍、欄寬、數字格式（令日期仍然係日期）照搬
- 儲存格註解：照輸出（脫敏後），作者欄留空。如果註解文字以「作者名:」開頭
  （舊式 Excel 註解常見），呢個前綴強制當 PERSON 遮蔽
- 唔輸出：超連結、頁首頁尾、defined names、資料驗證清單（下拉選單成日有
  供應商名）、條件格式、樞紐分析表、圖表、圖片。能夠平價計數嘅就計數
- 隱藏工作表（包括 veryHidden）：預設唔輸出。隱藏行／列：**照輸出**，
  保持儲存格位置同原檔一致，方便用戶對返原檔，並喺報告列出
- **以數字儲存嘅敏感資料**：現有 handler 只掃字串儲存格。電話、帳號以數字
  儲存（`91234567`）會漏。要求：
  - 電話／身份證／帳號欄（表頭含「電話、Tel、手機、身份證、帳號、Account」等）
    嘅數字 → 當文字偵測，命中就換成代號字串
  - 金額欄嘅數字唔可以被誤遮（金額預設唔遮）
  - 具體判斷方法留俾 builder，但以上兩條要有測試
- `.xlsm` 輸出 `.xlsx`（巨集唔輸出）

#### pdf → .md（第二期）

- 依賴：`pdfplumber`（MIT，底層 pdfminer.six）抽字同表格；
  `pypdfium2`（Apache/BSD）用嚟渲染頁面（第四期 OCR 用）
- 每頁 `## 第 N 頁`；表格 → Markdown 表格；表格以外嘅文字按行同行距砌返段落
- 每頁重複嘅頁眉頁腳（例如出現喺過半頁數嘅頂部／底部同一行）抽出嚟，
  文末輸出一次（builder 決定判斷方法）
- PDF 註解（annotation）內容：輸出做 `> 註解：…`；連結 URL 唔輸出
- 表單欄位（AcroForm）嘅值：輸出做「表單欄位」清單
- **掃描頁判斷**：該頁文字少（例如 < 20 字）而圖片覆蓋大部分版面 → 掃描頁
- **亂碼判斷**：抽出嚟嘅字有大量 `(cid:NNN)`、U+FFFD、私用區字元 → 當無法讀取
- 第二至三期：掃描頁或亂碼頁輸出 `[第 N 頁係掃描圖片，未 OCR，已略過]` 並警告；
  第四期改為 OCR
- 有開啟密碼嘅 PDF：清楚報錯，支援 `--pdf-password`。只有權限密碼嘅照處理

#### csv / txt / md

維持現有 handler（本身已經係純文字白名單）。只加檔名脫敏。

#### 舊格式 .doc / .xls / .ppt（第五期）

搵到 LibreOffice（`soffice` 喺 PATH 或 Windows 常見安裝位置）就 headless 轉做
docx / xlsx / pptx 到暫存目錄再處理；搵唔到就報錯，提示用 Office「另存新檔」。
暫存檔處理完即刪。

### 6.4 隱藏內容、修訂、批註政策

原則：**打開檔案時正常睇唔到嘅嘢，預設唔輸出**；有分析價值、睇得到嘅附加
內容（批註）照輸出但脫敏。

| 內容 | 預設 | 開關 |
|---|---|---|
| Word 隱藏文字 | 唔輸出 | `--include-hidden` |
| 隱藏投影片 | 唔輸出 | `--include-hidden` |
| Excel 隱藏工作表 | 唔輸出 | `--include-hidden` |
| Excel 隱藏行／列 | 輸出（保持位置） | — |
| Word 已刪除修訂 | 唔輸出 | —（唔提供開關） |
| Word 批註 | 輸出（作者強制遮蔽） | `--no-comments` |
| Excel 註解 | 輸出（作者留空） | `--no-comments` |

全部「唔輸出」嘅項目都要計入 6.10 嘅報告。

### 6.5 輸出檔名同資料夾名脫敏

- 每個輸出路徑部件（輸入係目錄時保留相對子目錄結構）都過一次偵測，命中就換成代號，
  再加 `_masked`。例：`鴻運電子/陳大文訪談.docx` → `VENDOR_001/EMPLOYEE_001訪談_masked.md`
- 撞名就加 `_2`、`_3`
- 兩個模式（AI 版本同 `--keep-format`）都要做
- 後掃驗證要連檔名一齊檢查

### 6.6 偵測層改動

1. **英文 NER（第三期）**：加英文 spaCy 模型（light：`en_core_web_md`；
   accurate：`en_core_web_trf`）。按 segment 嘅字元比例分流：以中文為主 → 中文模型
   （照舊先繁轉簡）；純拉丁字母 → 英文模型；中英混合 → 兩個都跑，再用現有
   `resolve_overlaps()` 合併。
   **陷阱**：Presidio 嘅自訂 recognizer 係按語言註冊嘅，公司字典同 regex 要喺
   兩個語言都註冊，否則英文 segment 上字典會靜靜失效（同陷阱 10.1 同一類問題）
2. **規則式後備（第三期）**：放喺新檔 `config/builtin_rules.yaml`，同用戶維護嘅
   公司字典分開，免得用戶改壞：
   - **合同當事方欄位**：行首「甲方／乙方／丙方／賣方／買方／出租人／承租人／
     委託方／受託方／Party A／Party B／Seller／Buyer／Lessor／Lessee／Contractor／
     Client」加冒號後面嘅值；「法定代表人／聯絡人／簽署人／Authorised Signatory／
     Name」後面嘅值 → PERSON
   - **公司後綴**：中文名加「有限公司／股份有限公司／有限責任公司／集團／公司／行／
     廠／事務所」；英文大楷詞加「Limited／Ltd／Co., Ltd／Inc／LLC／Corp／Company／
     Group／Holdings／PLC／LLP／GmbH／Pte Ltd」。中文左邊界用標點、行首或者
     「由、與、和、及、向、致」等字判斷，寧願遮多
   - **稱謂人名**：百家姓（單姓同複姓）加 1–2 字，後面跟「先生／小姐／女士／經理／
     主任／總監／總經理／董事／主席／律師」等，或者前面係「致／經辦人／負責人」；
     英文 Mr／Ms／Mrs／Miss／Dr／Prof 加 1–3 個大楷詞
   - **地址**：中文地址（省市區縣鎮街道路號樓室座大廈）；香港英文地址
     （Flat／Unit／Room … Floor／F … Building／Centre／Tower … Road／Street … Kowloon／
     Hong Kong／N.T.）
   - 分數同具體 regex 由 builder 用 benchmark 調；驗收見第 7 節
   **實作現況（2026-12-14，提前喺第一期之後做咗一部分）**：
   - 已做：英文 NER（分流簡化咗：有中文字就跑中文模型，有兩個以上英文字母
     就跑英文模型；英文模型冇裝會照跑並提示）；字典、規則、電話喺兩個語言都註冊
   - 已做：公司後綴、稱謂人名（只用「先生／小姐／女士／太太／夫人」同英文
     Mr／Ms／Dr 等——「經理／董事」第一個字成日都係姓，誤遮太多）、銀行戶口格式。
     規則寫喺 `dm/engine/builtin_rules.py` 而唔係 YAML（邊界判斷要用程式），
     開關係 `policy.builtin_rules`。中文左邊界**唔**用「和、向、致」——呢啲字
     成日喺公司名入面（「和記」），改用「甲方／由／與／及」等加最後一個邊界詞切
   - 未做：合同當事方欄位、地址、「以下簡稱」別名
   - 用戶字典改喺 GUI「字典」分頁維護，寫入 `config/user_dictionary.yaml`
     （gitignore、更新唔會覆蓋）
3. **日期預設唔遮**：將 `DATE_TIME` 由預設 `entities` 移去類似 `amount_entities`
   嘅開關，加 `--mask-dates`。理由：合同同底稿分析好依賴日期（生效日、付款時序），
   日期本身好少可以識別到人。benchmark ground truth 要相應更新
4. **OCR 文字嘅模糊比對（第四期）**：OCR 可能將「陳大文」讀成「陳大丈」，令字典
   配唔中。對 OCR 得出嘅 segment，字典詞（≥ 3 字）容許 1 個字差異嘅都當命中，
   照遮並入覆核清單

### 6.7 後掃驗證（AI 版本）

輸出檔本身就係全部要送出嘅內容，所以驗證可以完全覆蓋：

- `.md`：重新讀成純文字（**唔套用** Markdown code block 保護，因為內容係我哋
  生成嘅），跑現有層次 1（已知實體 → 硬失敗、刪檔、exit 2）同層次 2（殘留警告）
- `.xlsx`：重新開輸出檔，掃所有儲存格（數字都轉字串掃）、工作表名、註解。
  另外檢查 zip 入面**只有預期嘅 part**（workbook、worksheets、sharedStrings、
  styles、theme、comments 同佢需要嘅 vmlDrawing、docProps、rels、Content_Types），
  有其他（media、pivot、embeddings、charts、externalLinks）即硬失敗；再對所有
  XML part 嘅原始文字做一次已知實體掃描
- 檔名：輸出路徑每個部件都要掃

### 6.8 還原同 AI 說明

- CLI：`dm restore --project P --text` 由 stdin 讀，結果印去 stdout；
  `dm restore --input <檔案>` 維持現有（md / txt / docx / xlsx / csv / pptx）
- GUI「還原」頁加一個貼文字框：貼上 AI 回覆 → 顯示還原結果，可以複製或者
  下載 .md
- 代號配對要容忍 AI 常見嘅改寫：`PERSON\_001`（Markdown 轉義）、`Person_001`
  （大小寫，現有已支援）、`**PERSON_001**`（粗體，現有應該已經得，要有測試）。
  其他變體（`PERSON-001`、`Person 001`）由 builder 評估誤配風險後決定
- 每次 mask 喺輸出目錄生成 `AI使用說明.txt`（中英對照），GUI 亦顯示一個複製框：
  - 文件已脫敏；`PERSON_001`、`VENDOR_003` 呢類係代號，同一代號喺所有文件
    指同一個實體
  - 回覆時原樣保留代號（大小寫、底線），唔好翻譯、轉義、合併或者估真實身份
  - 列出今次出現過嘅 entity type 名（例如 PERSON、VENDOR），配內置嘅通用說明
  - **唔可以**包括 `custom_recognizers.yaml` 嘅 `label`：佢可能本身就有敏感資料
    （例如現有範例「廠區代號（V1=河源 / V2=成都 / V8=越南）」）

### 6.9 原格式模式（`--keep-format`）

- 現有 handler 原封不動，只加檔名脫敏
- 每次執行印出警告：呢個模式唔處理圖片、內嵌物件、圖表數據、樞紐分析快取、
  批註人名清單、以數字儲存嘅電話，唔建議上載俾 AI
- GUI 用一個「保留原格式（唔建議上載俾 AI）」嘅剔選框

### 6.10 「冇輸出內容」報告

每個檔案喺 `processing_log.txt` 同 GUI 列出：

- 圖片、圖表、SmartArt、內嵌物件嘅數量
- 唔輸出嘅隱藏內容（隱藏文字段數、隱藏投影片頁數、隱藏工作表名稱（脫敏後））
- 已刪修訂段數；冇快取值嘅公式格數；唔支援而退回 decimal 嘅編號格式數
- PDF 掃描頁／亂碼頁頁碼
- 資料驗證清單、樞紐分析表等 Excel 物件數量（做得平嘅先計）

目的係令用戶知道 AI 睇唔到乜，唔係出錯。

### 6.11 CLI 同 GUI

- `dm mask` 預設 AI 版本；新開關：`--keep-format`、`--include-hidden`、
  `--no-comments`、`--mask-dates`、`--pdf-password`、`--ocr`（第四期）、
  `--ocr-images`（第四期，預設關）
- `SUPPORTED_SUFFIXES` 加 `.pdf`（第二期）、`.doc/.xls/.ppt`（第五期）
- GUI：脫敏頁顯示「冇輸出內容」報告同 AI 說明複製框；還原頁加貼文字框
- README 改寫：預設流程變咗，舊內容（原格式模式）移去附錄

### 6.12 安裝

- `requirements-light.txt` 加 `pdfplumber`（第二期）
- 英文模型 wheel 加入 bootstrap 同離線安裝說明（第三期）
- 新 `requirements-ocr.txt`（第四期）：OCR 引擎。**模型要隨 wheel 附帶或者預先
  下載到本地**，執行時唔可以去網上攞（例如 `rapidocr_onnxruntime` 1.x 嘅 wheel
  自帶模型，但新版 `rapidocr` 會喺第一次用時下載，要避開或者預先處理）
- `dm selfcheck` 檢查新依賴同模型都喺本地

---

## 7. 分期同驗收

每期完成都要：現有測試全過、新功能有測試、`dm selfcheck` 正常、README 更新。

### 第一期：AI 版本核心

docx → md、pptx → md、xlsx → 乾淨 xlsx、檔名脫敏、AI 版本後掃驗證、
「冇輸出內容」報告、還原貼文字、AI 說明、CLI／GUI 預設切換、`--keep-format`。

驗收：

- 用 `tests/make_rich_docx.py` 嘅豐富 docx（頁眉頁腳、註腳、批註、文字框、
  修訂、巢狀表格）出嘅 md：字典詞零殘留；已刪修訂文字唔出現；批註作者係代號
- 多層編號同中文編號 fixture（「第一條」「1.1」「(a)」「甲」）輸出同 Word 顯示一致
- 帶圖片、圖表、內嵌 Excel 嘅 docx：輸出冇任何相關內容，報告數量正確
- xlsx fixture（隱藏工作表、樞紐分析、資料驗證、數字電話、公式字串）：輸出 zip
  只有預期 part；數字電話被遮；金額冇被遮
- 檔名含字典詞嘅輸入，輸出檔名唔含原詞
- 還原：`PERSON\_001`、`**PERSON_001**`、`Person_001` 都還原到
- 端到端：`demo/generate_demo.py` 生成嘅 docx / xlsx / pptx 經 AI 版本輸出後，
  ground truth 入面所有實體原文都唔出現喺輸出（現有 benchmark 係量偵測層，
  第一期冇改偵測層，所以數字應該唔變）
- 效能：light profile 下，50 頁合同或者 5,000 個文字儲存格嘅 workbook，
  普通手提電腦一分鐘內完成（builder 可以用批次 NER、相同文字快取等方法）

### 第二期：PDF（電子版）

驗收：

- 程式生成嘅中英 PDF fixture（含表格、頁眉頁腳、註解）抽字同脫敏後零殘留
- 掃描頁同亂碼頁被正確識別並報告
- 有開啟密碼嘅 PDF 報錯清楚

### 第三期：偵測加強

英文 NER、規則式後備、日期預設唔遮、benchmark 擴充。

驗收：

- benchmark 加英文同簡中 fixture，同埋最少一份中文合同、一份英文合同
- E 組（字典過期）召回率由 96.7% 提升（目標 100%，最少唔可以跌）
- 字元精確率唔低過 90%
- 英文 segment 上公司字典仍然生效（測試陷阱 6.6.1）

### 第四期：OCR

掃描 PDF 頁 OCR、`--ocr-images`、OCR 文字模糊比對。

驗收：

- 程式生成嘅掃描 PDF fixture（繁中、簡中、英文）OCR 後字典詞零殘留，
  包括故意令一個字讀錯嘅情況
- selfcheck 確認 OCR 模型喺本地；斷網環境下可以跑

### 第五期：舊格式

驗收：有 LibreOffice 時 .doc/.xls/.ppt 正常處理，暫存檔刪除；冇時報錯清楚。

---

## 8. 測試同 benchmark

- 每個抽取器單元測試；fixture 由程式生成（沿用 `demo/generate_demo.py` 同
  `tests/make_rich_docx.py` 嘅做法，位置已知所以可以自動計分）
- PDF fixture 可以用 reportlab（BSD，只做開發依賴）生成；掃描 fixture 用 Pillow
  將文字畫成圖再放入 PDF。中文字型由 builder 決定
- benchmark 加：AI 版本輸出模式、英文、簡中、合同類文件
- 所有 fixture 必須係虛構資料

---

## 9. 已知風險

| 風險 | 緩解 |
|---|---|
| 抽取漏咗內容，AI 分析唔完整 | 唔會外洩；「冇輸出內容」報告；編號同表格有專門測試 |
| 字典以外嘅實體仍然可能漏網（NER 同規則都有上限） | 規則式後備；覆核清單；README 強調送出前要人手過目 |
| 代號旁邊嘅上下文令人估到身份（例如「VENDOR_003，深圳五金」） | 冇辦法根治，README 已有說明，維持 |
| OCR 讀錯字令字典配唔中 | 模糊比對；OCR 頁全部入覆核清單 |
| pdfminer 對部分中文字型抽字失敗 | 亂碼判斷 → 佔位或者 OCR |
| 新依賴喺 Windows／Python 3.13 冇 wheel | 每期開工前先驗證；做唔到就收窄該 profile 支援範圍並講明 |
| 用戶以為脫敏後內容可以隨便上載 | 非目標已講明；README 加一句：商業資料仍然喺度 |

---

## 10. 留俾 builder 決定

- 模組點分、文件模型嘅具體類別
- Markdown 細節：巢狀表格點攤平、文字框位置、頁眉頁腳去重判斷
- pptx 閱讀次序嘅排序方法；SmartArt 搵投影片嘅方法
- PDF 段落重組同頁眉頁腳判斷嘅具體演算法
- xlsx 數字欄敏感判斷嘅具體方法（要滿足 6.3 嘅兩條測試）
- 規則式後備嘅 regex 同分數（以 benchmark 調）
- 還原時 `PERSON-001`、`Person 001` 等變體收唔收
- 掃描頁、亂碼頁嘅具體門檻

---

## 11. 設計者代做嘅決定（請用戶睇一睇）

用戶定咗：本機、唔用 LLM、揀 B。以下係設計者嘅判斷，用戶可以推翻：

1. 喺現有 repo 改，唔開新 repo；原格式模式保留但凍結
2. 隱藏內容（隱藏文字、隱藏投影片、隱藏工作表）預設唔輸出；隱藏行／列照輸出
3. 批註同 Excel 註解預設輸出（脫敏後）；已刪修訂一律唔輸出
4. **日期改為預設唔遮**（而家係遮嘅）
5. Excel 輸出只有數值，唔包括公式
6. PDF 用 pdfplumber + pypdfium2，唔用 PyMuPDF（AGPL）
7. OCR 放第四期，要另外安裝；圖片 OCR 預設關
8. 輸出檔名同資料夾名都脫敏
9. 分期次序：核心 → PDF → 偵測加強 → OCR → 舊格式
