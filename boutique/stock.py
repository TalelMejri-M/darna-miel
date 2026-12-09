"""
Gestion du stock, toujours de façon ATOMIQUE.

Principe : une seule requête SQL « UPDATE ... WHERE stock - reserve >= quantité ».
MySQL verrouille la ligne pendant l'UPDATE : si deux clients veulent le dernier
article en même temps, le premier passe (1 ligne modifiée), le second trouve
la condition fausse (0 ligne modifiée) et reçoit « indisponible ».
Le stock ne peut donc jamais devenir négatif (et la base a en plus des contraintes CHECK).
"""
import logging

from django.db import transaction
from django.db.models import F

from .models import Commande, MouvementStock, Produit

log = logging.getLogger("boutique.stock")


class StockInsuffisant(Exception):
    def __init__(self, produit):
        self.produit = produit
        super().__init__(f"Stock insuffisant pour {produit.nom}")


def _journaliser(produit_id, type_mvt, quantite, commande=None, note=""):
    p = Produit.objects.get(pk=produit_id)
    MouvementStock.objects.create(produit=p, commande=commande, type=type_mvt, quantite=quantite,
                                  stock_apres=p.stock, reserve_apres=p.stock_reserve, note=note)
    log.info("Stock %s %s x%s (stock=%s, réservé=%s) %s", type_mvt, p.reference, quantite,
             p.stock, p.stock_reserve, commande or "")


def _lignes_produits(commande):
    return [l for l in commande.lignes.all() if l.produit_id]


@transaction.atomic
def reserver(commande):
    """Réserve chaque ligne. Si une ligne échoue, tout est annulé (transaction)."""
    for ligne in _lignes_produits(commande):
        n = Produit.objects.filter(
            pk=ligne.produit_id, actif=True,
            stock__gte=F("stock_reserve") + ligne.quantite,   # condition atomique
        ).update(stock_reserve=F("stock_reserve") + ligne.quantite)
        if n == 0:
            raise StockInsuffisant(ligne.produit)
        _journaliser(ligne.produit_id, MouvementStock.RESERVATION, ligne.quantite, commande)
    commande.etat_stock = Commande.STOCK_RESERVE
    commande.save(update_fields=["etat_stock"])


@transaction.atomic
def decompter(commande, note=""):
    """Vente certaine (carte payée ou COD livré) : on retire du stock physique et de la réserve."""
    if commande.etat_stock != Commande.STOCK_RESERVE:
        return
    for ligne in _lignes_produits(commande):
        Produit.objects.filter(pk=ligne.produit_id).update(
            stock=F("stock") - ligne.quantite, stock_reserve=F("stock_reserve") - ligne.quantite)
        _journaliser(ligne.produit_id, MouvementStock.DECOMPTE, -ligne.quantite, commande, note)
    commande.etat_stock = Commande.STOCK_DECOMPTE
    commande.save(update_fields=["etat_stock"])


@transaction.atomic
def liberer(commande, note=""):
    """Expiration, annulation, refus : on rend la quantité réservée à la vente."""
    if commande.etat_stock != Commande.STOCK_RESERVE:
        return
    for ligne in _lignes_produits(commande):
        Produit.objects.filter(pk=ligne.produit_id).update(stock_reserve=F("stock_reserve") - ligne.quantite)
        _journaliser(ligne.produit_id, MouvementStock.LIBERATION, -ligne.quantite, commande, note)
    commande.etat_stock = Commande.STOCK_LIBERE
    commande.save(update_fields=["etat_stock"])


@transaction.atomic
def remettre(commande, quantites=None, intact=True, note=""):
    """
    Retour d'articles déjà décomptés. quantites = {ligne_id: qté} pour un retour partiel,
    None = tout. Si le produit n'est pas intact, rien ne revient en stock (mais on le note).
    """
    for ligne in _lignes_produits(commande):
        q = ligne.quantite if quantites is None else quantites.get(ligne.id, 0)
        if q <= 0:
            continue
        if intact:
            Produit.objects.filter(pk=ligne.produit_id).update(stock=F("stock") + q)
            _journaliser(ligne.produit_id, MouvementStock.RETOUR, q, commande, note)
        else:
            _journaliser(ligne.produit_id, MouvementStock.AJUSTEMENT, 0, commande, "Retour non intact : non remis en stock")
    if quantites is None:
        commande.etat_stock = Commande.STOCK_REMIS
        commande.save(update_fields=["etat_stock"])


def rendre_stock(commande, intact=True, note=""):
    """Annulation / retour total : libère si réservé, remet si déjà décompté."""
    if commande.etat_stock == Commande.STOCK_RESERVE:
        liberer(commande, note)
    elif commande.etat_stock == Commande.STOCK_DECOMPTE:
        remettre(commande, intact=intact, note=note)
