@echo off
cd /d "%~dp0"

if exist "venv\Scripts\python.exe" (
    set "PYTHON_EXE=venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

echo Starting the timetable server...
start "Timetable Server (close this window to stop it)" /min cmd /k ""%PYTHON_EXE%" webapp.py"
timeout /t 3 /nobreak >nul
start "" http://127.0.0.1:5000/

echo.
echo If the page did not load, wait a few seconds and refresh.
echo To stop the server, open its minimized console and press Ctrl+C.
echo.
pause
