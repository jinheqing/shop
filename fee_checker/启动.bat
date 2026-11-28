@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 群收款核对小工具

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.9 或更高版本，
    echo        安装时务必勾选 "Add Python to PATH"。
    echo        下载地址: https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist .venv (
    echo 首次运行，正在创建虚拟环境...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

python -c "import rapidocr_onnxruntime, PIL, openpyxl, rapidfuzz" >nul 2>nul
if errorlevel 1 (
    echo 正在安装依赖（仅首次需要，可能需要几分钟）...
    python -m pip install -r requirements.txt -q -i https://pypi.tuna.tsinghua.edu.cn/simple
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请检查网络后重试。
        pause
        exit /b 1
    )
)

python main.py
if errorlevel 1 pause
