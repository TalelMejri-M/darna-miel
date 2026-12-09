"""Pages publiques de la boutique : catalogue, panier, commande, compte client, pages légales."""
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.conf import settings
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import emails, notifications, passerelle, workflow
from .argent import format_tnd, recap_tva, totaliser
from .forms import CommandeForm, ConnexionForm, ContactForm, InscriptionForm
from .models import Categorie, Commande, Facture, MessageContact, Produit, ReglagesSimulation, ZoneLivraison
from .panier import Panier
from .stock import StockInsuffisant

SESSION_COMMANDES = "mes_commandes"   # références des commandes passées dans ce navigateur (invités)


# -----------------------------------------------------------------------------
# Catalogue
# -----------------------------------------------------------------------------
def _grouper(produits):
    """Une seule carte par miel : ses formats (250 g, 500 g, 1 kg) deviennent des boutons.

    Renvoie une liste de {"p": format choisi par défaut, "variantes": tous les formats}.
    Le format par défaut est le 500 g s'il est en stock, sinon le premier format en stock.
    """
    groupes = {}
    for p in produits:
        groupes.setdefault((p.categorie_id, p.nom), []).append(p)
    resultat = []
    for variantes in groupes.values():
        variantes.sort(key=lambda v: v.prix_ht)
        en_stock = [v for v in variantes if v.disponible > 0]
        choix = next((v for v in en_stock if v.format == "500 g"), None) or (en_stock or variantes)[0]
        resultat.append({"p": choix, "variantes": variantes})
    return resultat


def accueil(request):
    produits = Produit.objects.filter(actif=True).select_related("categorie")
    # Sur l'accueil, les miels d'abord, puis les coffrets et accessoires.
    groupes = sorted(_grouper(produits), key=lambda g: g["p"].categorie.slug != "miel")[:6]
    return render(request, "boutique/accueil.html", {"groupes": groupes, "zones": ZoneLivraison.objects.all()})


def catalogue(request):
    produits = Produit.objects.filter(actif=True).select_related("categorie")
    categorie = None
    if request.GET.get("categorie"):
        categorie = get_object_or_404(Categorie, slug=request.GET["categorie"])
        produits = produits.filter(categorie=categorie)
    q = request.GET.get("q", "").strip()
    if q:
        produits = produits.filter(Q(nom__icontains=q) | Q(description__icontains=q) | Q(reference__icontains=q))
    return render(request, "boutique/catalogue.html", {
        "groupes": _grouper(produits), "categories": Categorie.objects.all(), "categorie": categorie, "q": q})


def produit(request, slug):
    p = get_object_or_404(Produit, slug=slug, actif=True)
    formats = list(Produit.objects.filter(actif=True, nom=p.nom).order_by("prix_ht"))
    variantes = [v for v in formats if v.pk != p.pk]
    autres = Produit.objects.filter(actif=True).exclude(nom=p.nom).select_related("categorie")
    suggestions = sorted(_grouper(autres), key=lambda g: g["p"].categorie_id != p.categorie_id)[:3]
    return render(request, "boutique/produit.html", {"p": p, "formats": formats, "variantes": variantes, "suggestions": suggestions})


# -----------------------------------------------------------------------------
# Panier (quantité > stock, zéro, négative, produit épuisé)
# -----------------------------------------------------------------------------
def _page_suivante(request):
    """Page où revenir après l'ajout au panier : seulement une adresse de CE site
    (sinon un lien piégé pourrait renvoyer le client vers un faux site)."""
    suivant = request.POST.get("suivant")
    if suivant and url_has_allowed_host_and_scheme(suivant, allowed_hosts={request.get_host()},
                                                    require_https=request.is_secure()):
        return suivant
    return "panier"


def _lire_quantite(texte):
    try:
        return int(texte)
    except (TypeError, ValueError):
        return None


@require_POST
def panier_modifier(request, produit_id):
    # Sur les cartes du catalogue, le client choisit le format avec un bouton « variante ».
    variante = _lire_quantite(request.POST.get("variante"))
    p = get_object_or_404(Produit, pk=variante or produit_id, actif=True)
    panier = Panier(request)
    q = _lire_quantite(request.POST.get("quantite"))
    ajouter = request.POST.get("mode") == "ajouter"
    if q is None or q < 0 or (ajouter and q == 0):
        messages.error(request, "Quantité invalide : indiquez un nombre entier positif.")
        return redirect(_page_suivante(request))
    nouvelle = panier.quantite(p.pk) + q if ajouter else q
    if nouvelle > 0 and p.disponible <= 0:
        messages.error(request, f"« {p.nom} {p.format} » est épuisé.")
    elif nouvelle > p.disponible:
        messages.error(request, f"Stock insuffisant : il ne reste que {p.disponible} « {p.nom} {p.format} ».")
    else:
        panier.definir(p.pk, nouvelle)
        if nouvelle == 0:
            messages.info(request, f"« {p.nom} {p.format} » retiré du panier.")
        else:
            messages.success(request, f"Panier mis à jour : {p.nom} {p.format} × {nouvelle}.")
    return redirect(_page_suivante(request)) if ajouter else redirect("panier")


def panier(request):
    pan = Panier(request)
    zone = ZoneLivraison.objects.filter(pk=request.GET.get("zone")).first() or ZoneLivraison.objects.first()
    lignes = workflow.calculer_lignes(pan.comme_dict(), zone)
    ht, tva, ttc = totaliser(lignes)
    return render(request, "boutique/panier.html", {
        "lignes": lignes, "total_ht": ht, "total_tva": tva, "total_ttc": ttc, "recap": recap_tva(lignes),
        "zones": ZoneLivraison.objects.all(), "zone": zone})


# -----------------------------------------------------------------------------
# Commande (paiement à la livraison ou par carte)
# -----------------------------------------------------------------------------
def _memoriser_commande(request, commande):
    refs = request.session.get(SESSION_COMMANDES, [])
    if commande.reference not in refs:
        refs.append(commande.reference)
        request.session[SESSION_COMMANDES] = refs


def _peut_voir(request, commande):
    u = request.user
    return (u.is_staff or (u.is_authenticated and commande.client_id == u.id)
            or commande.reference in request.session.get(SESSION_COMMANDES, []))


def commander(request):
    pan = Panier(request)
    if pan.nombre_articles() == 0:
        messages.error(request, "Votre panier est vide.")
        return redirect("panier")

    initial = {}
    if request.user.is_authenticated:
        u = request.user
        initial = {"nom_complet": u.get_full_name(), "email": u.email}
        profil = getattr(u, "profil", None)
        if profil:
            initial.update(telephone=profil.telephone, adresse=profil.adresse, ville=profil.ville, zone=profil.zone)

    form = CommandeForm(request.POST or None, initial=initial)
    zone = None
    if form.is_bound and form.is_valid():
        d = form.cleaned_data
        mode = d["mode_paiement"]
        zone = d["zone"]
        if mode == Commande.CARTE and ReglagesSimulation.get().passerelle_en_panne:
            # La passerelle ne répond pas -> message clair, panier conservé, proposition du COD.
            messages.error(request, "Le paiement par carte est momentanément indisponible (la passerelle ne "
                                    "répond pas). Votre panier est conservé : vous pouvez choisir le paiement "
                                    "à la livraison.")
        else:
            try:
                commande, deja = workflow.creer_commande(
                    pan.comme_dict(), d, mode, d["cle_idempotence"],
                    client=request.user if request.user.is_authenticated else None)
            except StockInsuffisant as e:
                messages.error(request, f"Désolé, « {e.produit.nom} {e.produit.format} » n'est plus disponible "
                                        f"dans la quantité demandée. Modifiez votre panier.")
                return redirect("panier")
            except workflow.CommandeRefusee as e:
                messages.error(request, str(e))
            else:
                _memoriser_commande(request, commande)
                pan.vider()
                if deja:
                    messages.info(request, "Cette commande a déjà été enregistrée (double clic ignoré).")
                if commande.mode_paiement == Commande.CARTE and commande.statut == Commande.VALIDEE:
                    return _vers_passerelle(request, commande)
                return redirect("commande_detail", commande.reference)
    elif form.is_bound:
        zone = ZoneLivraison.objects.filter(pk=request.POST.get("zone")).first()

    zone = zone or initial.get("zone") or ZoneLivraison.objects.first()
    lignes = workflow.calculer_lignes(pan.comme_dict(), zone)
    ht, tva, ttc = totaliser(lignes)
    # Totaux pour chaque zone : le petit script de la page change l'affichage quand on change de zone.
    totaux_zones = []
    for z in ZoneLivraison.objects.all():
        lz = workflow.calculer_lignes(pan.comme_dict(), z)
        zht, ztva, zttc = totaliser(lz)
        totaux_zones.append({"id": z.pk, "frais": format_tnd(lz[-1].montant_ttc), "ht": format_tnd(zht),
                             "tva": format_tnd(ztva), "ttc": format_tnd(zttc),
                             "cod_refus": workflow.verifier_cod(z, zttc) or ""})
    return render(request, "boutique/commander.html", {
        "form": form, "lignes": lignes, "total_ht": ht, "total_tva": tva, "total_ttc": ttc,
        "zone": zone, "cod_max": settings.COD_MONTANT_MAX, "cod_refus": workflow.verifier_cod(zone, ttc),
        "totaux_zones": totaux_zones, "expiration": settings.COMMANDE_EXPIRATION_MINUTES})


def _vers_passerelle(request, commande):
    try:
        jeton = passerelle.creer_session(commande)
    except passerelle.PasserelleIndisponible:
        messages.error(request, "La passerelle de paiement ne répond pas. Réessayez plus tard ou contactez-nous "
                                "pour passer en paiement à la livraison.")
        return redirect("commande_detail", commande.reference)
    return redirect("passerelle_page", jeton)


def commande_detail(request, reference):
    c = get_object_or_404(Commande, reference=reference)
    if not _peut_voir(request, c):
        raise Http404
    if c.est_expiree_en_theorie:
        workflow.expirer_commandes_echues()
        c.refresh_from_db()
    lignes = list(c.lignes.all())
    return render(request, "boutique/commande_detail.html", {
        "c": c, "lignes": lignes, "recap": recap_tva(lignes), "facture": Facture.objects.filter(commande_facturee=c).first(),
        "avoirs": c.documents.filter(type=Facture.AVOIR), "retour_passerelle": request.GET.get("retour") == "1"})


@require_POST
def payer(request, reference):
    """Nouvelle tentative de paiement par carte (après un refus), tant que la réservation dure."""
    c = get_object_or_404(Commande, reference=reference, mode_paiement=Commande.CARTE)
    if not _peut_voir(request, c):
        raise Http404
    if c.est_expiree_en_theorie:
        workflow.expirer_commandes_echues()
        c.refresh_from_db()
    if c.statut != Commande.VALIDEE:
        messages.error(request, "Cette commande ne peut plus être payée.")
        return redirect("commande_detail", c.reference)
    return _vers_passerelle(request, c)


def retour_paiement(request, reference):
    """
    Page de RETOUR du navigateur après la passerelle. Elle n'enregistre RIEN :
    seule la notification serveur (signée) peut marquer la commande payée.
    """
    return redirect(f"/commande/{reference}/?retour=1")


@csrf_exempt     # appelé par le serveur de la passerelle, pas par un formulaire du site
@require_POST
def notification_paiement(request):
    code, texte = notifications.recevoir(request.body, request.headers.get("X-Signature", ""))
    return HttpResponse(texte, status=code, content_type="text/plain")


def facture(request, numero):
    f = get_object_or_404(Facture, numero=numero)
    if not _peut_voir(request, f.commande):
        raise Http404
    lignes = list(f.lignes.all())
    return render(request, "boutique/facture.html", {"f": f, "lignes": lignes, "recap": recap_tva(lignes)})


# -----------------------------------------------------------------------------
# Compte client
# -----------------------------------------------------------------------------
def inscription(request):
    form = InscriptionForm(request.POST or None)
    if form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Bienvenue ! Votre compte est créé.")
        return redirect("mes_commandes")
    return render(request, "registration/inscription.html", {"form": form})


class ConnexionView(LoginView):
    """Connexion avec limitation des essais répétés (5 échecs -> blocage 15 minutes)."""
    form_class = ConnexionForm
    template_name = "registration/login.html"

    def _cle(self):
        ident = (self.request.POST.get("username") or "").lower()[:150]
        return f"echecs-connexion:{self.request.META.get('REMOTE_ADDR')}:{ident}"

    def post(self, request, *args, **kwargs):
        if cache.get(self._cle(), 0) >= settings.CONNEXION_ESSAIS_MAX:
            messages.error(request, "Trop d'essais. Réessayez dans 15 minutes ou utilisez « mot de passe oublié ».")
            return self.get(request, *args, **kwargs)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        cle = self._cle()
        cache.set(cle, cache.get(cle, 0) + 1, settings.CONNEXION_BLOCAGE_SECONDES)
        return super().form_invalid(form)

    def form_valid(self, form):
        cache.delete(self._cle())
        return super().form_valid(form)


@login_required
def mes_commandes(request):
    return render(request, "boutique/mes_commandes.html", {"commandes": request.user.commandes.all()})


# -----------------------------------------------------------------------------
# Pages légales et contact
# -----------------------------------------------------------------------------
def page(request, nom):
    gabarits = {"cgv": "cgv", "mentions-legales": "mentions", "confidentialite": "confidentialite", "livraison": "livraison"}
    if nom not in gabarits:
        raise Http404
    return render(request, f"boutique/pages/{gabarits[nom]}.html", {
        "zones": ZoneLivraison.objects.all(), "cod_max": settings.COD_MONTANT_MAX,
        "expiration": settings.COMMANDE_EXPIRATION_MINUTES, "appels_max": settings.COD_APPELS_MAX})


def contact(request):
    form = ContactForm(request.POST or None)
    if form.is_valid():
        MessageContact.objects.create(**form.cleaned_data)
        emails._envoyer(f"Contact : {form.cleaned_data['sujet']}",
                        f"De {form.cleaned_data['nom']} <{form.cleaned_data['email']}>\n\n{form.cleaned_data['message']}",
                        "contact@darna-miel.example")
        messages.success(request, "Merci, votre message a bien été envoyé. Réponse sous 48 h.")
        return redirect("contact")
    return render(request, "boutique/pages/contact.html", {"form": form})
