#!/usr/bin/env bash
# Construction du site sur Render (exécuté à chaque déploiement).
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py importer_csv --si-vide
python manage.py creer_comptes_demo
