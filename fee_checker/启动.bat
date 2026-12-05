@echo off
cd /d "%~dp0"
title 群收款核对小工具

rem ============ 需要用到的常量 ============
set "PYVER=3.12.10"
set "PYNAME=python-%PYVER%-amd64.exe"
set "PYINST=%TEMP%\%PYNAME%"
set "MIRROR1=https://mirrors.huaweicloud.com/python/%PYVER%/%PYNAME%"
set "MIRROR2=https://registry.npmmirror.com/-/binary/python/%PYVER%/%PYNAME%"

rem ============ 1. 寻找本机已有的 Python ============
set "PYEXE="
for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python39\python.exe"
    "C:\Python312\python.exe"
    "C:\Python311\python.exe"
) do (
    if not defined PYEXE if exist %%P set "PYEXE=%%~P"
)
if not defined PYEXE (
    where py >nul 2>nul
    if not errorlevel 1 set "PYEXE=py"
)
if not defined PYEXE (
    where python >nul 2>nul
    if not errorlevel 1 set "PYEXE=python"
)

rem 剔除微软商店的"假 python"（点了会跳应用商店的那个）
if defined PYEXE (
    "%PYEXE%" -c "import sys" >nul 2>nul
    if errorlevel 1 set "PYEXE="
)

rem ============ 2. 没有 Python：自动下载官方安装包并静默安装 ============
if not defined PYEXE (
    echo.
    echo 本机没有 Python，正在自动安装（全程无需操作，仅此一次，约 1~3 分钟）...
    echo 下载 Python %PYVER% 安装包（约 25MB）...
    where curl >nul 2>nul && (
        curl -L --retry 2 -o "%PYINST%" "%MIRROR1%"
    ) || (
        powershell -NoProfile -Command "Invoke-WebRequest -Uri '%MIRROR1%' -OutFile '%PYINST%' -UseBasicParsing"
    )
    if not exist "%PYINST%" (
        echo 主源失败，换备用源重试...
        where curl >nul 2>nul && (
            curl -L --retry 2 -o "%PYINST%" "%MIRROR2%"
        ) || (
            powershell -NoProfile -Command "Invoke-WebRequest -Uri '%MIRROR2%' -OutFile '%PYINST%' -UseBasicParsing"
        )
    )
    if not exist "%PYINST%" (
        echo.
        echo [错误] 自动下载失败，请检查网络。也可手动安装 Python：
        echo        https://www.python.org/downloads/
        echo        （安装时勾选 Add Python to PATH，装完重新双击本程序）
        pause
        exit /b 1
    )
    echo 正在静默安装 Python（请稍等）...
    "%PYINST%" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0
    if errorlevel 1 (
        echo [错误] 安装失败（个别单位电脑会限制安装），请手动安装 Python 后重试。
        pause
        exit /b 1
    )
    set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    if not exist "%PYEXE%" set "PYEXE=py"
)

echo 使用 Python: %PYEXE%

rem ============ 3. 创建独立环境并安装依赖（仅首次需要） ============
if not exist .venv "%PYEXE%" -m venv .venv
call .venv\Scripts\activate.bat

python -c "import rapidocr_onnxruntime, PIL, openpyxl, rapidfuzz" >nul 2>nul
if errorlevel 1 (
    echo.
    echo 首次运行，正在安装识别引擎依赖（约 150MB，视网速 5~10 分钟，仅此一次）...
    python -m pip install -r requirements.txt -q -i https://pypi.tuna.tsinghua.edu.cn/simple
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请检查网络后重新双击。
        pause
        exit /b 1
    )
)

rem ============ 4. 启动 ============
python main.py
if errorlevel 1 pause
