@echo off
rem 云杪 · 电脑端（命令行）启动脚本
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" app.py %*
) else (
    python app.py %*
)
pause
