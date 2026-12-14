<#
.SYNOPSIS
    脫敏工具安裝（Windows / PowerShell）。

.DESCRIPTION
    等同 bootstrap.sh 嘅 Windows 版本，另加幾個實測需要嘅守衛：

      * 檢查係咪喺 repo 根目錄執行（最常見嘅第一個錯）
      * 擋住 Python 3.14+：`spacy-pkuseg`（中文分詞器）未有 cp314 wheel，
        pip 會嘗試由原始碼編譯，公司電腦基本上一定失敗
      * 偵測既有 .venv 係咪用另一個 Python 版本建嘅 —— 直接 `python -m venv`
        覆蓋唔會清走 site-packages，會造成二進位版本混合（例如 cp314 嘅
        numpy 配 cp311 嘅 interpreter），錯誤訊息極難理解
      * 模型下載失敗時印出瀏覽器下載嘅替代步驟（公司 SSL 檢查常見）

.EXAMPLE
    .\bootstrap.ps1
    .\bootstrap.ps1 accurate
    .\bootstrap.ps1 -Clear            # 強制徹底重建 venv
#>
[CmdletBinding()]
param(
    # 注意：刻意唔用 -Profile 做參數名——$PROFILE 係 PowerShell 嘅
    # 自動變數（指向 profile script 路徑），用佢會遮蔽掉。
    [Parameter(Position = 0)]
    [ValidateSet('light', 'accurate')]
    [string]$Preset = 'light',

    [switch]$Clear,

    [string]$Venv = '.venv'
)

$ErrorActionPreference = 'Stop'

# 本工具驗證過嘅 Python 版本，由新到舊（偏好新版）
$SupportedVersions = @('3.13', '3.12', '3.11', '3.10', '3.9')

$ModelVersion = '3.8.0'
$ModelName = if ($Preset -eq 'accurate') { 'zh_core_web_trf' } else { 'zh_core_web_md' }
$ModelUrl = "https://github.com/explosion/spacy-models/releases/download/$ModelName-$ModelVersion/$ModelName-$ModelVersion-py3-none-any.whl"
$EnModelName = if ($Preset -eq 'accurate') { 'en_core_web_trf' } else { 'en_core_web_md' }
$EnModelUrl = "https://github.com/explosion/spacy-models/releases/download/$EnModelName-$ModelVersion/$EnModelName-$ModelVersion-py3-none-any.whl"

function Write-Step { param([string]$Text) Write-Host "`n$Text" -ForegroundColor Cyan }
function Write-Problem { param([string]$Text) Write-Host $Text -ForegroundColor Red }

Write-Host "=== 脫敏工具安裝（profile: $Preset）===" -ForegroundColor Green

# ---------------------------------------------------------------------------
# [1/5] 確認喺 repo 根目錄
# ---------------------------------------------------------------------------
Write-Step '[1/5] 檢查工作目錄'
if (-not (Test-Path "requirements-$Preset.txt")) {
    Write-Problem "搵唔到 requirements-$Preset.txt。"
    Write-Host ''
    Write-Host "你而家喺：$(Get-Location)"
    Write-Host '要喺 repo 根目錄執行呢個 script，例如：'
    Write-Host '    cd "$HOME\datamasking"' -ForegroundColor Yellow
    Write-Host '    .\bootstrap.ps1' -ForegroundColor Yellow
    exit 1
}
Write-Host "      OK  $(Get-Location)"

# ---------------------------------------------------------------------------
# [2/5] 揀一個支援嘅 Python
# ---------------------------------------------------------------------------
Write-Step '[2/5] 尋找支援嘅 Python 版本'

# Windows PowerShell 5.1 嘅陷阱：$ErrorActionPreference = 'Stop' 之下，用 2>&1、*>
# 重導向原生程式（py.exe、python.exe）嘅 stderr，每一行都會變成終止錯誤
# （NativeCommandError）。例如 `py -3.13 --version` 喺冇裝 3.13 嘅機會向 stderr
# 寫「No suitable Python runtime found」，成個 script 即刻停——根本未試到
# 已經裝咗嘅 3.12。所以探測一律交俾 cmd.exe 做重導向，PowerShell 只見到
# stdout 同 exit code。
function Get-PythonVersion {
    # 回傳 "3.12" 之類；指令唔存在、出錯或者唔係真 Python 就回傳 $null
    #（Microsoft Store 嘅 python 捷徑會印「Python was not found」，唔會誤認）
    param([string]$Command)
    $out = cmd /c "$Command --version 2>&1"
    if ($LASTEXITCODE -ne 0) { return $null }
    $m = [regex]::Match(($out -join ' '), 'Python\s+(\d+)\.(\d+)')
    if (-not $m.Success) { return $null }
    return "$($m.Groups[1].Value).$($m.Groups[2].Value)"
}

$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
$useLauncherVersion = $null
$usePathPython = $false
$pathVersion = $null

if ($pyLauncher) {
    foreach ($version in $SupportedVersions) {
        if ((Get-PythonVersion "py -$version") -eq $version) {
            $useLauncherVersion = $version
            break
        }
    }
}

if (-not $useLauncherVersion -and (Get-Command python -ErrorAction SilentlyContinue)) {
    # 退回 PATH 上嘅 python，但要驗證版本
    $pathVersion = Get-PythonVersion 'python'
    if ($pathVersion -and ($SupportedVersions -contains $pathVersion)) {
        $usePathPython = $true
    }
}

if (-not $useLauncherVersion -and -not $usePathPython) {
    Write-Problem '搵唔到支援嘅 Python（需要 3.9 – 3.13）。'
    Write-Host ''
    if ($pyLauncher) {
        Write-Host '你機上有嘅版本：'
        & py --list
        Write-Host ''
    }
    Write-Host 'Python 3.14 用唔到：中文分詞器 spacy-pkuseg 最新版只出到' -ForegroundColor Yellow
    Write-Host 'cp313 wheel，喺 3.14 上 pip 會嘗試由原始碼編譯，需要 C' -ForegroundColor Yellow
    Write-Host 'compiler，公司電腦基本上一定失敗。' -ForegroundColor Yellow
    Write-Host ''
    Write-Host '請由 https://www.python.org/downloads/ 安裝 Python 3.12，'
    Write-Host '安裝時記得 tick「Add python.exe to PATH」。可以同 3.14 並存。'
    exit 1
}

if ($usePathPython) {
    $targetVersion = $pathVersion
} else {
    $targetVersion = $useLauncherVersion
}
Write-Host "      OK  會用 Python $targetVersion"

# ---------------------------------------------------------------------------
# [3/5] 建立或驗證虛擬環境
# ---------------------------------------------------------------------------
Write-Step '[3/5] 虛擬環境'

$needCreate = $true

if ((Test-Path $Venv) -and -not $Clear.IsPresent) {
    $existingVersion = '（讀唔到）'
    $cfgPath = Join-Path $Venv 'pyvenv.cfg'
    if (Test-Path $cfgPath) {
        $match = Select-String -Path $cfgPath -Pattern '^version\s*=\s*(.+)$' |
                 Select-Object -First 1
        if ($match) {
            $value = $match.Matches[0].Groups[1].Value.Trim()
            $existingVersion = ($value.Split('.')[0, 1]) -join '.'
        }
    }
    if ($existingVersion -ne $targetVersion) {
        Write-Problem "既有 $Venv 係用 Python $existingVersion 建嘅，但今次要用 $targetVersion。"
        Write-Host ''
        Write-Host '重建而唔清走 site-packages 會造成二進位版本混合' -ForegroundColor Yellow
        Write-Host '（例如 cp314 嘅 numpy 配 cp311 嘅 interpreter），' -ForegroundColor Yellow
        Write-Host '錯誤訊息會極難理解。所以要徹底重建：' -ForegroundColor Yellow
        Write-Host ''
        Write-Host "    .\bootstrap.ps1 $Preset -Clear" -ForegroundColor Yellow
        exit 1
    }
    Write-Host "      OK  沿用現有 $Venv（Python $existingVersion）"
    $needCreate = $false
}

if ($needCreate) {
    if (Test-Path $Venv) {
        Write-Host "      刪除舊 $Venv …"
        Remove-Item -Recurse -Force $Venv
    }
    Write-Host "      建立 $Venv（Python $targetVersion）…"
    if ($usePathPython) {
        & python -m venv --clear $Venv
    } else {
        & py "-$useLauncherVersion" -m venv --clear $Venv
    }
    if ($LASTEXITCODE -ne 0) { Write-Problem '建立虛擬環境失敗'; exit 1 }
}

$venvPython = Join-Path $Venv 'Scripts\python.exe'
if (-not (Test-Path $venvPython)) {
    Write-Problem "搵唔到 $venvPython"
    exit 1
}

# ---------------------------------------------------------------------------
# [4/5] 安裝套件
# ---------------------------------------------------------------------------
Write-Step '[4/5] 安裝 Python 套件'
& $venvPython -m pip install --upgrade pip --quiet
& $venvPython -m pip install -r "requirements-$Preset.txt"
if ($LASTEXITCODE -ne 0) { Write-Problem '安裝套件失敗'; exit 1 }

# ---------------------------------------------------------------------------
# [5/5] 中文 NER 模型
# ---------------------------------------------------------------------------
Write-Step "[5/5] 安裝中文 NER 模型 $ModelName"
& $venvPython -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('$ModelName') else 1)"
if ($LASTEXITCODE -eq 0) {
    Write-Host '      已安裝，略過'
} else {
    Write-Host "      由 GitHub 下載（約 78MB，公司網絡慢嘅話要幾分鐘）…"
    & $venvPython -m pip install $ModelUrl
    if ($LASTEXITCODE -ne 0) {
        Write-Problem '模型下載失敗。'
        Write-Host ''
        Write-Host '公司電腦最常見嘅原因係 SSL 檢查（Zscaler / Netskope 之類）' -ForegroundColor Yellow
        Write-Host '令 pip 信唔過個證書。瀏覽器會信公司根證書，所以：' -ForegroundColor Yellow
        Write-Host ''
        Write-Host '  1. 用 Edge / Chrome 開呢條連結下載個 .whl：'
        Write-Host "     $ModelUrl" -ForegroundColor Cyan
        Write-Host ''
        Write-Host '  2. 由本機檔案安裝：'
        Write-Host "     $venvPython -m pip install ""`$HOME\Downloads\$ModelName-$ModelVersion-py3-none-any.whl""" -ForegroundColor Cyan
        Write-Host ''
        Write-Host '  3. 再跑自我檢查：'
        Write-Host "     $venvPython -m dm selfcheck" -ForegroundColor Cyan
        exit 1
    }
}

# 英文 NER 模型：可選。下載失敗唔停，只係英文人名／公司名靠規則同字典
Write-Host "      英文 NER 模型 $EnModelName（英文段落用；可選）"
& $venvPython -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('$EnModelName') else 1)"
if ($LASTEXITCODE -eq 0) {
    Write-Host '      已安裝，略過'
} else {
    & $venvPython -m pip install $EnModelUrl
    if ($LASTEXITCODE -ne 0) {
        Write-Host '      英文模型下載失敗（唔影響中文）。之後可以用瀏覽器下載再安裝：' -ForegroundColor Yellow
        Write-Host "     $EnModelUrl" -ForegroundColor Cyan
        Write-Host "     $venvPython -m pip install ""`$HOME\Downloads\$EnModelName-$ModelVersion-py3-none-any.whl""" -ForegroundColor Cyan
    }
}

# ---------------------------------------------------------------------------
Write-Step '自我檢查'
& $venvPython -m dm selfcheck

Write-Host ''
Write-Host '=== 安裝完成 ===' -ForegroundColor Green
Write-Host ''
Write-Host '試跑 demo（全部假資料）：'
Write-Host ''
Write-Host '    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8   # 免中文亂碼' -ForegroundColor Cyan
Write-Host "    $venvPython demo\generate_demo.py" -ForegroundColor Cyan
Write-Host '    $env:DM_VAULT_PASSWORD = "你的密碼"' -ForegroundColor Cyan
Write-Host "    $venvPython -m dm mask --input demo\fixtures --project DEMO" -ForegroundColor Cyan
Write-Host "    $venvPython -m dm restore --input output --project DEMO" -ForegroundColor Cyan
Write-Host ''
Write-Host '或者用 dm.cmd 簡寫：'
Write-Host '    .\dm mask --input demo\fixtures --project DEMO' -ForegroundColor Cyan
Write-Host ''
Write-Host 'vault\ 入面嘅 mapping table 係再識別嘅鑰匙，' -ForegroundColor Yellow
Write-Host '唔好同已脫敏文件一齊寄出，唔好上傳去任何雲端服務。' -ForegroundColor Yellow
