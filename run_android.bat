@echo off
chcp 65001 >nul
echo ================================================
echo   元梦之星 · 星宝农场自动化脚本 [安卓真机 ADB]
echo ================================================
python main.py --platform android --loop %*
pause
