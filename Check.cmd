@echo off
rem Shows what would be posted and every problem. Sends nothing and changes nothing.
chcp 65001 >nul
cd /d "%~dp0"
python -B -X utf8 -m autopost.check %*
echo.
pause
