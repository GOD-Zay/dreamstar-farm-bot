@echo off
chcp 65001 >nul
cd /d "%~dp0"

:: 检测管理员权限；若非管理员则通过标准 Windows UAC 申请提权启动，确保可控制 WeGame 游戏窗口
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo 正在申请管理员权限以启动《元梦之星 · 星宝农场控制台》...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" gui.py
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" gui.py
) else (
    python gui.py
)
