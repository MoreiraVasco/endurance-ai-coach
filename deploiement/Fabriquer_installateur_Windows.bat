@echo off
rem Fabrique l'installateur Windows a partager : dist\EnduranceAICoach-Setup-<version>.exe
rem (prerequis : Python 3.13 et Inno Setup 6 ; details dans windows\fabriquer_installateur.ps1)
rem Options : -Nouvelle (version suivante, ex. 1.4.0 -> 1.5.0), -Version 1.4.1 (version choisie)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\fabriquer_installateur.ps1" %*
pause
