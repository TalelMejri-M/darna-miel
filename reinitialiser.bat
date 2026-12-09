@echo off
REM Remet le site A ZERO : supprime la base darna_market puis relance lancer.bat
REM (produits et clients sont réimportés depuis les CSV ; commandes et factures sont perdues).
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
echo ATTENTION : toutes les commandes, factures et comptes seront supprimes.
set /p OK=Tape OUI puis Entree pour confirmer : 
if /i not "%OK%"=="OUI" (echo Annule. & pause & exit /b 0)
".venv\Scripts\python.exe" manage.py creer_base --reinitialiser || (pause & exit /b 1)
call lancer.bat
