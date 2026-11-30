@echo off
title Coach Ironman IA
cd /d "%~dp0"

echo [1/3] Liberation du port 7255 si occupe...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :7255 ^| findstr LISTENING') do (
    taskkill /f /pid %%a >nul 2>&1
)

echo [2/3] Detection de Python...
set "PYTHON_CMD=python"
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_CMD=.venv\Scripts\python.exe"
) else if exist "venv\Scripts\python.exe" (
    set "PYTHON_CMD=venv\Scripts\python.exe"
)

echo [3/3] Ouverture du navigateur et lancement du serveur...
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:7255"
"%PYTHON_CMD%" -m uvicorn app:app --host 0.0.0.0 --port 7255

pause