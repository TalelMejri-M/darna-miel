"""
Cycle de vie d'une commande : création, statuts et transitions permises.

Règle : on ne change de statut que si la commande
est bien dans le statut de départ attendu ; sinon on REFUSE. Cela empêche par
exemple qu'une notification en retard réactive une commande annulée.
"""
import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import emails, stock
from .argent import calculer_ligne, format_tnd, totaliser
from .factures import emettre_avoir, emettre_facture
from .models import AppelClient, Commande, HistoriqueStatut, LigneCommande, Paiement, Produit

log = logging.getLogger("boutique.commandes")
C = Commande

# Passages permis (statut actuel -> statuts suivants possibles). Tout le reste est refusé.
TRANSITIONS = {
    C.A_CONFIRMER: {C.EN_PREPARATION, C.ANNULEE},
    C.VALIDEE: {C.PAYEE, C.EXPIREE, C.ANNULEE},
    C.PAYEE: {C.EN_PREPARATION, C.ANNULEE},
    C.EXPIREE: {C.PAYEE, C.REMBOURSEE},       # seulement via la règle « paiement tardif »
    C.EN_PREPARATION: {C.EXPEDIEE, C.ANNULEE},
    C.EXPEDIEE: {C.LIVREE, C.RETOURNEE},
    C.LIVREE: {C.RETOURNEE},
    C.ANNULEE: set(),
    C.RETOURNEE: set(),
    C.REMBOURSEE: set(),
}


class TransitionInterdite(Exception):
    pass


class CommandeRefusee(Exception):
    """Commande impossible (COD non autorisé, panier vide…). Le message est montré au client."""


# -----------------------------------------------------------------------------
# Outils internes
# -----------------------------------------------------------------------------
def _verrouiller(commande):
    """Relit la commande en la verrouillant (SELECT ... FOR UPDATE) jusqu'à la fin de la transaction."""
    return Commande.objects.select_for_update().get(pk=commande.pk)


def _changer(commande, nouveau, note="", auteur="système"):
    """Change le statut si le passage est permis, et garde une trace."""
    ancien = commande.statut
    if nouveau not in TRANSITIONS.get(ancien, set()):
        raise TransitionInterdite(
            f"Passage interdit : {commande.get_statut_display()} → {dict(C.STATUTS)[nouveau]}")
    commande.statut = nouveau
    commande.save(update_fields=["statut"])
    HistoriqueStatut.objects.create(commande=commande, ancien=ancien, nouveau=nouveau, note=note[:250], auteur=auteur)
    log.info("Commande %s : %s -> %s (%s)", commande.reference, ancien, nouveau, note)


def _paiement_courant(commande):
    return commande.paiements.order_by("-id").first()


# -----------------------------------------------------------------------------
# Création de la commande
# -----------------------------------------------------------------------------
def calculer_lignes(panier, zone):
    """
    panier = {produit_id: quantité}. Les prix sont relus dans la base (jamais dans le navigateur).
    Renvoie une liste de LigneCommande NON enregistrées (la dernière = livraison).
    """
    lignes = []
    produits = Produit.objects.in_bulk(list(panier.keys()))
    for pid, qte in panier.items():
        p = produits.get(int(pid))
        if p is None or not p.actif:
            continue
        ht, tva, ttc = calculer_ligne(p.prix_ht, qte, p.taux_tva)
        lignes.append(LigneCommande(produit=p, reference=p.reference, libelle=f"{p.nom} {p.format}".strip(),
                                    quantite=qte, prix_unitaire_ht=p.prix_ht, taux_tva=p.taux_tva,
                                    montant_ht=ht, montant_tva=tva, montant_ttc=ttc))
    if lignes and zone is not None:
        ht, tva, ttc = calculer_ligne(zone.frais_ht, 1, zone.taux_tva)
        lignes.append(LigneCommande(produit=None, reference="LIVRAISON", libelle=f"Livraison - {zone.nom}",
                                    quantite=1, prix_unitaire_ht=zone.frais_ht, taux_tva=zone.taux_tva,
                                    montant_ht=ht, montant_tva=tva, montant_ttc=ttc))
    return lignes


def verifier_cod(zone, total_ttc):
    """Renvoie un message d'erreur si le COD n'est pas autorisé, sinon None."""
    if not zone.cod_autorise:
        return f"Le paiement à la livraison n'est pas disponible pour la zone {zone.nom}."
    if total_ttc > settings.COD_MONTANT_MAX:
        return (f"Le paiement à la livraison est limité à {format_tnd(settings.COD_MONTANT_MAX)} "
                f"(votre total : {format_tnd(total_ttc)}). Choisissez la carte bancaire.")
    return None


def creer_commande(panier, infos, mode, cle_idempotence, client=None):
    """
    Crée la commande, fige les totaux, réserve le stock, enregistre le paiement.
    Tout se fait dans UNE transaction : si le stock manque, rien n'est créé.
    Renvoie (commande, deja_existante).
    """
    # Double clic : la même clé renvoie la commande déjà créée.
    existante = Commande.objects.filter(cle_idempotence=cle_idempotence).first()
    if existante:
        return existante, True

    expirer_commandes_echues()   # libère d'abord le stock des commandes carte abandonnées

    zone = infos["zone"]
    lignes = calculer_lignes(panier, zone)
    if not any(l.produit_id for l in lignes):
        raise CommandeRefusee("Votre panier est vide.")
    total_ht, total_tva, total_ttc = totaliser(lignes)
    if mode == C.COD:
        erreur = verifier_cod(zone, total_ttc)
        if erreur:
            raise CommandeRefusee(erreur)

    try:
        with transaction.atomic():
            # On verrouille D'ABORD les produits (toujours dans le même ordre, par id).
            # Sans cela, deux acheteurs simultanés peuvent se bloquer mutuellement (deadlock
            # MySQL) : l'insertion des lignes pose un verrou partagé sur le produit, puis
            # chacun attend l'autre pour modifier ce même produit. Les autres acheteurs
            # attendent ici leur tour, puis trouvent le stock à jour.
            list(Produit.objects.select_for_update().filter(pk__in=[l.produit_id for l in lignes if l.produit_id])
                 .order_by("pk").values_list("pk", flat=True))
            commande = Commande.objects.create(
                cle_idempotence=cle_idempotence, client=client,
                nom_complet=infos["nom_complet"], email=infos["email"], telephone=infos["telephone"],
                adresse=infos["adresse"], ville=infos["ville"], zone=zone, mode_paiement=mode,
                statut=C.A_CONFIRMER if mode == C.COD else C.VALIDEE,
                total_ht=total_ht, total_tva=total_tva, total_ttc=total_ttc, devise=settings.DEVISE,
                echeance=None if mode == C.COD else timezone.now() + timedelta(minutes=settings.COMMANDE_EXPIRATION_MINUTES),
            )
            for l in lignes:
                l.commande = commande
                l.save()
            stock.reserver(commande)   # lève StockInsuffisant -> tout est annulé
            Paiement.objects.create(commande=commande, mode=mode, montant=total_ttc, devise=settings.DEVISE,
                                    statut=Paiement.A_ENCAISSER if mode == C.COD else Paiement.EN_ATTENTE)
            HistoriqueStatut.objects.create(commande=commande, ancien="PANIER", nouveau=commande.statut,
                                            note="Commande validée par le client", auteur="client")
    except IntegrityError:
        # Deux requêtes avec la même clé au même instant : la base n'en garde qu'une.
        existante = Commande.objects.filter(cle_idempotence=cle_idempotence).first()
        if existante:
            return existante, True
        raise
    log.info("Commande %s créée (%s, %s TTC)", commande.reference, mode, total_ttc)
    transaction.on_commit(lambda: emails.commande_recue(commande))
    return commande, False


# -----------------------------------------------------------------------------
# Actions du personnel (espace de gestion)
# -----------------------------------------------------------------------------
@transaction.atomic
def confirmer_par_appel(commande, auteur="staff", note=""):
    """Paiement à la livraison : le client a confirmé au téléphone -> En préparation."""
    c = _verrouiller(commande)
    if c.statut != C.A_CONFIRMER:
        raise TransitionInterdite("Seule une commande « À confirmer » peut être confirmée par appel.")
    AppelClient.objects.create(commande=c, resultat=AppelClient.CONFIRME, note=note, auteur=auteur)
    _changer(c, C.EN_PREPARATION, "Client confirmé par téléphone", auteur)
    return c


@transaction.atomic
def appel_sans_reponse(commande, auteur="staff"):
    """COD : appel sans réponse. Au bout de COD_APPELS_MAX appels -> annulation automatique."""
    c = _verrouiller(commande)
    if c.statut != C.A_CONFIRMER:
        raise TransitionInterdite("Les appels ne concernent que les commandes « À confirmer ».")
    c.nb_appels_sans_reponse += 1
    c.save(update_fields=["nb_appels_sans_reponse"])
    AppelClient.objects.create(commande=c, resultat=AppelClient.SANS_REPONSE,
                               note=f"Appel n°{c.nb_appels_sans_reponse}", auteur=auteur)
    if c.nb_appels_sans_reponse >= settings.COD_APPELS_MAX:
        _annuler(c, f"Client injoignable après {c.nb_appels_sans_reponse} appels", auteur)
    return c


@transaction.atomic
def preparer(commande, auteur="staff"):
    """Carte payée -> En préparation."""
    c = _verrouiller(commande)
    if c.statut != C.PAYEE:
        raise TransitionInterdite("Seule une commande payée passe en préparation par ce bouton.")
    _changer(c, C.EN_PREPARATION, "Préparation du colis", auteur)
    return c


@transaction.atomic
def expedier(commande, auteur="staff"):
    c = _verrouiller(commande)
    _changer(c, C.EXPEDIEE, f"Remis au livreur ; à encaisser : "
             f"{format_tnd(c.total_ttc) if c.mode_paiement == C.COD else 'rien (déjà payé)'}", auteur)
    transaction.on_commit(lambda: emails.commande_expediee(c))
    return c


@transaction.atomic
def livrer(commande, montant_encaisse=None, auteur="staff"):
    """
    Paiement à la livraison : livraison + encaissement -> stock décompté, facture émise.
    Si le montant remis diffère du montant dû : l'écart est NOTÉ, la facture ne change pas.
    """
    c = _verrouiller(commande)
    if c.statut != C.EXPEDIEE:
        raise TransitionInterdite("Seule une commande expédiée peut être livrée.")
    note = "Livrée"
    if c.mode_paiement == C.COD:
        if montant_encaisse is None:
            raise ValueError("Indique le montant encaissé par le livreur.")
        montant_encaisse = Decimal(montant_encaisse)
        c.montant_encaisse = montant_encaisse
        c.ecart_caisse = montant_encaisse - c.total_ttc
        c.save(update_fields=["montant_encaisse", "ecart_caisse"])
        p = _paiement_courant(c)
        p.statut, p.date = Paiement.ENCAISSE, timezone.now()
        p.note = f"Encaissé {format_tnd(montant_encaisse)}"
        p.save()
        note = f"Livrée, encaissé {format_tnd(montant_encaisse)}"
        if c.ecart_caisse != 0:
            note += f" - ÉCART DE CAISSE {format_tnd(c.ecart_caisse)} (à enquêter)"
            log.warning("Écart de caisse sur %s : %s", c.reference, c.ecart_caisse)
    _changer(c, C.LIVREE, note, auteur)
    stock.decompter(c, "Livraison")
    if c.mode_paiement == C.COD:
        emettre_facture(c)   # COD : facture émise à la livraison encaissée
    return c


def _annuler(c, motif, auteur):
    """Annulation (c déjà verrouillée) : statut, stock, paiement, avoir si facture."""
    ancien = c.statut
    _changer(c, C.ANNULEE, motif, auteur)
    c.motif = motif[:200]
    c.save(update_fields=["motif"])
    stock.rendre_stock(c, note=f"Annulation : {motif}")
    p = _paiement_courant(c)
    if ancien in (C.PAYEE, C.EN_PREPARATION) and c.mode_paiement == C.CARTE and p and p.statut == Paiement.PAYE:
        # Remboursement simulé auprès de la passerelle + avoir.
        Paiement.objects.create(commande=c, mode=c.mode_paiement, statut=Paiement.REMBOURSE,
                                montant=-c.total_ttc, devise=c.devise, transaction_passerelle=p.transaction_passerelle,
                                note="Remboursement total (simulé)")
        emettre_avoir(c, f"Annulation : {motif}")
    elif p and p.statut in (Paiement.A_ENCAISSER, Paiement.EN_ATTENTE):
        p.statut = Paiement.ANNULE
        p.save(update_fields=["statut"])


@transaction.atomic
def annuler(commande, motif="Annulation demandée", auteur="staff"):
    c = _verrouiller(commande)
    _annuler(c, motif, auteur)
    return c


@transaction.atomic
def retourner(commande, motif="Retour", intact=True, auteur="staff"):
    """
    Retour total : refus à la livraison (depuis Expédiée) ou retour après livraison.
    Stock remis si le produit est intact ; avoir si une facture existe ; aucun encaissement.
    """
    c = _verrouiller(commande)
    _changer(c, C.RETOURNEE, motif, auteur)
    c.motif = motif[:200]
    c.save(update_fields=["motif"])
    stock.rendre_stock(c, intact=intact, note=f"Retour : {motif}")
    p = _paiement_courant(c)
    if p and p.statut in (Paiement.PAYE, Paiement.ENCAISSE):
        Paiement.objects.create(commande=c, mode=c.mode_paiement, statut=Paiement.REMBOURSE,
                                montant=-(c.montant_encaisse or c.total_ttc), devise=c.devise,
                                note="Remboursement du retour (simulé)")
    elif p and p.statut == Paiement.A_ENCAISSER:
        p.statut, p.note = Paiement.ANNULE, "Refus : rien encaissé"
        p.save(update_fields=["statut", "note"])
    emettre_avoir(c, f"Retour : {motif}")   # ne fait rien s'il n'y a pas de facture
    return c


@transaction.atomic
def retour_partiel(commande, quantites, motif="Retour partiel", intact=True, auteur="staff"):
    """quantites = {ligne_id: quantité rendue}. Avoir partiel + stock remis pour ces articles."""
    c = _verrouiller(commande)
    if c.statut != C.LIVREE:
        raise TransitionInterdite("Un retour partiel n'est possible que sur une commande livrée.")
    lignes = {l.id: l for l in c.lignes.all() if l.produit_id}
    propre = {}
    for lid, q in quantites.items():
        l = lignes.get(int(lid))
        q = int(q)
        if l is None or q <= 0:
            continue
        if q > l.quantite - l.quantite_retournee:
            raise ValueError(f"Quantité rendue trop grande pour {l.libelle}.")
        propre[l.id] = q
    if not propre:
        raise ValueError("Aucun article à retourner.")
    stock.remettre(c, quantites=propre, intact=intact, note=motif)
    for lid, q in propre.items():
        l = lignes[lid]
        l.quantite_retournee += q
        l.save(update_fields=["quantite_retournee"])
    avoir = emettre_avoir(c, motif, quantites=propre)
    c.retour_partiel = True
    c.save(update_fields=["retour_partiel"])
    if avoir:
        Paiement.objects.create(commande=c, mode=c.mode_paiement, statut=Paiement.REMBOURSE,
                                montant=avoir.total_ttc, devise=c.devise, note=f"Remboursement partiel ({avoir.numero})")
    HistoriqueStatut.objects.create(commande=c, ancien=c.statut, nouveau=c.statut,
                                    note=f"Retour partiel : {motif}", auteur=auteur)
    return c, avoir


# -----------------------------------------------------------------------------
# Expiration des commandes carte (abandon)
# -----------------------------------------------------------------------------
def expirer_commandes_echues():
    """Fait expirer les commandes carte dont l'échéance (15 min) est passée. Renvoie le nombre."""
    n = 0
    for cid in Commande.objects.filter(statut=C.VALIDEE, echeance__lte=timezone.now()).values_list("id", flat=True):
        with transaction.atomic():
            c = Commande.objects.select_for_update().get(pk=cid)
            if c.statut != C.VALIDEE or c.echeance > timezone.now():
                continue
            _changer(c, C.EXPIREE, "Délai de paiement dépassé : stock libéré", "système")
            stock.liberer(c, "Expiration")
            p = _paiement_courant(c)
            if p and p.statut in (Paiement.EN_ATTENTE, Paiement.REFUSE):
                Paiement.objects.create(commande=c, mode=c.mode_paiement, statut=Paiement.ANNULE,
                                        montant=c.total_ttc, devise=c.devise, note="Expiration")
            n += 1
    return n


# -----------------------------------------------------------------------------
# Paiement par carte confirmé (appelé uniquement après vérification de la notification)
# -----------------------------------------------------------------------------
def appliquer_paiement_carte(c, transaction_id, source):
    """
    c est déjà verrouillée. Règle pour le PAIEMENT TARDIF (commande expirée) :
    on réactive si le stock est encore disponible, sinon on rembourse.
    Renvoie un texte décrivant ce qui a été fait.
    """
    if c.statut == C.VALIDEE:
        _changer(c, C.PAYEE, f"Paiement confirmé ({source})", "passerelle")
    elif c.statut == C.EXPIREE:
        try:
            with transaction.atomic():
                stock.reserver(c)
                _changer(c, C.PAYEE, f"Paiement tardif accepté : stock encore disponible ({source})", "passerelle")
        except stock.StockInsuffisant:
            _changer(c, C.REMBOURSEE, f"Paiement tardif : stock épuisé, remboursement ({source})", "passerelle")
            Paiement.objects.create(commande=c, mode=C.CARTE, statut=Paiement.PAYE, montant=c.total_ttc,
                                    devise=c.devise, transaction_passerelle=transaction_id, note="Paiement tardif")
            Paiement.objects.create(commande=c, mode=C.CARTE, statut=Paiement.REMBOURSE, montant=-c.total_ttc,
                                    devise=c.devise, transaction_passerelle=transaction_id,
                                    note="Remboursement automatique (stock épuisé)")
            return "remboursée (paiement tardif, stock épuisé)"
    else:
        return None
    Paiement.objects.create(commande=c, mode=C.CARTE, statut=Paiement.PAYE, montant=c.total_ttc,
                            devise=c.devise, transaction_passerelle=transaction_id, note=f"Confirmé par {source}")
    stock.decompter(c, "Paiement carte confirmé")
    facture = emettre_facture(c)   # carte : facture à la confirmation du paiement
    transaction.on_commit(lambda: emails.paiement_confirme(c, facture))
    return "payée"


def noter_refus_carte(c, transaction_id):
    """Carte refusée : la commande reste « Validée », le client peut réessayer tant que la réservation dure."""
    if c.statut == C.VALIDEE:
        Paiement.objects.create(commande=c, mode=C.CARTE, statut=Paiement.REFUSE, montant=c.total_ttc,
                                devise=c.devise, transaction_passerelle=transaction_id, note="Carte refusée")
        HistoriqueStatut.objects.create(commande=c, ancien=c.statut, nouveau=c.statut,
                                        note="Tentative de paiement refusée par la banque", auteur="passerelle")
        return "refus noté"
    return None
