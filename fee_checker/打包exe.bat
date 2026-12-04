@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 打包为免安装 exe

call .venv\Scripts\activate.bat 2>nul
if errorlevel 1 (
    echo [提示] 请先双击 "启动.bat" 完成首次初始化，再运行本脚本。
    pause
    exit /b 1
)

python -m pip install pyinstaller -q -i https://pypi.tuna.tsinghua.edu.cn/simple

echo 正在打包（约需几分钟）...
python -m PyInstaller --noconfirm --clean -F -w -n 群收款核对工具 ^
  --collect-all rapidocr_onnxruntime ^
  main.py

if exist dist\群收款核对工具.exe (
    echo.
    echo [成功] 打包完成: dist\群收款核对工具.exe
    echo        可把这一个 exe 文件复制到任意 Windows 电脑双击使用。
) else (
    echo [错误] 打包失败，请把上方报错信息发给开发者。
)
pause
