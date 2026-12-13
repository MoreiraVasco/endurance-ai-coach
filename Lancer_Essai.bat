@echo off
title Endurance AI Coach - ESSAI
cd /d "%~dp0"
rem Copie d'essai (branche essai-position-foulee) : port 7256 et donnees dans ce dossier, pour ne pas toucher a la
rem vraie application (port 7255).
echo Copie d'essai : http://127.0.0.1:7256
start "" cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:7256"
python -m uvicorn app:app --host 127.0.0.1 --port 7256 --reload
pause
