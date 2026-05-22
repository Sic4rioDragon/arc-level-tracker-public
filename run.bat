@echo off
cd /d "%~dp0"

if not exist .venv (
    echo Missing .venv. Run setup.bat first.
    pause
    exit /b 1
)

call .venv\Scripts\activate.bat
python main.py
pause
