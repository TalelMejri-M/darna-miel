@echo off
REM Sauvegarde la base MySQL dans le dossier sauvegardes\ (non envoyé sur GitHub).
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" manage.py sauvegarder
echo.
echo Pour verifier la restauration sur une COPIE :
echo   .venv\Scripts\python manage.py restaurer sauvegardes\NOM_DU_FICHIER.sql
pause
