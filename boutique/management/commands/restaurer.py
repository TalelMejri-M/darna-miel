"""
python manage.py restaurer sauvegardes/darna_market_....sql --base darna_market_copie
Restaure une sauvegarde dans une base (par défaut une COPIE, pour ne pas écraser l'original),
puis compte les produits, clients, commandes et factures pour vérifier.
"""
import subprocess

import pymysql
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from .creer_base import connexion_mysql
from .sauvegarder import arguments_connexion, outil_mysql


class Command(BaseCommand):
    help = "Restaure un fichier .sql dans une base (copie par défaut) et vérifie son contenu."

    def add_arguments(self, parser):
        parser.add_argument("fichier")
        parser.add_argument("--base", default=settings.DATABASES["default"]["NAME"] + "_copie")

    def handle(self, *args, **opts):
        base = opts["base"]
        cnx = connexion_mysql()
        with cnx.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS `{base}`")
            cur.execute(f"CREATE DATABASE `{base}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        with open(opts["fichier"], "rb") as entree:
            r = subprocess.run([outil_mysql("mysql"), *arguments_connexion(), base], stdin=entree, stderr=subprocess.PIPE)
        if r.returncode != 0:
            raise CommandError(r.stderr.decode(errors="replace"))
        cnx.select_db(base)
        with cnx.cursor() as cur:
            for table, libelle in (("boutique_produit", "produits"), ("boutique_profilclient", "clients"),
                                   ("boutique_commande", "commandes"), ("boutique_facture", "factures et avoirs")):
                cur.execute(f"SELECT COUNT(*) FROM `{table}`")
                self.stdout.write(f"  {libelle:20}: {cur.fetchone()[0]}")
        cnx.close()
        self.stdout.write(self.style.SUCCESS(f"Sauvegarde restaurée dans la base « {base} »."))
