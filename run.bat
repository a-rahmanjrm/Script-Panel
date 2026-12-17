@echo off
rem Installs what Script Panel needs (first run only), then starts it with no console window.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Setting up Script Panel for the first time. This takes a few minutes...
    python -m venv .venv || goto :nopython
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
)
start "" ".venv\Scripts\pythonw.exe" main.py
exit /b 0

:nopython
echo Python 3.10 or newer was not found. Install it from python.org (tick "Add python.exe to PATH"), then run this again.
pause
exit /b 1

:fail
echo Installing the requirements failed. Check your internet connection and try again.
pause
exit /b 1
