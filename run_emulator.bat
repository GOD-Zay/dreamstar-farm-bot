@echo off
chcp 65001 >nul
echo ================================================
echo   元梦之星 · 星宝农场自动化脚本 [Windows 安卓模拟器]
echo ================================================
python main.py --platform emulator --loop %*
pause
