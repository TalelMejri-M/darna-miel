"""
python manage.py creer_base                  -> crée la base darna_market (utf8mb4) si besoin
python manage.py creer_base --reinitialiser  -> SUPPRIME puis recrée la base (remise à zéro)
"""
import pymysql
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def connexion_mysql():
    db = settings.DATABASES["default"]
    try:
        return pymysql.connect(host=db["HOST"], port=int(db["PORT"]), user=db["USER"],
                               password=db["PASSWORD"], charset="utf8mb4")
    except pymysql.MySQLError as e:
        raise CommandError(
            f"Impossible de joindre MySQL ({e}). Ouvre le panneau XAMPP (xampp-control.exe) et clique "
            "sur « Start » à côté de MySQL, puis relance.")


class Command(BaseCommand):
    help = "Crée la base de données MySQL en utf8mb4 (ou la remet à zéro avec --reinitialiser)."

    def add_arguments(self, parser):
        parser.add_argument("--reinitialiser", action="store_true", help="Supprime toute la base avant de la recréer.")
        parser.add_argument("--nom", help="Nom de la base (par défaut celui du .env).")

    def handle(self, *args, **opts):
        nom = opts["nom"] or settings.DATABASES["default"]["NAME"]
        cnx = connexion_mysql()
        with cnx.cursor() as cur:
            if opts["reinitialiser"]:
                cur.execute(f"DROP DATABASE IF EXISTS `{nom}`")
                self.stdout.write(self.style.WARNING(f"Base « {nom} » supprimée."))
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{nom}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        cnx.close()
        self.stdout.write(self.style.SUCCESS(f"Base « {nom} » prête (utf8mb4)."))
