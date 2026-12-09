"""
Parcours complets du site : achat, compte client, panier, livraison, factures,
administration, import CSV, pages légales et sécurité de base.
Lancer : python manage.py test boutique
"""
import re
import subprocess
import tempfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from boutique import workflow
from boutique.import_csv import importer_clients, importer_produits
from boutique.models import (Commande, Facture, FactureSuppressionInterdite, MouvementStock, Paiement, ProfilClient,
                             Produit)

from .outils import DonneesMixin

D = Decimal


class ParcoursClient(DonneesMixin, TestCase):
    def setUp(self):
        self.creer_donnees()
        self.client = Client()

    def test_parcours_acheteur(self):
        """Catalogue, fiche produit, panier, commande, confirmation."""
        self.assertContains(self.client.get(reverse("accueil")), "Darna Miel")
        self.assertContains(self.client.get(reverse("catalogue")), "Miel de thym")
        self.assertContains(self.client.get(self.thym.get_absolute_url()), "Ajouter au panier")
        self.ajouter(self.client, self.thym, 2)
        self.assertContains(self.client.get(reverse("panier")), "Miel de thym")
        self.assertContains(self.client.get(reverse("commander")), "Valider ma commande")
        rep, c = self.commander(self.client)
        self.assertRedirects(rep, reverse("commande_detail", args=[c.reference]))
        page = self.client.get(rep["Location"])
        self.assertContains(page, c.reference)
        self.assertContains(page, "Merci, votre commande est enregistrée")
        self.assertEqual(self.client.session.get("panier"), {})   # panier vidé

    def test_compte_client(self):
        """Inscription, déconnexion, connexion, mot de passe oublié (e-mail)."""
        rep = self.client.post(reverse("inscription"), {
            "email": "nouveau@example.com", "first_name": "Sami", "last_name": "Ben Salah",
            "password1": "MielDeThym-2026", "password2": "MielDeThym-2026"})
        self.assertRedirects(rep, reverse("mes_commandes"))
        self.client.post(reverse("deconnexion"))
        self.assertEqual(self.client.get(reverse("mes_commandes")).status_code, 302)   # plus connecté
        rep = self.client.post(reverse("connexion"), {"username": "nouveau@example.com", "password": "MielDeThym-2026"})
        self.assertEqual(rep.status_code, 302)
        self.client.post(reverse("deconnexion"))
        # Mot de passe oublié : un e-mail avec un lien est envoyé (console en local)
        self.client.post(reverse("password_reset"), {"email": "nouveau@example.com"})
        self.assertEqual(len(mail.outbox), 1)
        lien = re.search(r"http://testserver(/compte/reinitialiser/\S+/)", mail.outbox[0].body).group(1)
        rep = self.client.get(lien, follow=True)
        self.client.post(rep.redirect_chain[-1][0], {"new_password1": "NouveauMiel-2027", "new_password2": "NouveauMiel-2027"})
        self.assertTrue(self.client.login(username="nouveau@example.com", password="NouveauMiel-2027"))

    def test_limitation_essais_connexion(self):
        User.objects.create_user("x@example.com", "x@example.com", "BonMotDePasse-1")
        for _ in range(settings.CONNEXION_ESSAIS_MAX):
            self.client.post(reverse("connexion"), {"username": "x@example.com", "password": "faux"})
        rep = self.client.post(reverse("connexion"), {"username": "x@example.com", "password": "BonMotDePasse-1"})
        self.assertContains(rep, "Trop d")   # bloqué même avec le bon mot de passe

    def test_paiement_livraison(self):
        rep, c = self.commander(self.client, self.thym, 1, mode="COD")
        self.assertEqual(c.statut, Commande.A_CONFIRMER)
        self.assertEqual(c.paiements.get().statut, Paiement.A_ENCAISSER)
        self.recharger(self.thym)
        self.assertEqual(self.thym.stock_reserve, 1)

    def test_paiement_carte_accepte_refuse_abandon(self):
        # acceptée
        c, jeton = self.commande_carte(self.client)
        self.assertContains(self.client.get(reverse("passerelle_page", args=[jeton])), "MODE TEST")
        self.payer(self.client, jeton)
        self.recharger(c)
        self.assertEqual(c.statut, Commande.PAYEE)
        # refusée
        c2, jeton2 = self.commande_carte(Client())
        self.payer(Client(), jeton2, carte="4000 0000 0000 0002")
        self.recharger(c2)
        self.assertEqual(c2.statut, Commande.VALIDEE)
        # abandon : l'échéance passe, la commande expire
        Commande.objects.filter(pk=c2.pk).update(echeance=timezone.now() - timedelta(minutes=1))
        workflow.expirer_commandes_echues()
        self.recharger(c2)
        self.assertEqual(c2.statut, Commande.EXPIREE)

    def test_stock_apres_commande_et_annulation(self):
        avant = self.thym.disponible
        _, c = self.commander(self.client, self.thym, 1)
        self.recharger(self.thym)
        self.assertEqual(self.thym.disponible, avant - 1)
        self.action(c, "annuler", motif="Annulation demandée par le client")
        self.recharger(self.thym)
        self.assertEqual(self.thym.disponible, avant)

    def test_dernier_article_deux_acheteurs(self):
        a, b = Client(), Client()
        self.ajouter(a, self.dernier)
        self.ajouter(b, self.dernier)   # les deux ont l'article dans leur panier
        rep_a, ca = self.commander(a)
        rep_b = b.post(reverse("commander"), self.infos(), follow=True)
        self.assertContains(rep_b, "plus disponible")
        self.assertEqual(Commande.objects.count(), 1)
        self.recharger(self.dernier)
        self.assertEqual(self.dernier.disponible, 0)
        self.assertGreaterEqual(self.dernier.stock, 0)

    def test_cas_limites_panier(self):
        url = reverse("panier_modifier", args=[self.thym.pk])
        for q, attendu in ((999, "Stock insuffisant"), (0, "Quantité invalide"), (-3, "Quantité invalide"),
                           ("abc", "Quantité invalide")):
            rep = self.client.post(url, {"quantite": q, "mode": "ajouter"}, follow=True)
            self.assertContains(rep, attendu)
        self.assertEqual(self.client.session.get("panier", {}), {})
        # panier vide : impossible de commander
        rep = self.client.get(reverse("commander"), follow=True)
        self.assertContains(rep, "Votre panier est vide")
        # produit épuisé
        self.assertContains(self.client.get(self.epuise.get_absolute_url()), "Épuisé")
        rep = self.ajouter(self.client, self.epuise, 1)
        self.assertNotIn(str(self.epuise.pk), self.client.session.get("panier", {}))

    def test_livraison_zones_et_statuts(self):
        lignes_tunis = workflow.calculer_lignes({self.thym.pk: 1}, self.zone_tunis)
        lignes_sud = workflow.calculer_lignes({self.thym.pk: 1}, self.zone_sud)
        self.assertEqual(lignes_tunis[-1].montant_ttc, D("7.140"))    # 6,000 HT + 19 %
        self.assertEqual(lignes_sud[-1].montant_ttc, D("11.900"))     # 10,000 HT + 19 %
        _, c = self.commander(self.client, self.thym, 1, zone=self.zone_sud)
        self.assertEqual(c.total_ttc, D("28.890") + D("11.900"))
        self.action(c, "confirmer")
        self.action(c, "expedier")
        self.recharger(c)
        self.assertEqual(c.statut, Commande.EXPEDIEE)
        self.action(c, "livrer", montant_encaisse=str(c.total_ttc))
        self.recharger(c)
        self.assertEqual(c.statut, Commande.LIVREE)

    def test_facture_calcul_a_la_main(self):
        """2 thym (7 %) + 1 cuillère (19 %) + livraison Grand Tunis (19 %)."""
        self.ajouter(self.client, self.thym, 2)
        _, c = self.commander(self.client, self.cuillere, 1)
        # À la main : thym 2 x 27,000 = 54,000 HT ; TVA 7 % = 3,780
        #             cuillère 6,000 HT ; TVA 19 % = 1,140
        #             livraison 6,000 HT ; TVA 19 % = 1,140
        #             HT = 66,000 ; TVA = 6,060 ; TTC = 72,060
        self.assertEqual((c.total_ht, c.total_tva, c.total_ttc), (D("66.000"), D("6.060"), D("72.060")))
        self.assertEqual(c.total_ht + c.total_tva, c.total_ttc)
        self.action(c, "confirmer")
        self.action(c, "expedier")
        self.action(c, "livrer", montant_encaisse="72.060")
        f1 = Facture.objects.get(commande_facturee=c)
        self.assertEqual(f1.total_ttc, D("72.060"))
        self.assertEqual(sum(l.montant_ttc for l in f1.lignes.all()), f1.total_ttc)
        # une deuxième facture : numéro suivant, sans trou
        c2, jeton = self.commande_carte(Client())
        self.payer(Client(), jeton)
        f2 = Facture.objects.get(commande_facturee=c2)
        n1, n2 = int(f1.numero.split("-")[-1]), int(f2.numero.split("-")[-1])
        self.assertEqual(n2, n1 + 1)
        self.assertTrue(f1.numero.startswith(f"FA-{timezone.localdate().year}-"))
        # la page facture affiche bien les montants à 3 décimales
        self.assertContains(self.staff.get(f1.get_absolute_url()), "72,060 TND")

    def test_paiement_notifie_deux_fois(self):
        c, jeton = self.commande_carte(self.client)
        self.payer(self.client, jeton)
        self.payer(self.client, jeton)                 # double clic sur Payer
        tx = self.derniere_tx(c)
        self.staff.post(reverse("gestion_notification", args=[c.reference]), {"quoi": "rejouer"})   # notification rejouée
        self.assertEqual(Facture.objects.filter(commande=c, type=Facture.FACTURE).count(), 1)
        self.assertEqual(c.paiements.filter(statut=Paiement.PAYE).count(), 1)
        self.assertEqual(tx.statut, "PAYE")

    def test_annulation_et_retour(self):
        # annulation d'une commande payée par carte : avoir + stock remis
        c, jeton = self.commande_carte(self.client)
        self.payer(self.client, jeton)
        self.action(c, "annuler", motif="Client a changé d'avis")
        self.recharger(c, self.thym)
        self.assertEqual(c.statut, Commande.ANNULEE)
        self.assertEqual(self.thym.stock, 10)
        avoir = Facture.objects.get(commande=c, type=Facture.AVOIR)
        self.assertEqual(avoir.total_ttc, -c.total_ttc)
        # retour d'une commande COD livrée : avoir
        _, c2 = self.commander(Client(), self.cuillere, 1)
        for a in ("confirmer", "expedier"):
            self.action(c2, a)
        self.action(c2, "livrer", montant_encaisse=str(c2.total_ttc))
        self.action(c2, "retourner", motif="Retour client", intact="1")
        self.recharger(c2, self.cuillere)
        self.assertEqual(c2.statut, Commande.RETOURNEE)
        self.assertEqual(self.cuillere.stock, 20)
        self.assertTrue(Facture.objects.filter(commande=c2, type=Facture.AVOIR).exists())

    def test_espace_administration(self):
        anonyme = Client()
        self.assertEqual(anonyme.get(reverse("gestion")).status_code, 302)          # refusé sans connexion
        self.assertEqual(anonyme.get("/admin/boutique/produit/").status_code, 302)
        admin = User.objects.create_superuser("chef", "chef@example.com", "MotDePasseChef-1")
        ca = Client()
        ca.force_login(admin)
        self.assertContains(ca.get("/admin/boutique/produit/"), "MIEL-THYM-500")
        # modifier un prix dans l'admin
        rep = ca.post(f"/admin/boutique/produit/{self.thym.pk}/change/", {
            "reference": "MIEL-THYM-500", "nom": "Miel de thym", "slug": "thym-500", "categorie": self.thym.categorie_id,
            "format": "500 g", "description": "", "prix_ht": "28.500", "taux_tva": "7.00", "stock": "12",
            "image": "photos/thym.jpg", "actif": "on"})
        self.assertEqual(rep.status_code, 302)
        self.recharger(self.thym)
        self.assertEqual(self.thym.prix_ht, D("28.500"))
        self.assertTrue(MouvementStock.objects.filter(produit=self.thym, type=MouvementStock.AJUSTEMENT).exists())
        # ajouter un produit
        ca.post("/admin/boutique/produit/add/", {
            "reference": "ACC-TEST-01", "nom": "Pot test", "slug": "pot-test", "categorie": self.thym.categorie_id,
            "format": "1", "description": "", "prix_ht": "3.000", "taux_tva": "19.00", "stock": "5",
            "image": "photos/cuillere.jpg", "actif": "on"})
        self.assertTrue(Produit.objects.filter(reference="ACC-TEST-01").exists())
        # voir commandes et clients
        self.commander(self.client, self.thym, 1)
        self.assertContains(self.staff.get(reverse("gestion")), "CMD-")
        self.assertEqual(ca.get("/admin/boutique/commande/").status_code, 200)
        self.assertEqual(ca.get("/admin/auth/user/").status_code, 200)
        # une facture ne peut pas être supprimée
        c, jeton = self.commande_carte(Client())
        self.payer(Client(), jeton)
        f = Facture.objects.get(commande_facturee=c)
        self.assertEqual(ca.post(f"/admin/boutique/facture/{f.pk}/delete/", {"post": "yes"}).status_code, 403)
        with self.assertRaises(FactureSuppressionInterdite):
            f.delete()

    def test_import_csv(self):
        dossier = Path(settings.BASE_DIR) / "donnees_demo"
        r = importer_produits(dossier / "produits.csv")
        self.assertEqual((r.lues, r.creees + r.mises_a_jour, len(r.rejets)), (21, 21, 0))
        # 5 lignes prises dans le fichier d'origine, retrouvées en base
        for ref, prix, stock, cat in (("MIEL-ROMA-500", "22.500", 25, "Miel"), ("MIEL-ORAN-1000", "57.000", 8, "Miel"),
                                      ("ACC-CUIL-01", "6.000", 60, "Accessoires"), ("ACC-COFF-01", "45.000", 15, "Coffrets"),
                                      ("MIEL-FLEU-250", "9.000", 50, "Miel")):
            p = Produit.objects.get(reference=ref)
            self.assertEqual((p.prix_ht, p.stock, p.categorie.nom), (D(prix), stock, cat))
        # ré-importer met à jour sans créer de doublon
        r2 = importer_produits(dossier / "produits.csv")
        self.assertEqual((r2.creees, r2.mises_a_jour), (0, 21))
        rc = importer_clients(dossier / "clients.csv")
        self.assertEqual((rc.creees, len(rc.rejets)), (8, 0))
        self.assertEqual(ProfilClient.objects.filter(importe=True).count(), 8)

    def test_import_csv_lignes_invalides(self):
        """Les lignes erronées sont rejetées avec leur raison ; une référence en double met à jour."""
        with tempfile.TemporaryDirectory() as tmp:
            produits = Path(tmp) / "produits.csv"
            produits.write_text(
                "reference;nom;categorie;format;prix_ht;taux_tva;stock;image;description\n"
                "MIEL-TEST-250;Miel test;Miel;250 g;14,500;7;40;photos/thym.jpg;Premier prix\n"
                "MIEL-TEST-250;Miel test;Miel;250 g;14,900;7;45;photos/thym.jpg;Prix corrigé\n"
                "MIEL-ACAC-250;Miel d'acacia;Miel;250 g;douze;7;20;photos/fleurs.jpg;Prix illisible\n"
                "MIEL-CARO-500;Miel de caroubier;Miel;500 g;24,000;7;-5;photos/fleurs.jpg;Stock négatif\n"
                "ACC-POT-01;Pot en verre;Accessoires;1 pièce;2,500;25;100;photos/cuillere.jpg;TVA inconnue\n",
                encoding="utf-8")
            r = importer_produits(produits)
            self.assertEqual((r.lues, r.creees, r.mises_a_jour, len(r.rejets)), (5, 1, 1, 3))
            self.assertEqual(Produit.objects.get(reference="MIEL-TEST-250").prix_ht, D("14.900"))
            raisons = " ".join(x[2] for x in r.rejets)
            for mot in ("montant valide", "stock négatif", "taux de TVA"):
                self.assertIn(mot, raisons)

            clients = Path(tmp) / "clients.csv"
            clients.write_text(
                "email;prenom;nom;telephone;adresse;ville;zone\n"
                "hela.bouazizi@example;Hela;Bouazizi;21 987 654;7 rue du Lac;Tunis;GRAND_TUNIS\n"
                "omar.chebbi@example.com;Omar;Chebbi;;Rue des Martyrs;Kairouan;SAHEL\n"
                "rim.zouari@example.com;Rim;Zouari;52 468 024;Zone touristique;Djerba;CENTRE\n",
                encoding="utf-8")
            rc = importer_clients(clients)
            self.assertEqual((rc.creees, len(rc.rejets)), (0, 3))
            raisons = " ".join(x[2] for x in rc.rejets)
            for mot in ("e-mail invalide", "téléphone invalide", "zone de livraison inconnue"):
                self.assertIn(mot, raisons)

    def test_pages_legales_contact_mobile(self):
        for nom, texte in (("cgv", "Conditions générales"), ("mentions-legales", "Mentions légales"),
                           ("confidentialite", "confidentialité"), ("livraison", "Grand Tunis")):
            self.assertContains(self.client.get(reverse("page", args=[nom])), texte)
        accueil = self.client.get(reverse("accueil")).content.decode()
        self.assertIn('name="viewport"', accueil)                 # affichage adapté au téléphone
        self.assertIn("aucun paiement réel", accueil)              # mention du mode démonstration
        for img in re.findall(r"<img [^>]+>", accueil):
            self.assertIn("alt=", img)
            self.assertIn("width=", img)
        rep = self.client.post(reverse("contact"), {"nom": "Ali", "email": "ali@example.com", "sujet": "Question",
                                                    "message": "Livrez-vous à Djerba ?"}, follow=True)
        self.assertContains(rep, "Merci")

    def test_securite_de_base(self):
        self.assertEqual(Client().get("/admin/").status_code, 302)
        self.assertEqual(Client().get(reverse("gestion_journal")).status_code, 302)
        # un client connecté (non staff) n'accède pas non plus à la gestion
        u = User.objects.create_user("c@example.com", "c@example.com", "ClientMotDePasse-1")
        cc = Client()
        cc.force_login(u)
        self.assertEqual(cc.get(reverse("gestion")).status_code, 302)
        # formulaires protégés par CSRF
        csrf = Client(enforce_csrf_checks=True)
        self.assertEqual(csrf.post(reverse("commander"), self.infos()).status_code, 403)
        # une commande d'un autre client n'est pas visible
        _, c = self.commander(self.client, self.thym, 1)
        self.assertEqual(Client().get(reverse("commande_detail", args=[c.reference])).status_code, 404)
        # secrets et CSV de clients exclus de GitHub
        gitignore = (Path(settings.BASE_DIR) / ".gitignore").read_text(encoding="utf-8")
        for motif in (".env", "donnees_client/", "*.sql"):
            self.assertIn(motif, gitignore)
        try:
            suivis = subprocess.run(["git", "ls-files"], cwd=settings.BASE_DIR, capture_output=True, text=True).stdout
        except OSError:
            suivis = ""
        self.assertNotIn("\n.env\n", "\n" + suivis)
        self.assertTrue(settings.SECRET_KEY and settings.PASSERELLE_SECRET_HMAC)
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
