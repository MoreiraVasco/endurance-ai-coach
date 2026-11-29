@echo off
cd /d "%~dp0"

:: Libère automatiquement le port 8000 si une ancienne instance tourne encore
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8000 " ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)

:: Utilise l'environnement virtuel Python s'il existe, sinon Python global
set "PYTHON_EXE=python"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"
if exist "venv\Scripts\python.exe" set "PYTHON_EXE=venv\Scripts\python.exe"

:: Ouvre le navigateur après 2 secondes et démarre le serveur
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:8000"
"%PYTHON_EXE%" -m uvicorn app:app --host 127.0.0.1 --port 8000