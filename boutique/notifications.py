"""
CÔTÉ BOUTIQUE : réception des notifications de paiement (webhook).

Contrôles faits sur CHAQUE notification :
1. signature HMAC-SHA256, comparée en TEMPS CONSTANT (hmac.compare_digest) ;
2. la commande existe ;
3. montant ET devise identiques au total figé de la commande ;
4. idempotence : un même event_id n'est traité qu'une fois (table NotificationTraitee, champ UNIQUE) ;
5. statut actuel compatible (une commande annulée n'est jamais réactivée).

Une notification rejetée est journalisée, mais l'appelant ne reçoit qu'un
message neutre (« refusé ») : on n'explique pas l'erreur à un éventuel fraudeur.
"""
import hashlib
import hmac
import json
import logging
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction

from . import workflow
from .models import Commande, JournalPaiement, NotificationTraitee

log = logging.getLogger("boutique.paiement")


def signer(corps: bytes) -> str:
    """Signature = HMAC-SHA256(secret partagé, corps brut), en hexadécimal."""
    return hmac.new(settings.PASSERELLE_SECRET_HMAC.encode(), corps, hashlib.sha256).hexdigest()


def signature_valide(corps: bytes, signature: str) -> bool:
    # compare_digest prend toujours le même temps : on ne peut pas deviner la signature
    # caractère par caractère en mesurant le temps de réponse.
    return hmac.compare_digest(signer(corps), signature or "")


def _journal(resultat, donnees=None, detail=""):
    d = donnees or {}
    JournalPaiement.objects.create(
        resultat=resultat, detail=detail[:250],
        event_id=str(d.get("event_id", ""))[:64], reference_commande=str(d.get("reference", ""))[:30],
        statut_annonce=str(d.get("statut", ""))[:20], montant_annonce=str(d.get("montant", ""))[:30],
        devise_annoncee=str(d.get("devise", ""))[:10])
    niveau = logging.INFO if resultat in (JournalPaiement.ACCEPTEE, JournalPaiement.DOUBLON) else logging.WARNING
    log.log(niveau, "Notification %s : %s ref=%s event=%s %s", resultat, d.get("statut", ""),
            d.get("reference", ""), d.get("event_id", ""), detail)


def recevoir(corps: bytes, signature: str, source="notification"):
    """
    Traite une notification. Renvoie (code_http, texte_reponse).
    200 = bien reçu (y compris un doublon) ; 400 = refusé (sans explication).
    """
    REFUS = (400, "refuse")

    # 1. Signature
    if not signature_valide(corps, signature):
        _journal(JournalPaiement.REJETEE_SIGNATURE, detail="Signature HMAC invalide")
        return REFUS

    try:
        d = json.loads(corps.decode("utf-8"))
        event_id, reference, statut = str(d["event_id"]), str(d["reference"]), str(d["statut"])
        montant, devise = Decimal(str(d["montant"])), str(d["devise"])
    except (ValueError, KeyError, InvalidOperation, UnicodeDecodeError):
        _journal(JournalPaiement.REJETEE_INCONNUE, detail="Corps illisible")
        return REFUS

    # 2. Commande connue
    commande = Commande.objects.filter(reference=reference, mode_paiement=Commande.CARTE).first()
    if commande is None:
        _journal(JournalPaiement.REJETEE_INCONNUE, d, "Référence de commande inconnue")
        return REFUS

    # 3. Montant et devise
    if montant != commande.total_ttc or devise != commande.devise:
        _journal(JournalPaiement.REJETEE_MONTANT, d,
                 f"ALERTE : attendu {commande.total_ttc} {commande.devise}, reçu {montant} {devise}")
        return REFUS

    # 4 et 5. Idempotence + statut, dans une seule transaction avec la commande verrouillée.
    try:
        with transaction.atomic():
            NotificationTraitee.objects.create(event_id=event_id)   # UNIQUE : échoue si déjà traité
            c = Commande.objects.select_for_update().get(pk=commande.pk)
            if statut == "PAYE":
                fait = workflow.appliquer_paiement_carte(c, d.get("transaction", ""), source)
            elif statut == "REFUSE":
                fait = workflow.noter_refus_carte(c, d.get("transaction", ""))
            else:
                fait = None
            if fait is None:
                _journal(JournalPaiement.IGNOREE, d, f"Statut actuel {c.statut} : aucun changement")
            else:
                _journal(JournalPaiement.ACCEPTEE, d, f"Commande {fait} ({source})")
    except IntegrityError:
        _journal(JournalPaiement.DOUBLON, d, "Déjà traitée : rien de plus (idempotence)")
        return 200, "deja recu"
    return 200, "ok"
