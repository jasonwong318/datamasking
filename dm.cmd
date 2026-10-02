@echo off
REM 日常指令簡寫，免得每次打 .venv\Scripts\python.exe -m dm
REM
REM     .\dm.cmd mask --input 底稿.docx --project 2026Q1審計
REM     .\dm.cmd restore --input AI輸出.docx --project 2026Q1審計
REM     .\dm.cmd selfcheck
REM
REM 喺 cmd.exe 入面可以直接打 `dm mask ...`（PATHEXT 會補 .cmd，
REM 唔會被同名嘅 dm\ 套件目錄遮蔽）。PowerShell 要打 `.\dm.cmd`。
REM
REM %~dp0 = 呢個 .cmd 所在嘅目錄，所以喺邊個子目錄叫都得。
setlocal
set "VENV_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [dm] 搵唔到 "%VENV_PY%"
    echo [dm] 請先執行：.\bootstrap.ps1
    exit /b 1
)
"%VENV_PY%" -m dm %*
