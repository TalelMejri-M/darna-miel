"""
python manage.py sauvegarder
Exporte toute la base MySQL dans sauvegardes/darna_market_AAAAMMJJ_HHMMSS.sql (avec mysqldump de XAMPP).
Le dossier sauvegardes/ n'est pas envoyé sur GitHub (il contient des données).
"""
import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


def outil_mysql(nom):
    """Trouve mysqldump.exe / mysql.exe : dans le PATH, sinon dans C:/xampp/mysql/bin."""
    chemin = shutil.which(nom) or str(Path(r"C:\xampp\mysql\bin") / f"{nom}.exe")
    if not Path(chemin).exists():
        raise CommandError(f"{nom} introuvable (XAMPP est-il installé dans C:/xampp ?)")
    return chemin


def arguments_connexion():
    db = settings.DATABASES["default"]
    args = [f"--host={db['HOST']}", f"--port={db['PORT']}", f"--user={db['USER']}", "--default-character-set=utf8mb4"]
    if db["PASSWORD"]:
        args.append(f"--password={db['PASSWORD']}")
    return args


class Command(BaseCommand):
    help = "Sauvegarde la base MySQL dans le dossier sauvegardes/."

    def handle(self, *args, **opts):
        dossier = Path(settings.BASE_DIR) / "sauvegardes"
        dossier.mkdir(exist_ok=True)
        nom = settings.DATABASES["default"]["NAME"]
        fichier = dossier / f"{nom}_{timezone.localtime():%Y%m%d_%H%M%S}.sql"
        with open(fichier, "wb") as sortie:
            r = subprocess.run([outil_mysql("mysqldump"), *arguments_connexion(), "--single-transaction",
                                "--routines", nom], stdout=sortie, stderr=subprocess.PIPE)
        if r.returncode != 0:
            raise CommandError(r.stderr.decode(errors="replace"))
        self.stdout.write(self.style.SUCCESS(f"Sauvegarde créée : {fichier} ({fichier.stat().st_size // 1024} Ko)"))
