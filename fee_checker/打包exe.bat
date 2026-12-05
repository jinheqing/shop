@echo off
cd /d "%~dp0"
title 打包为免安装 exe

call .venv\Scripts\activate.bat 2>nul
if errorlevel 1 (
    echo [提示] 请先双击 "启动.bat" 完成首次初始化，再运行本脚本。
    pause
    exit /b 1
)

python -m pip install pyinstaller -q -i https://pypi.tuna.tsinghua.edu.cn/simple

echo.
echo 正在打包（Python + OCR 引擎 + 中文模型全部内置，约需 5~10 分钟，产出约 200~300MB）...
python -m PyInstaller --noconfirm --clean -F -w -n 群收款核对工具 ^
  --collect-all rapidocr_onnxruntime ^
  main.py

if exist dist\群收款核对工具.exe (
    echo.
    echo [成功] 打包完成: dist\群收款核对工具.exe
    echo.
    echo 这个 exe 已内置 Python 和识别引擎：
    echo   - 发给任何人，任何 Windows 电脑双击即用
    echo   - 不需要安装 Python，不需要联网，完全离线
    echo   - 首次启动会解压文件，稍等十几秒属正常
) else (
    echo [错误] 打包失败，请把上方报错信息发给开发者。
)
pause
