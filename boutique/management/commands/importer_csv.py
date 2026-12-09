"""
python manage.py importer_csv
python manage.py importer_csv --produits donnees_demo/produits.csv --clients donnees_demo/clients.csv

Affiche le rapport et l'enregistre dans rapports/rapport_import_AAAAMMJJ_HHMMSS.txt
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from boutique.import_csv import importer_clients, importer_produits
from boutique.models import Produit
from boutique.zones import creer_zones


class Command(BaseCommand):
    help = "Importe les produits et les clients depuis des fichiers CSV et produit un rapport."

    def add_arguments(self, parser):
        parser.add_argument("--produits", default=str(settings.BASE_DIR / "donnees_demo" / "produits.csv"))
        parser.add_argument("--clients", default=str(settings.BASE_DIR / "donnees_demo" / "clients.csv"))
        parser.add_argument("--si-vide", action="store_true",
                            help="N'importe que si le catalogue est vide (utilisé par lancer.bat pour ne pas "
                                 "écraser le stock à chaque lancement).")

    def handle(self, *args, **opts):
        creer_zones()   # les clients ont besoin des zones de livraison
        if opts["si_vide"] and Produit.objects.exists():
            self.stdout.write("Catalogue déjà importé : import ignoré (lance « manage.py importer_csv » pour le refaire).")
            return
        maintenant = timezone.localtime()
        parties = [f"RAPPORT D'IMPORT - Darna Miel - {maintenant:%d/%m/%Y %H:%M:%S}", "=" * 60]
        for fonction, chemin in ((importer_produits, opts["produits"]), (importer_clients, opts["clients"])):
            rapport = fonction(chemin)
            parties.append(rapport.texte())
            parties.append("")
        texte = "\n".join(parties)
        dossier = settings.BASE_DIR / "rapports"
        dossier.mkdir(exist_ok=True)
        fichier = dossier / f"rapport_import_{maintenant:%Y%m%d_%H%M%S}.txt"
        fichier.write_text(texte, encoding="utf-8")
        self.stdout.write(texte)
        self.stdout.write(self.style.SUCCESS(f"Rapport enregistré : {fichier}"))
