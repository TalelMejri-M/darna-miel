"""E-mails envoyés au client. En local, ils s'affichent dans la console (fenêtre noire)."""
from django.core.mail import send_mail

from .argent import format_tnd


def _envoyer(sujet, corps, destinataire):
    send_mail(f"[Darna Miel] {sujet}", corps + "\n\nÀ très bientôt,\nL'équipe Darna Miel",
              None, [destinataire], fail_silently=True)


def commande_recue(c):
    if c.mode_paiement == c.COD:
        suite = ("Paiement à la livraison : nous allons vous appeler pour confirmer votre adresse. "
                 f"Montant à remettre au livreur : {format_tnd(c.total_ttc)}.")
    else:
        suite = "Paiement par carte : votre commande sera confirmée dès réception du paiement."
    _envoyer(f"Commande {c.reference} reçue", f"Bonjour {c.nom_complet},\n\nNous avons bien reçu votre commande "
             f"{c.reference} (total {format_tnd(c.total_ttc)}).\n{suite}", c.email)


def paiement_confirme(c, facture):
    _envoyer(f"Paiement confirmé - {c.reference}", f"Bonjour {c.nom_complet},\n\nVotre paiement de "
             f"{format_tnd(c.total_ttc)} est confirmé. Facture n° {facture.numero}.", c.email)


def commande_expediee(c):
    _envoyer(f"Commande {c.reference} expédiée", f"Bonjour {c.nom_complet},\n\nVotre colis est chez le livreur.", c.email)
