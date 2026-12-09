"""
python manage.py creer_comptes_demo
Crée (ou remet à zéro) les comptes de démonstration indiqués dans le README.
Les mots de passe peuvent être changés dans .env (DEMO_ADMIN_PASSWORD, DEMO_CLIENT_PASSWORD).
ATTENTION : ces mots de passe sont publics (README) : à changer avant toute mise en ligne.
"""
import os

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from boutique.models import ProfilClient, ZoneLivraison
from boutique.zones import creer_zones


class Command(BaseCommand):
    help = "Crée les comptes de démonstration (admin et client)."

    def handle(self, *args, **opts):
        creer_zones()
        mdp_admin = os.getenv("DEMO_ADMIN_PASSWORD") or "DarnaAdmin2026!"
        mdp_client = os.getenv("DEMO_CLIENT_PASSWORD") or "ClientMiel2026!"

        admin, _ = User.objects.get_or_create(username="admin", defaults={"email": "admin@darna-miel.example"})
        admin.is_staff = admin.is_superuser = True
        admin.set_password(mdp_admin)
        admin.save()

        client, _ = User.objects.get_or_create(username="client@darna-miel.example",
                                               defaults={"email": "client@darna-miel.example"})
        client.first_name, client.last_name = "Amel", "Testeuse"
        client.set_password(mdp_client)
        client.save()
        ProfilClient.objects.update_or_create(user=client, defaults=dict(
            telephone="20123456", adresse="12 rue des Abeilles", ville="La Marsa",
            zone=ZoneLivraison.objects.get(code="GRAND_TUNIS")))
        self.stdout.write(self.style.SUCCESS("Comptes de démonstration prêts : admin / client@darna-miel.example"))
