"""Zones de livraison et leurs frais."""
from decimal import Decimal

from .models import ZoneLivraison

ZONES = [
    # code, nom, gouvernorats, frais HT, délai, COD autorisé
    ("GRAND_TUNIS", "Grand Tunis", "Tunis, Ariana, Ben Arous, Manouba", "6.000", "24 à 48 h", True),
    ("NORD", "Nord", "Bizerte, Nabeul, Béja, Jendouba, Le Kef, Siliana, Zaghouan", "7.500", "2 à 3 jours", True),
    ("SAHEL", "Sahel et Centre", "Sousse, Monastir, Mahdia, Sfax, Kairouan, Kasserine, Sidi Bouzid", "7.000", "2 à 3 jours", True),
    ("SUD", "Sud", "Gabès, Médenine, Tataouine, Gafsa, Tozeur, Kébili", "10.000", "3 à 5 jours", True),
]


def creer_zones():
    for i, (code, nom, gouv, frais, delai, cod) in enumerate(ZONES):
        ZoneLivraison.objects.get_or_create(code=code, defaults=dict(
            nom=nom, gouvernorats=gouv, frais_ht=Decimal(frais), delai=delai, cod_autorise=cod, ordre=i))
