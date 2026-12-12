@echo off
title Endurance AI Coach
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
start "" cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:7255"
rem Ecoute uniquement sur ce PC : l'application n'a pas d'authentification et pilote le compte Garmin.
rem Pour y acceder depuis un autre appareil du reseau local, remplacer 127.0.0.1 par 0.0.0.0 en connaissance de cause.
"%PYTHON_CMD%" -m uvicorn app:app --host 127.0.0.1 --port 7255

pause