"""Tests des cartes produit du catalogue (une carte par miel, boutons de format)."""
from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse

from boutique.models import Produit
from boutique.panier import CLE

from .outils import DonneesMixin


class CartesProduit(DonneesMixin, TestCase):
    def setUp(self):
        self.creer_donnees()
        self.client = Client()
        # Un 2e format du miel de thym : il doit être sur la MÊME carte que le 500 g.
        self.thym_1kg = Produit.objects.create(reference="MIEL-THYM-1000", nom="Miel de thym", slug="thym-1000",
                                               categorie=self.thym.categorie, format="1 kg",
                                               prix_ht=Decimal("50.000"), stock=5)

    def test_une_carte_par_miel_avec_ses_formats(self):
        rep = self.client.get(reverse("catalogue"))
        self.assertEqual(rep.content.decode().count("<h3><a href=\"/produit/thym"), 1)
        self.assertContains(rep, 'name="variante"', count=2)   # 500 g et 1 kg

    def test_bouton_format_ajoute_le_bon_produit(self):
        # Le formulaire de la carte vise le 500 g, mais le client a coché « 1 kg ».
        self.client.post(reverse("panier_modifier", args=[self.thym.pk]),
                         {"mode": "ajouter", "quantite": 1, "variante": self.thym_1kg.pk, "suivant": "/catalogue/"})
        self.assertEqual(self.client.session[CLE], {str(self.thym_1kg.pk): 1})

    def test_retour_vers_un_autre_site_refuse(self):
        """Un lien piégé ne doit pas renvoyer le client vers un faux site après l'ajout."""
        rep = self.client.post(reverse("panier_modifier", args=[self.thym.pk]),
                               {"mode": "ajouter", "quantite": 1, "suivant": "https://faux-site.example/"})
        self.assertEqual(rep["Location"], reverse("panier"))
