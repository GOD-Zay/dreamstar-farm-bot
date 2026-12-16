@echo off
chcp 65001 >nul
echo ================================================
echo   元梦之星 · 星宝农场自动化脚本 [Windows PC 端]
echo ================================================
python main.py --platform pc --loop %*
pause
