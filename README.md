# 內部審計敏感文件脫敏工具

將公司敏感文件（合同、審計底稿、訪談記錄、供應商盡調報告、關連交易文件）
交俾雲端 AI（Claude、Gemini 等）分析之前先做脫敏，分析完再一鍵還原。

**完全本地執行，零外連。** 底層用 Microsoft Presidio 做 PII 識別引擎，
上面加咗三層：中文 NER 強化、公司專屬字典、檔案格式讀寫外殼。

```
Word / PPT ──┐                ┌─► 底稿_masked.md     ─┐
Excel      ──┼──[脫敏（本機）]─┼─► 明細_masked.xlsx   ─┼─► 上載俾雲端 AI 分析
txt/md/csv ──┘                └─► AI使用說明.txt     ─┘          │
                  │                                              ▼
                  ▼                                      AI 回覆（有代號）
          vault/（代號對照表）  ──────────[還原]──────────►  還原做真名
          ★ 絕對唔好上雲
```

預設輸出係 **「AI 版本」**：Word／PowerPoint 變 Markdown、Excel 變一個淨係有值嘅
乾淨工作簿。輸出檔入面**只有工具明確抽出嚟並脫敏咗嘅文字**——圖片、圖表數據、
內嵌物件、隱藏內容、修訂已刪文字、檔案 metadata 一律唔帶過去
（詳見 [第 9 節](#9-ai-版本會輸出乜唔會輸出乜)）。

---

## 目錄

1. [呢個工具解決咩問題](#1-呢個工具解決咩問題)
2. [安裝](#2-安裝)
3. [快速開始](#3-快速開始)
4. [維護公司字典（最重要嗰part）](#4-維護公司字典最重要嗰part)
5. [調整信心分數門檻](#5-調整信心分數門檻)
6. [人手覆核閉環](#6-人手覆核閉環)
7. [還原](#7-還原)
8. [保安須知](#8-保安須知)
9. [AI 版本會輸出乜、唔會輸出乜](#9-ai-版本會輸出乜唔會輸出乜)
10. [已知陷阱同設計取捨](#10-已知陷阱同設計取捨)
11. [疑難排解](#11-疑難排解)
- [附錄：原格式模式（`--keep-format`）](#附錄原格式模式--keep-format)

---

## 1. 呢個工具解決咩問題

雲端 AI 對審計工作好有用，但你唔可以將寫住員工姓名、身份證號、供應商
名單、廠區代號嘅底稿直接上傳。呢個工具做四件事：

| 功能 | 說明 |
|---|---|
| **確定性替換** | 同一實體每次出現都對應同一代號（`EMPLOYEE_001`），**跨檔案、跨日期一致**，所以 AI 可以串連你分批餵佢嘅多份文件 |
| **對照表獨立儲存** | 代號↔真名嘅對照表寫入 `vault/`，同已脫敏文件分開，另有 AES-256 加密副本 |
| **可還原** | AI 分析完，將佢嘅輸出餵返入工具，代號自動變返真名 |
| **留低紀錄** | 每次執行生成 log：偵測統計、待覆核清單、殘留警告 |

### 核心設計原則：零漏報優先

**漏遮一個名 = 一宗資料外洩事故。過度遮蔽 = AI 準確度輕微下降。**
兩者代價完全唔對稱，所以成個工具嘅預設值都係偏向「寧枉毋縱」：

- 信心分數門檻預設 **0.35**（唔係業界慣用嘅 0.6）
- 低分實體**照遮**，但入待覆核清單（而唔係留返原文等你覆核）
- 脫敏完成後**重新讀返個輸出檔**獨立掃一次，揪到殘留就刪檔唔出
- AI 版本用**白名單**：輸出檔由零砌起，只放抽出嚟並脫敏咗嘅文字；
  抽唔到、處理唔到嘅嘢（圖片、圖表數據等）就唔輸出，並喺紀錄列明
- **輸出檔名同資料夾名都會脫敏**（「陳大文訪談.docx」→「EMPLOYEE_001訪談_masked.md」）

**脫敏移除嘅係身份資料。** 金額、條款內容、日期等商業內容仍然喺輸出入面
（AI 要靠呢啲先做到分析），上載之前要確認符合公司嘅資料政策。

---

## 2. 安裝

### 2.1 支援嘅 Python 版本：3.9 – 3.13

**唔支援 Python 3.14+。** 唔係保守——中文分詞器 `spacy-pkuseg`（`zh_core_web_md`
嘅硬依賴）最新版 1.0.1 只出到 `cp313` wheel。喺 3.14 上 pip 會嘗試由原始碼
編譯，需要 C compiler，公司電腦基本上一定失敗。

`bootstrap.sh` / `bootstrap.ps1` 會喺開始時就擋住唔支援嘅版本並講明原因。

### 2.2 一鍵安裝

**Windows（PowerShell）**

```powershell
cd "$HOME\datamasking"      # ★ 一定要喺 repo 根目錄執行
.\bootstrap.ps1              # light profile（約 100MB）
.\bootstrap.ps1 accurate     # accurate profile（約 2GB，含 torch）
.\bootstrap.ps1 -Clear       # 強制徹底重建 venv
```

`bootstrap.ps1` 會自動由 `py --list` 揀一個 3.9–3.13 嘅版本。

**Linux / macOS**

```bash
./bootstrap.sh              # light profile（約 100MB）
./bootstrap.sh accurate     # accurate profile（約 2GB，含 torch）

PYTHON=python3.12 ./bootstrap.sh    # 指定特定版本
```

### 2.3 Windows 同 Unix 嘅路徑差異

| | Linux / macOS | **Windows** |
|---|---|---|
| Python | `.venv/bin/python` | `.venv\Scripts\python.exe` |
| 設環境變數 | `DM_VAULT_PASSWORD='x' cmd` | `$env:DM_VAULT_PASSWORD = "x"`（另一行先行 cmd） |
| 路徑分隔 | `demo/fixtures` | `demo\fixtures` |
| 簡寫 | （直接用 `.venv/bin/python -m dm`） | `.\dm.cmd mask ...` |

Windows 用戶建議用 `dm.cmd` 簡寫：

```powershell
.\dm.cmd selfcheck
.\dm.cmd mask --input 底稿.docx --project 2026Q1審計
.\dm.cmd restore --input AI輸出.docx --project 2026Q1審計
```

> 喺 `cmd.exe` 入面可以直接打 `dm mask ...`（PATHEXT 會自動補 `.cmd`）。
> PowerShell 要打 `.\dm.cmd`，因為 repo 根目錄有個同名嘅 `dm\` 套件目錄。

**中文輸出亂碼**：喺 PowerShell 先打一次

```powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
```

### 2.4 兩個 profile 點揀

| | `light` | `accurate` |
|---|---|---|
| 模型 | `zh_core_web_md` | `zh_core_web_trf`（transformer） |
| 英文模型（可選） | `en_core_web_md`（下載約 34MB） | `en_core_web_trf` |
| 安裝體積 | 約 150MB | 約 2.5GB（需要 torch） |
| 載入時間 | 即時 | 約 6 秒 |
| **有齊公司字典時嘅召回率** | **100%** | **100%** |
| 字典未收錄嘅實體（NER-only） | 26.2% | **34.4%** |

**結論**：如果你嘅 `custom_recognizers.yaml` 維護得好，`light` 已經夠用。
如果你成日接觸新供應商／新同事（字典追唔切），`accurate` 對呢啲「未知
實體」嘅安全網好啲。詳細數據見 [`benchmark/COMPARISON_REPORT.md`](benchmark/COMPARISON_REPORT.md)。

切換 profile：改 `config/settings.yaml` 嘅 `profile:`，或者用 `--profile accurate`。

**英文模型**：段落有英文字就會用英文模型（中英夾雜就兩個都跑）。佢係可選嘅——
冇裝工具照用，只係英文人名／公司名靠內建規則同字典，執行時會出提示。
`bootstrap` 會自動安裝；舊版用戶手動補裝：

```bash
.venv/bin/python -m pip install https://github.com/explosion/spacy-models/releases/download/en_core_web_md-3.8.0/en_core_web_md-3.8.0-py3-none-any.whl
```

### 2.5 離線／受限網絡環境

工具本身執行時零外連，但**安裝**需要落載套件同模型。喺有網絡嘅機器上：

```bash
pip download -r requirements-light.txt -d wheels/
curl -LO https://github.com/explosion/spacy-models/releases/download/\
zh_core_web_md-3.8.0/zh_core_web_md-3.8.0-py3-none-any.whl
curl -LO https://github.com/explosion/spacy-models/releases/download/\
en_core_web_md-3.8.0/en_core_web_md-3.8.0-py3-none-any.whl
```

將 `wheels/` 同個 `.whl` 搬去離線機，然後：

```bash
pip install --no-index --find-links wheels/ -r requirements-light.txt
pip install zh_core_web_md-3.8.0-py3-none-any.whl
pip install en_core_web_md-3.8.0-py3-none-any.whl
```

### 2.6 確認安裝正確

```bash
.venv/bin/python -m dm selfcheck
```

應該見到離線加固正常、模型已安裝（英文模型 `light-en` 一行）、pyzipper 同 OpenCC 可用。

### 2.7 由舊版更新

1. 停咗介面（PowerShell 撳 `Ctrl+C`）
2. 下載新版 ZIP，將入面嘅檔案**覆蓋**落原本個資料夾。以下幾樣**唔好刪、唔好覆蓋**：
   - `vault\`（代號對照，刪咗就還原唔到）
   - `config\user_dictionary.yaml`（你喺「字典」分頁加嘅名）
   - `.venv\`（已安裝嘅套件同模型）
   - 如果你改過 `config\settings.yaml` 或 `config\custom_recognizers.yaml`，覆蓋前先備份，
     之後將你加嘅內容抄返入新檔（建議以後改用「字典」分頁，就唔使再抄）
3. 補裝新版需要嘅套件同英文模型（Windows）：

```bash
.\.venv\Scripts\python.exe -m pip install -r requirements-light.txt -r requirements-gui.txt
```

```bash
.\.venv\Scripts\python.exe -m pip install https://github.com/explosion/spacy-models/releases/download/en_core_web_md-3.8.0/en_core_web_md-3.8.0-py3-none-any.whl
```

   公司網絡擋 GitHub 下載嘅話，用瀏覽器開條網址下載個 `.whl`，再
   `pip install` 下載咗嘅檔案（同 2.5）。

4. 跑 `selfcheck`（2.6），再重新啟動介面

---

## 3. 快速開始

### 脫敏

```bash
# 單一檔案
python -m dm mask --input 底稿.docx --project 2026Q1審計

# 成個目錄（會遞迴搵所有支援格式）
python -m dm mask --input ./審計資料/ --project 2026Q1審計
```

輸出（例如輸入係 `陳大文訪談.docx` 同 `供應商明細.xlsx`）：

```
output/
  EMPLOYEE_001訪談_masked.md   # Word → Markdown（AI 版本）
  供應商明細_masked.xlsx       # Excel → 淨係有值嘅乾淨工作簿
  AI使用說明.txt               # ★ 貼落 AI 對話開頭（叫 AI 原樣保留代號）
  processing_log.txt           # 執行紀錄（含「AI 睇唔到嘅內容」清單）
  review_queue.xlsx            # 待人手覆核清單
vault/                         # ★ 已加入 .gitignore
  2026Q1審計.db            # 專案 vault
  mapping_table.xlsx       # 代號對照表
  mapping_table.zip        # AES-256 加密副本
```

上載俾 AI 嘅時候，將 `AI使用說明.txt` 嘅內容貼喺對話開頭，再上載 `_masked` 檔。
**唔好上載 `vault/` 入面任何嘢。**

### 還原

AI 回覆通常係一段文字。最方便係用 GUI「還原」分頁嘅「貼上 AI 回覆」框，
貼完㩒「還原文字」。

用 command line 就將 AI 回覆存做 `AI回覆.txt`（UTF-8），然後：

```bash
python -m dm restore --input AI回覆.txt --project 2026Q1審計
```

會喺同一個資料夾生成 `AI回覆_restored.txt`。Windows PowerShell 同 cmd 都用得。

> macOS／Linux／Git Bash 亦可以用 `restore --text … < AI回覆.txt > 還原後.md`；
> Windows PowerShell 唔支援 `<`，請用上面 `--input` 嗰個寫法。

AI 輸出係檔案（docx／xlsx／md 等）就用 `--input`：

```bash
python -m dm restore --input AI輸出.docx --project 2026Q1審計
```

### 查閱 vault

```bash
python -m dm review --project 2026Q1審計
python -m dm review --project 2026Q1審計 --entity-type VENDOR
```

### 常用選項

| 選項 | 用途 |
|---|---|
| `--project <名稱>` | **強烈建議指定**。同一專案跨檔案共用代號 |
| `--profile light\|accurate` | 臨時切換模型 |
| `--mask-floor 0.35` | 低過呢個分數當噪音 |
| `--confident 0.60` | 高過呢個唔使覆核 |
| `--low-score-policy mask\|hold\|abort` | 低分實體點處理 |
| `--mask-amounts` | 連金額都遮（預設**唔遮**，見下文） |
| `--mask-dates` | 連日期都遮（預設**唔遮**，見下文） |
| `--vault-password` | mapping table 加密密碼（或設 `DM_VAULT_PASSWORD` 環境變數） |
| `--no-verify` | 略過後掃驗證（**唔建議**） |
| `--keep-format` | 輸出原格式 docx／xlsx／pptx（**唔建議上載俾 AI**，見附錄） |
| `--include-hidden` | 連隱藏文字、隱藏投影片、隱藏工作表都輸出（照樣脫敏） |
| `--no-comments` | 唔輸出 Word 批註同 Excel 註解 |

### Exit code

| Code | 意思 |
|---|---|
| `0` | 成功 |
| `1` | 執行錯誤（檔案唔存在、設定錯），或者批次入面有檔案處理失敗（例如有密碼保護或已損壞，其他檔案照處理） |
| `2` | **控制失效** — 後掃驗證揪到殘留（輸出檔已刪除），或者 `abort` 政策觸發 |

批次腳本／CI 應該將 `2` 當成硬失敗。

### 本地 GUI（可選）

```bash
pip install -r requirements-gui.txt
streamlit run gui/app.py --server.address 127.0.0.1 --server.headless true
```

介面有四個分頁：**脫敏**（上載 → 處理 → 睇統計、覆核清單同「AI 睇唔到嘅內容」
→ 下載 → 複製「俾 AI 嘅使用說明」）、**還原**（貼上 AI 回覆即時還原，或者上載檔案）、
**Vault**（睇專案已記錄嘅實體）、**字典**（管理公司字典同「唔使遮」清單，見第 4 節）。
側欄可以揀「保留原格式」、「包括隱藏內容」、「輸出批註」。

`.streamlit/config.toml` 已經：關閉 Streamlit 預設嘅使用統計（否則瀏覽器會連去
`data.streamlit.io`）、固定只聽 `127.0.0.1`、隱藏「Deploy」按鈕。要喺 repo 根目錄
啟動先會讀到呢個設定。

**mapping table 刻意冇下載按鈕** —— 佢係再識別嘅鑰匙，唔應該可以喺瀏覽器
順手㩒一下就落咗去 Downloads 資料夾（然後好可能同已脫敏文件一齊寄出）。
介面只會顯示佢喺磁碟嘅路徑。

⚠ **唔好用 `--server.address 0.0.0.0`** — 咁樣會將個介面（連埋你上載緊嘅
敏感文件）開放俾同一網段嘅人。

---

## 4. 維護公司字典（最重要嗰part）

**建議用介面嘅「字典」分頁**：每行貼一個名、揀類型（例如 `VENDOR`、`EMPLOYEE`，
或者自己開 `BOSS`，代號就會係 `BOSS_001`），按「儲存字典」，下一次脫敏即時生效，
唔使重新啟動。同一頁可以管理「唔使遮」清單。

介面寫入 `config/user_dictionary.yaml`：

- **更新工具唔會覆蓋佢**（`custom_recognizers.yaml` 跟工具一齊發佈，會被覆蓋）
- **入面係真實名稱**，已經喺 `.gitignore` 排除；唔好上傳、唔好寄出
- 同一個詞如果 `custom_recognizers.yaml` 都有，以呢度嘅類型為準
- 儲存前會檢查：類型名要大楷英文；單一個字唔收（會遮晒所有同樣嘅字）；
  一個詞唔可以屬於兩個類型，亦唔可以同時喺「要遮」同「唔使遮」

`config/custom_recognizers.yaml` 仍然有效（入面係示範假資料同 regex 規則），
適合寫 regex 嘅進階用法，見 4.2。

### 4.1 點解呢個最重要

對比報告數據（61 個標註實體）：

| 配置 | 召回率 | 漏報 |
|---|---:|---:|
| Presidio 完全預設 | 24.6% | 44 |
| + 中文 NlpEngine | 26.2% | 35 |
| + 中文強化 | 41.0% | 30 |
| **+ 公司字典** | **100%** | **0** |

**由 41% 跳到 100% 全部係字典嘅功勞。** 因為字典處理嘅係模型永遠估唔到嘅嘢：

- **花名／簡稱** — 阿文、Ming哥、儀姐（訪談記錄成日用，NER 冇可能識）
- **廠區代號** — V1 / V2 / V8（純內部編碼）
- **公司格式識別碼** — 員工編號、合約編號、統一社會信用代碼
- **供應商簡稱** — 「順昌精密」係「順昌精密製造（深圳）有限公司」嘅簡稱

### 4.2 兩種寫法

**`term_lists`（精準名單）** — 直接加名，唔使識 regex：

```yaml
term_lists:
  - entity_type: VENDOR
    label: 供應商／客戶名單
    score: 1.0
    terms:
      - 鴻運電子有限公司
      - 鴻運電子          # 簡稱都要加
      - Prime Circuit Technology Ltd
```

**`patterns`（規則式）** — 配對有固定格式嘅嘢：

```yaml
patterns:
  - entity_type: EMPLOYEE_ID
    label: 員工編號
    context: [員工編號, 工號, staff no]     # 命中 context 會提升分數
    patterns:
      - name: staff_no
        regex: '(?<![A-Za-z0-9])(?:EMP|BVX|HR)[-_]?[0-9]{4,6}(?![A-Za-z0-9])'
        score: 0.85
```

### 4.2a 內建規則（唔使維護）

字典以外，工具有一組內建規則補 NER 嘅漏（`dm/engine/builtin_rules.py`）：

- **公司全名**：以「有限公司／股份有限公司／集團／事務所」或者「Ltd／Limited／
  Holdings／Inc／Corp／LLP／Co., Ltd」等後綴做錨點。中文名會喺「甲方／乙方／由／與／
  及」等字之後切開，所以「本協議由甲方星瀚科技有限公司」只會遮公司名；
  「本集團」「律師事務所」「the Company」「the Group」呢類泛稱唔會遮
- **有稱謂嘅人名**：「陳美玲女士」「黃志明先生」只遮名、留低稱謂；
  「Mr. Wong Chi Ming」「Ms. 陳美玲」「Dr Smith」同樣處理。
  「經理／律師／董事」唔當稱謂——「高級經理」「董事會」第一個字都係姓氏
- **銀行戶口**：3-6-3、3-3-6、3-3-1-6 等香港常見格式

規則遮到嘅會用 `ORGANIZATION_###`／`PERSON_###` 代號，同 NER 一致。
要關閉：`settings.yaml` 嘅 `policy.builtin_rules: false`。

### 4.3 寫 regex 嘅注意事項

`\b` 對中文**無效**（中文冇空格分隔，`\b` 喺兩個中文字之間唔成立）。
用 ASCII lookaround 代替：

```
(?<![A-Za-z0-9])V[0-9]{1,2}(?![A-Za-z0-9])
```

咁樣「V1廠區」會中，「V12」唔會被誤配成「V1」。

> `term_lists` 唔使你理呢啲——工具會自動生成邊界感知 regex，
> 而且會同時生成繁體同簡體兩個變體，所以你寫繁體就得。

### 4.4 字典係需要持續維護嘅控制

對比報告嘅 **E 組**特登模擬「字典過期」：將一間供應商同兩位同事（連埋
佢哋嘅簡稱花名）由字典移走。結果召回率由 100% 跌到 **96.7%**。

**意思**：

- 字典過期 = 控制失效。**建議每個審計項目開始前更新一次**供應商同人員名單
- 但 96.7% 呢個數字亦都話俾你知：NER 層真係做到安全網，所以
  **後掃驗證同待覆核清單唔可以慳**

### 4.5 金額脫敏預設關閉

`config/settings.yaml` 設 `mask_amounts: false`。

**理由**：你送文件去雲端 AI 通常就係想做分析性覆核。將所有銀碼變成
`AMOUNT_001` 會令個分析完全失效。真係需要遮先開：

```bash
python -m dm mask --input x.docx --project P --mask-amounts
```

### 4.6 日期脫敏預設關閉

`config/settings.yaml` 設 `mask_dates: false`。

**理由**：合同同底稿分析好依賴日期（生效日、付款時序），日期本身好少可以識別到人。
而且中文 NER 認日期好唔穩定——「30 日」「信用期」都會當成日期，開咗會將條款
同金額拆到亂晒。真係需要遮先開：

```bash
python -m dm mask --input x.docx --project P --mask-dates
```

GUI 側欄亦有「連日期都遮」。

---

## 5. 調整信心分數門檻

`config/settings.yaml` 嘅 `policy` section：

```yaml
policy:
  mask_floor: 0.35      # 低過呢個當噪音，唔遮
  confident: 0.60       # 高過呢個靜靜遮，唔入覆核清單
  low_score_policy: mask
```

三個區間：

```
score < 0.35          →  當噪音，唔遮
0.35 ≤ score < 0.60   →  照遮 + 入待覆核清單
score ≥ 0.60          →  靜靜遮
```

### 點解係 0.35 而唔係 0.6

實測：Presidio 對香港電話號碼 `+852 9123 4567` **只俾 0.40 分**。

如果照業界慣用嘅 0.6 門檻，**你所有電話號碼會漏晒**。而訪談記錄入面
最多嘅就係電話。

### `low_score_policy` 三個選擇

| 值 | 行為 | 適用情況 |
|---|---|---|
| `mask`（預設） | 照遮 + 入覆核清單 | 一般情況。漏報風險最低 |
| `hold` | **保留原文** + 入覆核清單 | ⚠ 未確認嘅實體會以原文外洩，唔建議 |
| `abort` | 一有低分項目就唔出檔 | 最高敏感度文件。逼你先人手覆核完先至可以繼續 |

---

## 6. 人手覆核閉環

每次脫敏後睇 `output/review_queue.xlsx`，兩類項目：

| 類型 | 意思 | 你應該做咩 |
|---|---|---|
| 低分偵測 | 分數喺 0.35–0.60 之間，已遮但唔肯定啱唔啱 | 確認係敏感 → 喺「字典」分頁加入（下次用高分精準配對）<br>確認唔敏感 → 喺「字典」分頁加入「唔使遮」 |
| 殘留警告 | 後掃驗證發現輸出檔仲有可疑嘢 | 檢查係咪漏咗脫敏 |

### `never_mask` 係你嘅釋放閥

中文 NER 會將好多以姓氏字開頭嘅普通名詞當成人名：

- 「程式碼」→ PERSON **0.85 分**（因為「程」係常見姓氏）
- 「聯絡」「電話」→ PERSON（繁體文本下）

0.85 高過 `confident` 門檻，所以會**直接遮蔽而唔會入覆核清單**。
見到呢類詞就喺「字典」分頁加入「唔使遮」（`settings.yaml` 嘅 `never_mask` 已預載一批常見詞）。

⚠ 加落去嘅詞會**永遠唔遮**，所以唔好加可能同時係人名嘅字。

---

## 7. 還原

```bash
python -m dm restore --input AI輸出.docx --project 2026Q1審計
```

工具會揪出所有 `TYPE_NNN` 格式嘅代號換返做真名。幾個特性：

- **大小寫不敏感** — 雲端 AI 有時會將 `PERSON_001` 寫成 `Person_001`
- **認得 Markdown 轉義** — AI 回覆成日將 `PERSON_001` 寫成 `PERSON\_001`，照樣還原
- **未知代號會報告** — AI 幻覺出嚟嘅代號（vault 冇記錄）會原封不動保留，
  並喺輸出列出嚟俾你睇
- **支援貼文字同全部格式** — `restore --text`（或 GUI 貼文字框）、
  docx / xlsx / csv / txt / md / pptx

### ⚠ 已知行為：多種寫法會合併

工具會將正規化後相同嘅字串視為同一實體：

| 原文兩種寫法 | 正規化後 | 結果 |
|---|---|---|
| `91234567` / `9123 4567` | 相同 | 共用一個代號 |
| `陳大文` / `陈大文` | 相同 | 共用一個代號 |
| `ABC Ltd` / `abc ltd` | 相同 | 共用一個代號 |

**還原時會統一寫成第一次見到嗰個寫法。** 呢個係刻意設計（令雲端 AI
見到一致嘅代號，可以串連），但代表**還原唔係逐字還原原文**。

每次執行嘅 `processing_log.txt` 會列出邊啲實體發生咗合併。
如果你需要區分呢啲寫法，改 `dm/engine/zh_normalize.py` 嘅 `normalize_key()`。

---

## 8. 保安須知

### 8.1 vault/ 係再識別嘅鑰匙

`vault/` 入面嘅 mapping table 令任何人可以將已脫敏文件還原做原文。
**保護級別等同原始文件。**

- ❌ 唔好同已脫敏文件放同一個資料夾／同一封電郵
- ❌ 唔好上傳去任何雲端 AI、雲端硬碟或者外部系統
- ✅ 存放喺加密磁碟 + 權限管理嘅位置
- ✅ 專案完結後按公司資料保留政策一併銷毀

`.gitignore` 已經排除 `vault/` 同 `output/`。

### 8.2 Excel 嘅「保護活頁簿」唔係加密

`openpyxl` 嘅 workbook / worksheet protection 淨係喺 XML 入面寫一個 flag
叫 Excel 「唔好俾人改」。**任何人將個 .xlsx 解壓、改個 XML、再壓返就乜都睇到。**
唔可以當 control。

本工具用 `pyzipper` 出一個**真 AES-256 加密**嘅 `mapping_table.zip`：

```bash
export DM_VAULT_PASSWORD='你的強密碼'
python -m dm mask --input x.docx --project P
```

### 8.3 零外連

工具執行時唔會連任何外部服務。`dm/offline.py` 特別堵咗兩個隱性外連：

- Presidio 嘅 `EmailRecognizer` 會經 `tldextract` 去 publicsuffix.org 落載
  public suffix list → 已改為只用套件自帶 snapshot
- transformer 模型可能去撞 HuggingFace Hub → 已強制 `HF_HUB_OFFLINE=1`
- Streamlit 介面預設由瀏覽器傳使用統計去 `data.streamlit.io` → 已喺
  `.streamlit/config.toml` 關閉（要喺 repo 根目錄啟動）

驗證：`python -m dm selfcheck`

### 8.4 代號旁邊嘅未遮內容仍可能令人估到

例如 `VENDOR_003` 隔離寫住「深圳」「五金」而呢啲字冇遮，熟悉業務嘅人
仍然估得返。後掃驗證嘅殘留警告會提示部分呢類情況（例如全名遮咗但
簡稱漏網），但**冇辦法根治**——脫敏文件仍然需要人手過目。

---

## 9. AI 版本會輸出乜、唔會輸出乜

原則：**打開檔案時正常睇唔到嘅嘢，預設唔輸出；工具處理唔到嘅嘢，唔輸出。**
每個檔案有乜冇輸出，會列喺 `processing_log.txt` 嘅「冇輸出俾 AI 嘅內容（AI 睇唔到）」
同 GUI 嘅「AI 睇唔到嘅內容」表——如果分析需要嗰啲內容（例如某張圖），
要自己另外處理。

### Word（.docx → .md）

| 內容 | AI 版本 |
|---|---|
| 正文段落、標題 | ✅ 照文件次序；標題變 `#` |
| 自動編號（第一條、1.1、(a)、甲、） | ✅ 按 Word 顯示嘅樣輸出，AI 可以引用條款號 |
| 表格（包括合併儲存格、巢狀表格） | ✅ Markdown 表格；合併格內容只寫一次 |
| 文字框 | ✅ `> [文字框]：…` |
| 頁眉／頁腳 | ✅ 文末「頁眉／頁腳」一節（相同內容只出一次） |
| 註腳／尾註 | ✅ `[^1]` 加文末定義 |
| 批註 | ✅ `[批註1]` 加文末列出；**批註人名一定遮**（`--no-comments` 可剔走） |
| 修訂 | 以「接受全部修訂」嘅樣輸出；已刪除文字 ❌ |
| 欄位 | ✅ 欄位結果；欄位指令（MERGEFIELD 等）❌ |
| 超連結 | ✅ 顯示文字；網址 ❌ |
| 隱藏文字 | ❌（`--include-hidden` 可輸出） |
| 圖片、圖表、SmartArt、內嵌物件 | ❌ 變做 `[圖片 1 已移除]` 呢類佔位字；圖片 alt text 都唔輸出 |
| 作者、公司等檔案資料（metadata） | ❌ |

### PowerPoint（.pptx → .md）

| 內容 | AI 版本 |
|---|---|
| 每張投影片 | ✅ `## 第 N 頁：標題`；頁碼同原檔一致（隱藏頁唔會令頁碼移位） |
| 文字方塊、群組圖形 | ✅ 按位置由上至下、由左至右 |
| 表格 | ✅ Markdown 表格 |
| SmartArt | ✅ 文字變項目清單 |
| 講者備註 | ✅ `> 講者備註：…`，放喺該頁最尾 |
| 圖表 | 標題 ✅；數據（類別、系列、數值）❌ |
| 圖片、內嵌物件、影音 | ❌ 佔位字／計數 |
| 隱藏投影片 | ❌（`--include-hidden` 可輸出） |
| PPT 批註 | ❌ 計數 |
| 母片／版面配置嘅範本文字 | ❌ |

### Excel（.xlsx／.xlsm → 乾淨 .xlsx）

| 內容 | AI 版本 |
|---|---|
| 儲存格值 | ✅ 文字脫敏；數字、日期、布林照搬 |
| 公式 | 只輸出計算結果；冇計算結果（檔案唔係由 Excel 儲存）→ 留空並列入紀錄 |
| 工作表名稱 | ✅ 脫敏 |
| 合併範圍、欄寬、數字格式 | ✅（日期仍然係日期）；數字格式入面藏咗字（例如 `0 \陳\大\文`）就改用一般格式，處理紀錄會計數 |
| 以數字儲存嘅電話／身份證／帳號／工號 | ✅ 數字上面最近嘅表頭（頭 30 行內）有「電話、Tel、手機、聯絡方式、微信、WhatsApp、身份證、帳號、Account、工號」等字眼嘅欄會偵測同遮；**金額欄唔郁** |
| 儲存格註解 | ✅ 脫敏，作者留空（`--no-comments` 可剔走） |
| 隱藏行／列 | ✅ 照輸出，保持位置方便對返原檔，紀錄列明 |
| 隱藏工作表 | ❌（`--include-hidden` 可輸出） |
| 超連結、頁首頁尾、defined names、資料驗證清單（下拉選單）、條件格式、樞紐分析表、圖表、圖片、文字方塊／圖形（處理紀錄會數有字嘅方塊有幾多個） | ❌ |
| 巨集（.xlsm） | ❌ 一律輸出 .xlsx |

### csv／txt／md

全文脫敏，輸出同一格式。

#### Markdown code block

Code block 同 inline code 內嘅內容有保護，但界線係咁劃：

| | 保護區內 |
|---|---|
| **精準名單**（`term_lists`） | **照遮** — 真名寫喺 ``` 入面一樣會送去雲端 AI |
| **regex 規則** | 放過 — `site_code = "V1"` 係程式識別碼，遮咗會搞爛你嘅範例 |
| **NER 猜測** | 放過 |

---

## 10. 已知陷阱同設計取捨

呢啲係實作過程實測揪到嘅問題。列出嚟等你日後改動時唔好踩返落去。

### 10.1 Presidio 原生 `deny_list` 對中文完全失效

`PatternRecognizer(deny_list=[...])` 生成嘅 regex 係：

```
(?:^|(?<=\W))(詞1|詞2)(?:(?=\W)|$)
```

要求詞語**前後必須係非文字字元**。呢個假設喺英文成立（有空格），
但中文冇分隔符：「由陳大文主任」入面「由」同「主」都係 `\w`，
所以**零命中**。連 ASCII 嘅「V1廠區」都中唔到（因為「廠」係 `\w`）。

→ 本工具唔用 `deny_list=`，改為自己生成邊界感知 regex
（`dm/engine/recognizers.py` 嘅 `build_term_regex()`）。

### 10.2 繁體直接跑 NER 會漏人名

spaCy 所有 `zh_core_web_*` 都係用**簡體** OntoNotes 訓練。實測：

| 輸入 | `zh_core_web_md` | `zh_core_web_trf` |
|---|---|---|
| 繁體「本次審計由陳大文主任負責」 | **漏咗「陳大文」**，仲誤將「聯絡」「電話」當 PERSON | **錯切成「陳」+「大文」兩個實體** |
| 簡體「本次审计由陈大文主任负责」 | ✓ 正確 | ✓ 正確 |

→ 工具用 OpenCC `t2s` 轉簡體先跑 NER，offset 直接套返繁體原文
（t2s 逐字 1:1，實測 107 字轉換後仍然 107 字）。

### 10.3 Presidio 電話區碼唔包香港同中國

`PhoneRecognizer.DEFAULT_SUPPORTED_REGIONS = ("US","GB","DE","FR","IL","IN","CA","BR")`

實測漏報：`91234567`、`(852) 2345 6789`、`13812345678` — 全部揪唔到。
而訪談記錄入面絕大部分電話都係咁寫。

→ 工具換走預設 recognizer，改用 HK/CN/MO/TW 區碼，另加 regex 做第二重保險。

### 10.4 Presidio 執行時會偷偷外連

`EmailRecognizer` 用 `tldextract` 驗證域名，而 `tldextract` 預設會去
publicsuffix.org **落載**最新清單。違反「零外連」要求。

→ `dm/offline.py` 強制只用套件自帶 snapshot。

### 10.5 相鄰代號會靜靜還原唔到

兩個實體喺原文相鄰，脫敏後代號會貼住：`PERSON_001VENDOR_002`。
如果還原嘅 regex 用 `(?<![A-Za-z0-9])` 做前導守衛，第二個代號前面係
數字 `1`，就會配對唔到而**靜靜地還原唔到**——生產環境極難發現。

→ 改用 `(?<![A-Za-z])`，照樣擋到 `MYPERSON_001` 但容許代號相鄰。

### 10.6 重疊消解唔可以「自訂永遠贏」

實測：信用卡號 `4111 1111 1111 1111` 被內建 `CreditCardRecognizer` 揪到
全串 19 個字元（1.0 分，有 Luhn 校驗），同時被自訂香港電話 regex 揪到
頭 9 個字元（0.5 分）。

如果「自訂永遠贏 NER」係絕對規則，就會揀咗電話嗰個，**卡號尾十個字元
直接洩漏**。

→ 重疊消解改為**長度行先**（遮得多嗰個先係安全嗰個），長度相同先輪到
tier 決定。

### 10.7 docx 人名藏喺 XML 屬性

批註嘅 `w:author`／`w:initials`、修訂記錄嘅 `w:ins`／`w:del` 作者屬性
都會原原本本寫住真名。只掃 `w:t` 文字節點嘅話，文件內容遮到乾乾淨淨，
但 XML 屬性仍然大字寫住個名。

→ 工具將呢啲屬性當成普通 `TextSegment` 處理，一樣過 vault 遮蔽。

### 10.8 中文 NER 常見詞誤判

- 「程式碼」→ PERSON 0.85 分（「程」係姓氏）
- 「張單係」→ PERSON（「張」係姓氏；呢個仲會**搞亂原文語意**，令收到
  文件嘅 AI 讀唔明）

→ 兩重處理：中文虛詞過濾（真實姓名唔會含「係」「嘅」「話」等字）+
`never_mask` allow list。

⚠ 過濾表**只可以放永遠唔會喺名入面出現嘅字**。曾經放咗「有」「曾」「會」「可」
「和」「所」等單字，結果「XX科技有限公司」（有）、「曾志偉」（曾）、「香港總商會」
（會）全部被當成切錯詞掉咗——公司全名漏遮、淨係遮到入面嘅地名。

英文方面：中文模型會將英文句子當人名（「The first instalment of HKD 384,000」→
PERSON，連金額一齊遮）。純英文嘅結果如果有細楷字（of／and 等連接詞除外）、
人名有數字、或者包含貨幣代碼（HKD／USD），都當切錯詞。

---

## 11. 疑難排解

### 模型載入失敗

```
RuntimeError: 載入唔到 spaCy 模型 'zh_core_web_md'
```

跑 `./bootstrap.sh`，或者手動：

```bash
pip install https://github.com/explosion/spacy-models/releases/download/\
zh_core_web_md-3.8.0/zh_core_web_md-3.8.0-py3-none-any.whl
```

### Exit code 2：後掃驗證揪到殘留

```
❌ 底稿.docx — 後掃驗證揪到 1 處殘留，輸出檔已刪除：
     '黃美儀' @ docx:footnotes.p[1] — …本項目由黃美儀覆核…
```

**呢個係控制正常運作，唔係 bug。** 代表有個位置脫敏流程冇覆蓋到。
輸出檔已經刪咗，唔會俾人誤用。

處理：睇個 locator 知道係邊個位置，然後：
- 如果係新格式位置 → 要擴充對應嘅 handler
- 如果係字典覆蓋缺口 → 將個詞加入 `custom_recognizers.yaml` 再跑過

### Exit code 2：`abort` 政策觸發

你設咗 `low_score_policy: abort`，代表有低信心項目未經人手覆核。
睇 `output/review_queue.xlsx` 逐項確認，然後加入字典或者 `never_mask`，
再跑過。

### `No such file or directory: 'requirements-light.txt'`

你唔喺 repo 根目錄。先 `cd` 入去：

```powershell
cd "$HOME\datamasking"
Get-ChildItem requirements-light.txt    # 確認入對
```

### `Importing the numpy C-extensions failed` / `cp314-win_amd64.pyd` 不兼容

venv 混合咗兩個 Python 版本嘅二進位套件。成因：`python -m venv` 對住一個
**已存在**嘅目錄唔會清走 `site-packages`，只換 interpreter，所以舊版本編譯
嘅套件會留低。

```powershell
Remove-Item -Recurse -Force .venv
.\bootstrap.ps1                  # 會自動用 --clear 重建
```

驗證乾淨：

```powershell
Get-ChildItem .venv\Lib\site-packages -Recurse -Filter "*cp314*" | Measure-Object
# Count 要係 0
```

`bootstrap.sh` / `bootstrap.ps1` 現在會讀 `.venv/pyvenv.cfg` 驗證版本，
唔符合就直接報錯而唔會靜靜沿用。

### 模型下載失敗（SSL / proxy）

公司電腦常有 SSL 檢查（Zscaler / Netskope 之類），pip 信唔過個證書。
瀏覽器會信公司根證書，所以改用瀏覽器下載：

1. 開呢條連結下載約 78MB 嘅 `.whl`：

```
https://github.com/explosion/spacy-models/releases/download/zh_core_web_md-3.8.0/zh_core_web_md-3.8.0-py3-none-any.whl
```

2. 由本機安裝：

```powershell
.venv\Scripts\python.exe -m pip install "$HOME\Downloads\zh_core_web_md-3.8.0-py3-none-any.whl"
```

### 繁體文件準確率好差

檢查 OpenCC 有冇裝：

```bash
python -m dm selfcheck    # 應該見到「OpenCC : ✓ 已安裝」
```

冇裝嘅話繁簡正規化會靜靜地退化成 no-op，準確率會明顯跌。

### 太多誤報

1. 睇 `output/review_queue.xlsx` 揾出重複出現嘅誤報詞
2. 加入 `config/settings.yaml` 嘅 `never_mask`
3. 如果係某條自訂 regex 太貪婪，調低佢個 `score` 或者收緊個 pattern

### 太多漏報

1. 揾出漏咗嘅實體類型
2. 加入 `config/custom_recognizers.yaml`（精準名單用 `term_lists`）
3. 考慮切換 `--profile accurate`
4. 如果係整類嘢漏晒，可能要調低 `mask_floor`

---

## 附錄：原格式模式（`--keep-format`）

> ⚠ 原格式模式唔會處理圖片、內嵌物件、圖表數據、樞紐分析快取、批註人名清單（people.xml）、以數字儲存嘅電話號碼。唔建議將呢個輸出上載俾 AI；請改用預設嘅 AI 版本。

原格式模式喺原本嘅 docx／xlsx／pptx 入面就地替換文字，格式完全不變，
適合要將文件交返俾人（而唔係俾 AI）睇嘅情況。

| 格式 | 已涵蓋位置 |
|---|---|
| **.docx** | 正文段落、巢狀表格、**頁眉／頁腳**、註腳／尾註、**批註（內容 + `w:author`／`w:initials` 屬性）**、文字框、超連結顯示文字、**修訂記錄已刪文字（`w:delText`）**、`core.xml` 作者／標題、`app.xml` Company／Manager |
| **.xlsx** | 儲存格值、**工作表名稱**、儲存格註解、defined names、頁首頁尾、超連結、活頁簿屬性 |
| **.pptx** | 文字方塊、表格、**講者備註**、**群組圖形（遞迴）**、圖表標題、**SmartArt**（直接改 `ppt/diagrams/*.xml`）、母片／版面配置嘅公司自訂圖形 |
| **.csv** | 所有欄位（保留原有分隔符同引號風格） |
| **.txt / .md** | 全文；md 嘅 code block 同 inline code 有特別處理（見第 9 節） |

### 格式保留

docx 同 pptx 用 **run 級剪接**：文字喺檔案入面散落喺多個 run（格式邊界會
喺中文詞中間任意切開，一個三字人名成日拆成三個 run），工具建立字元
offset 對照表逐個 run 精準替換，每個 run 嘅格式屬性原封不動。

實測：「陳大文」拆散喺粗體／斜體／紅色三個 run，替換後三個 run 嘅格式
全部保留。

### xlsx 公式儲存格：只讀不改

改動公式會直接爆咗條公式（`=VLOOKUP(A1,供應商!B:C,2,0)` 入面嘅工作表名
一改，公式即刻 `#REF!`）。所以公式 cell **唔會被替換**，但會喺 log 列出
警告等你自己決定點處理。

---

## 專案結構

```
dm/
  offline.py            離線加固（必須喺 import presidio 之前呼叫）
  config.py             設定檔載入
  cli.py                命令列介面
  pipeline.py           脫敏／還原主流程
  verify.py             後掃驗證
  reporting.py          log + 覆核清單
  engine/
    zh_normalize.py     繁簡正規化 + offset 對齊
    recognizers.py      自訂 recognizer（邊界感知 regex）
    nlp.py              Presidio NlpEngine 建構
    analyzer.py         偵測層（重疊消解 + 門檻分流）
    operator.py         deterministic 替換 operator
  vault/
    store.py            SQLite vault
    export.py           mapping table 匯出 + AES-256 加密
  naming.py             輸出檔名／資料夾名脫敏
  ai_brief.py           俾 AI 嘅使用說明（AI使用說明.txt）
  export/               AI 版本（白名單輸出）
    model.py            文件模型（Block／Field）+「冇輸出」標籤
    markdown.py         Markdown 渲染
    numbering.py        Word 自動編號還原
    docx_extract.py     docx → Markdown
    pptx_extract.py     pptx → Markdown
    xlsx_export.py      xlsx → 乾淨 xlsx
    handlers.py         接駁 pipeline
  io/
    base.py             TextSegment 抽象（整個設計嘅樞紐）
    docx_io.py / xlsx_io.py / pptx_io.py / csv_io.py / text_io.py
                        原格式模式（--keep-format）同 csv／txt／md
config/
  settings.yaml             門檻、政策、allow list
  custom_recognizers.yaml   ★ 你日常維護嘅公司字典
bootstrap.sh / bootstrap.ps1  安裝（含 Python 版本同 venv 一致性守衛）
dm.cmd                   Windows 指令簡寫
demo/                   假資料生成 + ground truth
benchmark/              對比報告
tests/                  測試（含 test_packaging.py：守住交付物完整性）
```

### 跑測試

```bash
.venv/bin/python -m pytest tests/ -q
```

### 重新生成對比報告

```bash
.venv/bin/python demo/generate_demo.py
.venv/bin/python benchmark/run_benchmark.py light accurate
```

---

## 授權同免責

- 所有 demo 資料（`demo/seed_entities.yaml`、`demo/fixtures/`）**全部係虛構假資料**，
  唔涉及任何真實公司或人物。
- 呢個工具係**輔助控制**，唔係保證。脫敏後嘅文件喺送出之前
  **仍然需要人手過目**——尤其係代號旁邊未遮嘅上下文可能足以令人再識別。
