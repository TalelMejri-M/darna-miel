"""
Passerelle de paiement en MODE TEST (bac à sable intégré).

Ce module joue le rôle du serveur d'une vraie passerelle (Konnect, ClicToPay…) :
- la boutique lui demande une « session de paiement » (référence, montant, devise) ;
- le client saisit sa carte sur la PAGE DE LA PASSERELLE (pas sur la boutique) ;
- la passerelle décide (carte de test acceptée ou refusée) puis ENVOIE UNE
  NOTIFICATION SIGNÉE au serveur de la boutique.

Le numéro de carte n'est utilisé qu'en mémoire pour décider du résultat :
il n'est JAMAIS enregistré, ni en base, ni dans le journal.
Aucun argent réel n'est en jeu.
"""
import json
import logging
import uuid

from django.db import transaction
from django.utils import timezone

from . import notifications
from .models import JournalPaiement, ReglagesSimulation, TransactionPasserelle

log = logging.getLogger("boutique.passerelle")

CARTE_ACCEPTEE = "4242424242424242"
CARTE_REFUSEE = "4000000000000002"


class PasserelleIndisponible(Exception):
    pass


def creer_session(commande):
    """La boutique envoie référence, montant et devise. Renvoie le jeton de session."""
    if ReglagesSimulation.get().passerelle_en_panne:
        log.warning("Passerelle injoignable (panne simulée) pour %s", commande.reference)
        raise PasserelleIndisponible()
    tx = TransactionPasserelle.objects.create(
        jeton=uuid.uuid4().hex, reference_commande=commande.reference,
        montant=commande.total_ttc, devise=commande.devise)
    JournalPaiement.objects.create(
        resultat=JournalPaiement.REQUETE, reference_commande=commande.reference,
        montant_annonce=str(commande.total_ttc), devise_annoncee=commande.devise,
        detail=f"Session de paiement créée (transaction {tx.jeton[:8]}…)")
    return tx.jeton


def corps_notification(tx):
    """Corps JSON de la notification (toujours identique pour une même transaction)."""
    return json.dumps({
        "event_id": tx.event_id,
        "transaction": tx.jeton,
        "reference": tx.reference_commande,
        "montant": str(tx.montant),
        "devise": tx.devise,
        "statut": tx.statut,
        "date": tx.date_reponse.isoformat() if tx.date_reponse else "",
    }, sort_keys=True).encode("utf-8")


def envoyer_notification(tx):
    """Signe et « envoie » la notification au serveur de la boutique."""
    corps = corps_notification(tx)
    code, _ = notifications.recevoir(corps, notifications.signer(corps))
    TransactionPasserelle.objects.filter(pk=tx.pk).update(notification_envoyee=True)
    return code


def traiter_carte(jeton, numero_carte, perdre_notification=False):
    """
    Le client a validé le formulaire de la passerelle.
    Renvoie (transaction, deja_traitee).
    Le passage EN_ATTENTE -> PAYE/REFUSE est conditionnel : un double clic sur « Payer »
    ne produit qu'UNE transaction (le second clic trouve le statut déjà changé).
    """
    numero = "".join(ch for ch in (numero_carte or "") if ch.isdigit())
    resultat = TransactionPasserelle.PAYE if numero == CARTE_ACCEPTEE else TransactionPasserelle.REFUSE
    del numero, numero_carte   # on oublie immédiatement le numéro de carte

    with transaction.atomic():
        n = TransactionPasserelle.objects.filter(jeton=jeton, statut=TransactionPasserelle.EN_ATTENTE).update(
            statut=resultat, date_reponse=timezone.now(), event_id=f"evt_{uuid.uuid4().hex}")
    tx = TransactionPasserelle.objects.get(jeton=jeton)
    if n == 0:
        return tx, True
    if perdre_notification:
        log.warning("Notification PERDUE volontairement (simulation) pour %s", tx.reference_commande)
    else:
        envoyer_notification(tx)
    return tx, False


def interroger(reference_commande):
    """
    Rapprochement : la boutique demande à la passerelle « cette commande a-t-elle été payée ? ».
    Renvoie la transaction payée si elle existe, sinon None.
    """
    return TransactionPasserelle.objects.filter(
        reference_commande=reference_commande, statut=TransactionPasserelle.PAYE).order_by("date_reponse").first()
