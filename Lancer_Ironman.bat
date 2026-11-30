@echo off
cd /d "%~dp0"

:: Libère automatiquement le port 7255 si une ancienne instance tourne encore
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":7255 " ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)

:: Utilise l'environnement virtuel Python s'il existe, sinon Python global
set "PYTHON_EXE=python"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"
if exist "venv\Scripts\python.exe" set "PYTHON_EXE=venv\Scripts\python.exe"

:: Ouvre le navigateur après 3 secondes et démarre le serveur
start "" cmd /c "timeout /t 3 /nobreak >nul && start http://localhost:7255"
"%PYTHON_EXE%" -m uvicorn app:app --host 127.0.0.1 --port 7255