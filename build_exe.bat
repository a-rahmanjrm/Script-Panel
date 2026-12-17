@echo off
rem Builds dist\ScriptPanel\ScriptPanel.exe (run run.bat once first so the .venv exists).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first to set up the environment.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --windowed --name ScriptPanel ^
    --add-data "ui;ui" --hidden-import win32com.client --hidden-import pythoncom main.py
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
echo.
echo Done: dist\ScriptPanel\ScriptPanel.exe
pause
