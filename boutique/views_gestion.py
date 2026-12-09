"""
ESPACE DE GESTION (réservé au personnel : is_staff).
Sans connexion, toute page renvoie vers la page de connexion de l'administration.
"""
import json
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import notifications, passerelle, workflow
from .argent import lire_decimal, recap_tva
from .models import (Commande, Facture, JournalPaiement, MouvementStock, Produit, ReglagesSimulation,
                     TransactionPasserelle)
from .rapprochement import rapprocher


@staff_member_required
def tableau_de_bord(request):
    workflow.expirer_commandes_echues()
    commandes = Commande.objects.select_related("zone")
    statut = request.GET.get("statut")
    if statut:
        commandes = commandes.filter(statut=statut)
    compteurs = dict(Commande.objects.values_list("statut").annotate(n=Count("id")))
    return render(request, "boutique/gestion/tableau.html", {
        "commandes": commandes[:200], "statut": statut,
        "statuts": [(code, nom, compteurs.get(code, 0)) for code, nom in Commande.STATUTS],
        "reglages": ReglagesSimulation.get(),
        "alertes_stock": Produit.objects.filter(actif=True, stock__lte=3)})


@staff_member_required
def commande(request, reference):
    c = get_object_or_404(Commande, reference=reference)
    lignes = list(c.lignes.all())
    return render(request, "boutique/gestion/commande.html", {
        "c": c, "lignes": lignes, "recap": recap_tva(lignes), "appels_max": settings.COD_APPELS_MAX,
        "transitions": workflow.TRANSITIONS.get(c.statut, set()),
        "documents": c.documents.all(), "mouvements": c.mouvements.select_related("produit"),
        "journal": JournalPaiement.objects.filter(reference_commande=c.reference)[:30],
        "transactions": TransactionPasserelle.objects.filter(reference_commande=c.reference)})


@staff_member_required
@require_POST
def action(request, reference):
    """Un seul point d'entrée pour tous les boutons de la fiche commande."""
    c = get_object_or_404(Commande, reference=reference)
    act = request.POST.get("action")
    auteur = request.user.username
    motif = (request.POST.get("motif") or "").strip()
    intact = request.POST.get("intact", "1") == "1"
    try:
        if act == "confirmer":
            workflow.confirmer_par_appel(c, auteur, motif)
            messages.success(request, "Appel confirmé : commande en préparation.")
        elif act == "sans_reponse":
            c = workflow.appel_sans_reponse(c, auteur)
            if c.statut == Commande.ANNULEE:
                messages.warning(request, f"{c.nb_appels_sans_reponse} appels sans réponse : commande annulée, stock libéré.")
            else:
                messages.info(request, f"Appel sans réponse noté ({c.nb_appels_sans_reponse}).")
        elif act == "preparer":
            workflow.preparer(c, auteur)
            messages.success(request, "Commande en préparation.")
        elif act == "expedier":
            workflow.expedier(c, auteur)
            messages.success(request, "Commande expédiée (bon de livraison disponible).")
        elif act == "livrer":
            montant = None
            if c.mode_paiement == Commande.COD:
                montant = lire_decimal(request.POST.get("montant_encaisse", ""))
                if montant < 0:
                    raise ValueError("Montant encaissé négatif.")
            c = workflow.livrer(c, montant, auteur)
            if c.ecart_caisse:
                messages.warning(request, f"Livrée. Écart de caisse noté : {c.ecart_caisse} TND (facture inchangée).")
            else:
                messages.success(request, "Livrée. Paiement enregistré, facture émise.")
        elif act == "annuler":
            workflow.annuler(c, motif or "Annulation par la boutique", auteur)
            messages.success(request, "Commande annulée.")
        elif act == "retourner":
            workflow.retourner(c, motif or "Refus / retour du colis", intact, auteur)
            messages.success(request, "Commande retournée.")
        elif act == "retour_partiel":
            quantites = {k.split("_", 1)[1]: v for k, v in request.POST.items()
                         if k.startswith("rendre_") and v.strip() not in ("", "0")}
            _, avoir = workflow.retour_partiel(c, quantites, motif or "Retour partiel", intact, auteur)
            messages.success(request, f"Retour partiel enregistré. Avoir {avoir.numero if avoir else '—'}.")
        else:
            messages.error(request, "Action inconnue.")
    except (workflow.TransitionInterdite, ValueError) as e:
        messages.error(request, f"Refusé : {e}")
    return redirect("gestion_commande", reference)


@staff_member_required
def caisse(request):
    """État de caisse du jour : espèces dues / remises par le livreur, et écarts."""
    try:
        jour = datetime.strptime(request.GET.get("jour", ""), "%Y-%m-%d").date()
    except ValueError:
        jour = timezone.localdate()
    # Bornes de la journée calculées en Python (MySQL de XAMPP n'a pas les tables de fuseaux horaires).
    debut = timezone.make_aware(datetime.combine(jour, time.min))
    livrees = (Commande.objects.filter(mode_paiement=Commande.COD, statut__in=[Commande.LIVREE, Commande.RETOURNEE],
                                       montant_encaisse__isnull=False, historique__nouveau=Commande.LIVREE,
                                       historique__date__gte=debut, historique__date__lt=debut + timedelta(days=1))
               .values_list("id", flat=True))
    livrees = Commande.objects.filter(pk__in=list(livrees))
    totaux = livrees.aggregate(du=Sum("total_ttc"), encaisse=Sum("montant_encaisse"), ecart=Sum("ecart_caisse"))
    return render(request, "boutique/gestion/caisse.html", {"jour": jour, "livrees": livrees, "totaux": totaux})


@staff_member_required
@require_POST
def lancer_rapprochement(request):
    for ligne in rapprocher():
        messages.info(request, ligne)
    return redirect(request.POST.get("suivant") or "gestion")


@staff_member_required
@require_POST
def basculer_panne(request):
    r = ReglagesSimulation.get()
    r.passerelle_en_panne = not r.passerelle_en_panne
    r.save()
    messages.warning(request, "Passerelle de paiement : " + ("EN PANNE (simulation)." if r.passerelle_en_panne else "rétablie."))
    return redirect("gestion")


@staff_member_required
def journal(request):
    return render(request, "boutique/gestion/journal.html", {
        "journal": JournalPaiement.objects.all()[:300],
        "mouvements": MouvementStock.objects.select_related("produit", "commande")[:300]})


@staff_member_required
def factures(request):
    return render(request, "boutique/gestion/factures.html", {"documents": Facture.objects.select_related("commande")})


@staff_member_required
@require_POST
def outil_notification(request, reference):
    """
    Outils de test : ils envoient au point de
    réception des notifications les mêmes messages qu'un attaquant ou qu'une passerelle qui se répète.
    """
    c = get_object_or_404(Commande, reference=reference)
    tx = TransactionPasserelle.objects.filter(reference_commande=c.reference).exclude(event_id="").first()
    if tx is None:
        messages.error(request, "Aucune transaction passerelle traitée pour cette commande.")
        return redirect("gestion_commande", reference)
    corps = passerelle.corps_notification(tx)
    quoi = request.POST.get("quoi")
    if quoi == "rejouer":
        code, rep = notifications.recevoir(corps, notifications.signer(corps))
        titre = "Notification rejouée"
    elif quoi == "signature":
        code, rep = notifications.recevoir(corps, "0" * 64)
        titre = "Signature invalide"
    elif quoi == "montant":
        d = json.loads(corps)
        d["montant"] = str((Decimal(d["montant"]) - Decimal("1.000")).quantize(Decimal("0.001")))
        d["event_id"] = f"evt_{uuid.uuid4().hex}"
        faux = json.dumps(d, sort_keys=True).encode()
        code, rep = notifications.recevoir(faux, notifications.signer(faux))
        titre = "Montant modifié"
    else:
        return redirect("gestion_commande", reference)
    messages.info(request, f"{titre} : réponse HTTP {code} « {rep} ». Voir le journal ci-dessous.")
    return redirect("gestion_commande", reference)
