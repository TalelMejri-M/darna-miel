"""
Pages de la passerelle de paiement en mode test.
Elles représentent le site de la banque / de l'opérateur : la boutique n'y a pas accès
et ne voit jamais le numéro de carte. Mode test : aucun argent n'est débité.
"""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import passerelle
from .forms import PasserelleCarteForm
from .models import TransactionPasserelle


def page(request, jeton):
    tx = get_object_or_404(TransactionPasserelle, jeton=jeton)
    return render(request, "boutique/passerelle/page.html", {
        "tx": tx, "form": PasserelleCarteForm(),
        "retour": reverse("retour_paiement", args=[tx.reference_commande])})


@require_POST
def payer(request, jeton):
    tx = get_object_or_404(TransactionPasserelle, jeton=jeton)
    form = PasserelleCarteForm(request.POST)
    if not form.is_valid():
        return render(request, "boutique/passerelle/page.html", {
            "tx": tx, "form": form, "retour": reverse("retour_paiement", args=[tx.reference_commande])})
    tx, deja = passerelle.traiter_carte(jeton, form.cleaned_data["numero"],
                                        perdre_notification=form.cleaned_data["perdre_notification"])
    if deja:
        messages.info(request, "Ce paiement a déjà été traité par la passerelle (double clic ignoré).")
    elif tx.statut == TransactionPasserelle.REFUSE:
        messages.error(request, "Paiement refusé par la banque (carte de test refusée). Aucun montant n'a été "
                                "débité. Vous pouvez réessayer avec une autre carte.")
    # Retour du navigateur vers la boutique : cette page n'enregistre rien, seule la notification compte.
    return redirect("retour_paiement", tx.reference_commande)
