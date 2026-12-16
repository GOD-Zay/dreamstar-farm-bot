@echo off
chcp 65001 >nul
echo ================================================
echo   元梦之星 · 星宝农场自动化脚本 [iPhone iOS WDA]
echo ================================================
python main.py --platform ios --loop %*
pause
