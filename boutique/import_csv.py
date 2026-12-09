"""
Import des fichiers CSV (produits et clients) avec RAPPORT.

- Séparateur « ; » (format Excel français), encodage UTF-8 (avec ou sans BOM).
- Produits : la CLÉ UNIQUE est la colonne « reference ». Si la référence existe déjà,
  le produit est MIS À JOUR (pas de doublon).
- Clients : la clé unique est l'adresse e-mail.
- Une ligne invalide est REJETÉE avec sa raison ; les autres lignes sont quand même importées.
"""
import csv
import secrets
from dataclasses import dataclass, field
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.text import slugify

from .argent import lire_decimal
from .models import Categorie, MouvementStock, ProfilClient, Produit, ZoneLivraison

TAUX_AUTORISES = {t for t, _ in Produit.TAUX_TVA}
COLONNES_PRODUITS = ["reference", "nom", "categorie", "format", "prix_ht", "taux_tva", "stock", "image", "description"]
COLONNES_CLIENTS = ["email", "prenom", "nom", "telephone", "adresse", "ville", "zone"]


@dataclass
class Rapport:
    fichier: str
    lues: int = 0
    creees: int = 0
    mises_a_jour: int = 0
    rejets: list = field(default_factory=list)   # (n° de ligne, contenu, raison)

    def texte(self):
        lignes = [f"Fichier : {self.fichier}",
                  f"  Lignes lues       : {self.lues}",
                  f"  Créées            : {self.creees}",
                  f"  Mises à jour      : {self.mises_a_jour}",
                  f"  Rejetées          : {len(self.rejets)}"]
        for num, contenu, raison in self.rejets:
            lignes.append(f"    - ligne {num} : {raison}  [{contenu}]")
        return "\n".join(lignes)


def _lire(chemin, colonnes):
    with open(chemin, encoding="utf-8-sig", newline="") as f:
        lecteur = csv.DictReader(f, delimiter=";")
        manquantes = [c for c in colonnes if c not in (lecteur.fieldnames or [])]
        if manquantes:
            raise ValueError(f"Colonnes manquantes dans {chemin} : {', '.join(manquantes)}")
        # n° de ligne = 2 pour la première ligne de données (la ligne 1 est l'en-tête)
        return [(i, {k: (v or "").strip() for k, v in row.items() if k}) for i, row in enumerate(lecteur, start=2)]


def importer_produits(chemin):
    rapport = Rapport(str(chemin))
    for num, row in _lire(chemin, COLONNES_PRODUITS):
        rapport.lues += 1
        resume = f"{row.get('reference')};{row.get('nom')};{row.get('prix_ht')};{row.get('stock')}"
        try:
            ref = row["reference"].upper()
            if not ref:
                raise ValueError("référence vide (clé unique obligatoire)")
            if not row["nom"]:
                raise ValueError("nom du produit vide")
            if not row["categorie"]:
                raise ValueError("catégorie vide")
            prix = lire_decimal(row["prix_ht"])
            if prix <= 0:
                raise ValueError(f"prix HT négatif ou nul ({row['prix_ht']})")
            if prix.as_tuple().exponent < -3:
                raise ValueError(f"prix avec plus de 3 décimales ({row['prix_ht']})")
            taux = lire_decimal(row["taux_tva"]).quantize(Decimal("0.01"))
            if taux not in TAUX_AUTORISES:
                raise ValueError(f"taux de TVA non prévu ({row['taux_tva']} %) ; autorisés : 7, 13, 19")
            if not row["stock"].lstrip("-").isdigit():
                raise ValueError(f"stock non entier ({row['stock']})")
            stock = int(row["stock"])
            if stock < 0:
                raise ValueError(f"stock négatif ({stock})")
        except ValueError as e:
            rapport.rejets.append((num, resume, str(e)))
            continue

        with transaction.atomic():
            cat, _ = Categorie.objects.get_or_create(slug=slugify(row["categorie"]), defaults={"nom": row["categorie"]})
            produit = Produit.objects.select_for_update().filter(reference=ref).first()
            valeurs = dict(nom=row["nom"], categorie=cat, format=row["format"], prix_ht=prix, taux_tva=taux,
                           description=row["description"], image=row["image"] or "miel-generique.svg", actif=True)
            if produit is None:
                produit = Produit.objects.create(reference=ref, slug=slugify(f"{row['nom']}-{ref}"), stock=stock, **valeurs)
                rapport.creees += 1
                note = "Création par import"
            else:
                if stock < produit.stock_reserve:
                    rapport.rejets.append((num, resume, f"stock {stock} inférieur au stock déjà réservé ({produit.stock_reserve})"))
                    continue
                for k, v in valeurs.items():
                    setattr(produit, k, v)
                produit.stock = stock
                produit.save()
                rapport.mises_a_jour += 1
                note = "Mise à jour par import (référence existante)"
            MouvementStock.objects.create(produit=produit, type=MouvementStock.IMPORT, quantite=stock,
                                          stock_apres=produit.stock, reserve_apres=produit.stock_reserve, note=note)
    return rapport


def importer_clients(chemin):
    rapport = Rapport(str(chemin))
    zones = {z.code.upper(): z for z in ZoneLivraison.objects.all()}
    for num, row in _lire(chemin, COLONNES_CLIENTS):
        rapport.lues += 1
        resume = f"{row.get('email')};{row.get('prenom')} {row.get('nom')};{row.get('zone')}"
        try:
            email = row["email"].lower()
            try:
                validate_email(email)
            except ValidationError:
                raise ValueError(f"e-mail invalide ({row['email'] or 'vide'})")
            if not row["nom"]:
                raise ValueError("nom vide")
            tel = row["telephone"].replace(" ", "")
            if not (tel.lstrip("+").isdigit() and 8 <= len(tel.lstrip("+")) <= 12):
                raise ValueError(f"téléphone invalide ({row['telephone'] or 'vide'})")
            zone = zones.get(row["zone"].upper())
            if zone is None:
                raise ValueError(f"zone de livraison inconnue ({row['zone']}) ; zones : {', '.join(zones)}")
        except ValueError as e:
            rapport.rejets.append((num, resume, str(e)))
            continue
        with transaction.atomic():
            user = User.objects.filter(email__iexact=email).first()
            if user is None:
                user = User(username=email, email=email)
                # Mot de passe aléatoire que personne ne connaît : le client choisit le sien
                # avec « mot de passe oublié » (on n'envoie jamais de mot de passe par e-mail).
                user.set_password(secrets.token_urlsafe(24))
                rapport.creees += 1
            else:
                rapport.mises_a_jour += 1
            user.first_name, user.last_name = row["prenom"], row["nom"]
            user.save()
            ProfilClient.objects.update_or_create(user=user, defaults=dict(
                telephone=tel, adresse=row["adresse"], ville=row["ville"], zone=zone, importe=True))
    return rapport
