"""
RAPPROCHEMENT : comparer les commandes de la boutique avec les paiements
connus de la passerelle, pour rattraper les notifications perdues.

Pour chaque commande carte encore « Validée » ou « Expirée » :
- si la passerelle dit « payé » -> on applique le paiement (même contrôle d'idempotence
  qu'une notification : l'event_id de la transaction est enregistré une seule fois) ;
- sinon, si l'échéance est passée -> la commande expire et le stock est libéré.
"""
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import passerelle, workflow
from .models import Commande, JournalPaiement, NotificationTraitee


def rapprocher():
    lignes = []
    commandes = Commande.objects.filter(mode_paiement=Commande.CARTE,
                                        statut__in=[Commande.VALIDEE, Commande.EXPIREE])
    for c in commandes:
        tx = passerelle.interroger(c.reference)
        if tx is not None:
            try:
                with transaction.atomic():
                    NotificationTraitee.objects.create(event_id=tx.event_id)
                    cv = Commande.objects.select_for_update().get(pk=c.pk)
                    fait = workflow.appliquer_paiement_carte(cv, tx.jeton, "rapprochement") or "inchangée"
            except IntegrityError:
                fait = "déjà traitée"
            JournalPaiement.objects.create(resultat=JournalPaiement.RAPPROCHEMENT, event_id=tx.event_id,
                                           reference_commande=c.reference, statut_annonce="PAYE",
                                           montant_annonce=str(tx.montant), devise_annoncee=tx.devise,
                                           detail=f"Passerelle : payé -> commande {fait}")
            lignes.append(f"{c.reference} : payée chez la passerelle -> {fait}")
        elif c.statut == Commande.VALIDEE and c.echeance <= timezone.now():
            lignes.append(f"{c.reference} : aucun paiement, échéance dépassée -> expirée")
        elif c.statut == Commande.VALIDEE:
            lignes.append(f"{c.reference} : aucun paiement, encore dans le délai -> en attente")
    n = workflow.expirer_commandes_echues()
    if not lignes:
        lignes.append("Aucune commande carte en attente.")
    lignes.append(f"{n} commande(s) expirée(s) pendant ce rapprochement.")
    return lignes
