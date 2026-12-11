@echo off
rem Envoie le code sur le serveur Linux et l'y installe ou le met a jour : voir envoyer_vers_linux.ps1.
rem Options : -Cible utilisateur@machine (sinon l'alias SSH xavier), -CopierBase (copie aussi la base de ce PC).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0envoyer_vers_linux.ps1" %*
pause
