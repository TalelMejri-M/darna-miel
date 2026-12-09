"""python manage.py rapprocher : rapprochement boutique / passerelle (notifications perdues)."""
from django.core.management.base import BaseCommand

from boutique.rapprochement import rapprocher


class Command(BaseCommand):
    help = "Interroge la passerelle (simulée) pour les commandes carte restées en attente."

    def handle(self, *args, **opts):
        for ligne in rapprocher():
            self.stdout.write(ligne)
