"""
Factures et avoirs.

- Numérotation continue SANS TROU NI DOUBLON : le compteur est verrouillé
  (SELECT ... FOR UPDATE) et incrémenté DANS la même transaction que la création
  de la facture. Si la création échoue, le compteur revient en arrière avec elle.
- Une seule facture par commande (champ UNIQUE commande_facturee).
- On ne supprime jamais une facture : une annulation ou un retour crée un AVOIR
  (montants négatifs) qui pointe vers la facture d'origine.
"""
from django.db import transaction
from django.utils import timezone

from .argent import calculer_ligne, totaliser
from .models import CompteurFacture, Facture, LigneFacture


def _prochain_numero(type_doc):
    annee = timezone.localdate().year
    compteur, _ = CompteurFacture.objects.get_or_create(type=type_doc, annee=annee)
    compteur = CompteurFacture.objects.select_for_update().get(pk=compteur.pk)
    compteur.dernier_numero += 1
    compteur.save(update_fields=["dernier_numero"])
    prefixe = "FA" if type_doc == Facture.FACTURE else "AV"
    return f"{prefixe}-{annee}-{compteur.dernier_numero:05d}"


def _adresse(commande):
    return f"{commande.adresse}, {commande.ville} ({commande.zone.nom}) - Tél. {commande.telephone}"


@transaction.atomic
def emettre_facture(commande):
    """Crée LA facture de la commande (ou renvoie celle qui existe déjà : idempotent)."""
    existante = Facture.objects.filter(commande_facturee=commande).first()
    if existante:
        return existante
    facture = Facture.objects.create(
        numero=_prochain_numero(Facture.FACTURE), type=Facture.FACTURE,
        commande=commande, commande_facturee=commande,
        client_nom=commande.nom_complet, client_adresse=_adresse(commande),
        total_ht=commande.total_ht, total_tva=commande.total_tva, total_ttc=commande.total_ttc,
    )
    for l in commande.lignes.all():
        LigneFacture.objects.create(
            facture=facture, reference=l.reference, libelle=l.libelle, quantite=l.quantite,
            prix_unitaire_ht=l.prix_unitaire_ht, taux_tva=l.taux_tva,
            montant_ht=l.montant_ht, montant_tva=l.montant_tva, montant_ttc=l.montant_ttc)
    return facture


@transaction.atomic
def emettre_avoir(commande, motif, quantites=None, inclure_livraison=True):
    """
    Avoir total (quantites=None) ou partiel ({ligne_id: qté rendue}).
    Les montants sont négatifs. Renvoie None s'il n'y a pas de facture à annuler.
    """
    facture = Facture.objects.filter(commande_facturee=commande).first()
    if facture is None:
        return None
    lignes_avoir = []
    for l in commande.lignes.all():
        if quantites is None:
            q = l.quantite if (l.produit_id or inclure_livraison) else 0
        else:
            q = quantites.get(l.id, 0)
        if q <= 0:
            continue
        if q == l.quantite:
            ht, tva, ttc = l.montant_ht, l.montant_tva, l.montant_ttc
        else:
            ht, tva, ttc = calculer_ligne(l.prix_unitaire_ht, q, l.taux_tva)
        lignes_avoir.append(LigneFacture(
            reference=l.reference, libelle=l.libelle, quantite=-q, prix_unitaire_ht=l.prix_unitaire_ht,
            taux_tva=l.taux_tva, montant_ht=-ht, montant_tva=-tva, montant_ttc=-ttc))
    if not lignes_avoir:
        return None
    ht, tva, ttc = totaliser(lignes_avoir)
    avoir = Facture.objects.create(
        numero=_prochain_numero(Facture.AVOIR), type=Facture.AVOIR, commande=commande,
        facture_origine=facture, client_nom=facture.client_nom, client_adresse=facture.client_adresse,
        total_ht=ht, total_tva=tva, total_ttc=ttc, motif=motif)
    for la in lignes_avoir:
        la.facture = avoir
        la.save()
    return avoir
