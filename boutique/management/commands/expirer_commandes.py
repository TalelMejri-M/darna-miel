"""python manage.py expirer_commandes : fait expirer les commandes carte non payées après 15 minutes."""
from django.core.management.base import BaseCommand

from boutique.workflow import expirer_commandes_echues


class Command(BaseCommand):
    help = "Fait expirer les commandes carte dont l'échéance est dépassée (stock libéré)."

    def handle(self, *args, **opts):
        n = expirer_commandes_echues()
        self.stdout.write(self.style.SUCCESS(f"{n} commande(s) expirée(s)."))
