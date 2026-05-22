@echo off
cd /d "%~dp0"

if not exist .venv (
    py -3 -m venv .venv
)

call .venv\Scripts\activate.bat

python -m pip install --upgrade pip --no-cache-dir
pip install -r requirements.txt --no-cache-dir

echo.
echo Setup done. Use run.bat from now on.
pause
