@echo off
REM ======================================================================
REM  Darna Miel - lancement en un double-clic (Windows + XAMPP)
REM  1. vérifie Python   2. installe les dépendances   3. crée .env
REM  4. crée la base MySQL   5. crée les tables   6. importe les CSV
REM  7. crée les comptes de démonstration   8. ouvre le site
REM ======================================================================
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
title Darna Miel - serveur local

echo.
echo === 1/8 Verification de Python ===
where python >nul 2>nul
if errorlevel 1 (
  echo Python est introuvable. Installe Python 3.11 ou plus recent depuis https://www.python.org
  echo en cochant la case "Add python.exe to PATH", puis relance lancer.bat.
  goto erreur
)
python --version

echo.
echo === 2/8 Environnement virtuel et dependances ===
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv || goto erreur
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto erreur
echo Dependances installees.

echo.
echo === 3/8 Fichier .env (secrets) ===
".venv\Scripts\python.exe" outils\creer_env.py || goto erreur

echo.
echo === 4/8 Base MySQL (XAMPP) ===
".venv\Scripts\python.exe" manage.py creer_base
if errorlevel 1 (
  if exist "C:\xampp\mysql_start.bat" (
    echo MySQL ne repond pas : demarrage de MySQL de XAMPP...
    start "MySQL XAMPP - ne pas fermer" /min "C:\xampp\mysql_start.bat"
    timeout /t 10 /nobreak >nul
    ".venv\Scripts\python.exe" manage.py creer_base || goto erreur
  ) else (
    echo Ouvre le panneau XAMPP et clique sur Start a cote de MySQL, puis relance.
    goto erreur
  )
)

echo.
echo === 5/8 Tables (migrations) ===
".venv\Scripts\python.exe" manage.py migrate --noinput || goto erreur

echo.
echo === 6/8 Import des CSV (rapport dans le dossier rapports) ===
".venv\Scripts\python.exe" manage.py importer_csv --si-vide || goto erreur

echo.
echo === 7/8 Comptes de demonstration ===
".venv\Scripts\python.exe" manage.py creer_comptes_demo || goto erreur

echo.
echo === 8/8 Ouverture du site ===
echo Site      : http://127.0.0.1:8000/
echo Gestion   : http://127.0.0.1:8000/gestion/   (admin / DarnaAdmin2026!)
echo Admin     : http://127.0.0.1:8000/admin/
echo Les e-mails (confirmation, mot de passe oublie) s'affichent dans CETTE fenetre.
echo Pour arreter le site : ferme cette fenetre ou appuie sur Ctrl+C.
echo.
start "" cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:8000/"
".venv\Scripts\python.exe" manage.py runserver 127.0.0.1:8000
goto fin

:erreur
echo.
echo *** Une etape a echoue : lis le message ci-dessus. ***
pause
exit /b 1

:fin
pause
