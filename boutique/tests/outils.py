"""Outils communs aux tests : données de départ et actions « comme un vrai client »."""
import re
import uuid
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from boutique.models import Categorie, Commande, Produit, TransactionPasserelle, ZoneLivraison
from boutique.zones import creer_zones

D = Decimal


class DonneesMixin:
    """Crée des zones, deux catégories, quelques produits et un compte staff."""

    def creer_donnees(self):
        creer_zones()
        self.zone_tunis = ZoneLivraison.objects.get(code="GRAND_TUNIS")
        self.zone_sud = ZoneLivraison.objects.get(code="SUD")
        miel = Categorie.objects.create(nom="Miel", slug="miel")
        acc = Categorie.objects.create(nom="Accessoires", slug="accessoires")
        self.thym = Produit.objects.create(reference="MIEL-THYM-500", nom="Miel de thym", slug="thym-500",
                                           categorie=miel, format="500 g", prix_ht=D("27.000"),
                                           taux_tva=D("7.00"), stock=10)
        self.cuillere = Produit.objects.create(reference="ACC-CUIL-01", nom="Cuillère", slug="cuillere",
                                               categorie=acc, format="1 pièce", prix_ht=D("6.000"),
                                               taux_tva=D("19.00"), stock=20)
        self.dernier = Produit.objects.create(reference="MIEL-SIDR-1000", nom="Miel de jujubier", slug="sidr-1000",
                                              categorie=miel, format="1 kg", prix_ht=D("82.000"),
                                              taux_tva=D("7.00"), stock=1)
        self.epuise = Produit.objects.create(reference="MIEL-EUCA-1000", nom="Miel d'eucalyptus", slug="euca-1000",
                                             categorie=miel, format="1 kg", prix_ht=D("37.000"),
                                             taux_tva=D("7.00"), stock=0)
        self.staff_user = User.objects.create_user("gerant", "gerant@example.com", "MotDePasseStaff-1", is_staff=True)
        self.staff = Client()
        self.staff.force_login(self.staff_user)

    # --- actions côté client -------------------------------------------------
    def ajouter(self, client, produit, quantite=1):
        return client.post(reverse("panier_modifier", args=[produit.pk]),
                           {"quantite": quantite, "mode": "ajouter", "suivant": "/panier/"})

    def infos(self, mode="COD", zone=None, cle=None):
        return {"nom_complet": "Amel Testeuse", "email": "amel@example.com", "telephone": "20123456",
                "adresse": "12 rue des Abeilles", "ville": "Tunis", "zone": (zone or self.zone_tunis).pk,
                "mode_paiement": mode, "accepte_cgv": "on", "cle_idempotence": cle or uuid.uuid4().hex}

    def commander(self, client, produit=None, quantite=1, mode="COD", zone=None, cle=None):
        """Ajoute au panier puis valide la commande. Renvoie (réponse, commande ou None)."""
        if produit is not None:
            self.ajouter(client, produit, quantite)
        rep = client.post(reverse("commander"), self.infos(mode, zone, cle))
        return rep, Commande.objects.order_by("-id").first()

    def jeton_passerelle(self, rep):
        """Récupère le jeton de session de la passerelle dans la redirection."""
        m = re.search(r"/paiement-securise/([0-9a-f]+)/", rep["Location"])
        return m.group(1)

    def payer(self, client, jeton, carte="4242 4242 4242 4242", perdre=False):
        donnees = {"numero": carte, "expiration": "12/28", "cvc": "123"}
        if perdre:
            donnees["perdre_notification"] = "on"
        return client.post(reverse("passerelle_payer", args=[jeton]), donnees)

    def commande_carte(self, client, produit=None, quantite=1):
        produit = produit or self.thym
        rep, c = self.commander(client, produit, quantite, mode="CARTE")
        self.assertEqual(rep.status_code, 302)
        return c, self.jeton_passerelle(rep)

    def action(self, commande, action, **extra):
        return self.staff.post(reverse("gestion_action", args=[commande.reference]), {"action": action, **extra})

    def recharger(self, *objets):
        for o in objets:
            o.refresh_from_db()

    def derniere_tx(self, commande):
        return TransactionPasserelle.objects.filter(reference_commande=commande.reference).order_by("-id").first()
