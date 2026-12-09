"""
Paiement à la livraison (confirmation, appels, refus, caisse) et par carte en mode test
(acceptée, refusée, expirée, notifications rejouées, falsifiées ou perdues, remboursements),
concurrence sur le dernier article et panne de la passerelle.
"""
import json
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from boutique import notifications, passerelle, workflow
from boutique.models import Commande, Facture, JournalPaiement, Paiement, ReglagesSimulation

from .outils import DonneesMixin

D = Decimal


class TestsPaiement(DonneesMixin, TestCase):
    def setUp(self):
        self.creer_donnees()
        self.client = Client()

    def _expirer(self, c):
        Commande.objects.filter(pk=c.pk).update(echeance=timezone.now() - timedelta(minutes=1))
        workflow.expirer_commandes_echues()
        self.recharger(c)

    def _notifier(self, corps, signature=None):
        return self.client.post(reverse("notification_paiement"), data=corps, content_type="application/json",
                                HTTP_X_SIGNATURE=signature if signature is not None else notifications.signer(corps))

    # ------------------------------------------------------------------ COD
    def test_cod_commande_normale(self):
        # captureOnCommitCallbacks : les e-mails partent après l'enregistrement définitif en base
        with self.captureOnCommitCallbacks(execute=True):
            rep, c = self.commander(self.client, self.thym, 2, mode="COD")
        self.assertEqual(c.statut, Commande.A_CONFIRMER)
        self.recharger(self.thym)
        self.assertEqual((self.thym.stock, self.thym.stock_reserve), (10, 2))
        self.assertContains(self.client.get(rep["Location"]), "notre équipe va vous appeler")
        self.assertEqual(len(mail.outbox), 1)

    def test_cod_client_injoignable(self):
        _, c = self.commander(self.client, self.thym, 1)
        for _ in range(settings.COD_APPELS_MAX):
            self.action(c, "sans_reponse")
        self.recharger(c, self.thym)
        self.assertEqual(c.statut, Commande.ANNULEE)
        self.assertIn("injoignable", c.motif)
        self.assertEqual(self.thym.stock_reserve, 0)
        self.assertEqual(c.appels.count(), 3)
        self.assertFalse(Facture.objects.filter(commande=c).exists())

    def test_cod_refus_a_la_livraison(self):
        _, c = self.commander(self.client, self.thym, 1)
        self.action(c, "confirmer")
        self.action(c, "expedier")
        self.action(c, "retourner", motif="Refus du client", intact="1")
        self.recharger(c, self.thym)
        self.assertEqual(c.statut, Commande.RETOURNEE)
        self.assertEqual((self.thym.stock, self.thym.stock_reserve), (10, 0))
        self.assertFalse(c.paiements.filter(statut=Paiement.ENCAISSE).exists())
        self.assertIsNone(c.montant_encaisse)
        self.assertFalse(Facture.objects.filter(commande=c).exists())

    def test_cod_annulation_avant_preparation(self):
        _, c = self.commander(self.client, self.thym, 3)
        self.action(c, "annuler", motif="Demande du client")
        self.recharger(c, self.thym)
        self.assertEqual(c.statut, Commande.ANNULEE)
        self.assertEqual(self.thym.disponible, 10)

    def test_cod_ecart_de_caisse(self):
        _, c = self.commander(self.client, self.thym, 1)
        self.action(c, "confirmer")
        self.action(c, "expedier")
        self.action(c, "livrer", montant_encaisse="30.000")   # dû : 36,030
        self.recharger(c)
        self.assertEqual(c.statut, Commande.LIVREE)
        self.assertEqual(c.ecart_caisse, D("30.000") - c.total_ttc)
        f = Facture.objects.get(commande_facturee=c)
        self.assertEqual(f.total_ttc, c.total_ttc)            # facture inchangée
        caisse = self.staff.get(reverse("gestion_caisse"))
        self.assertContains(caisse, c.reference)

    # ---------------------------------------------------------------- carte
    def test_carte_acceptee(self):
        c, jeton = self.commande_carte(self.client)
        with self.captureOnCommitCallbacks(execute=True):
            self.payer(self.client, jeton)
        self.recharger(c, self.thym)
        self.assertEqual(c.statut, Commande.PAYEE)
        self.assertEqual((self.thym.stock, self.thym.stock_reserve), (9, 0))   # décompté
        self.assertTrue(Facture.objects.filter(commande_facturee=c).exists())
        self.assertTrue(any("Paiement confirmé" in m.subject for m in mail.outbox))
        # aucun numéro de carte nulle part dans le journal
        self.assertFalse(JournalPaiement.objects.filter(detail__contains="4242").exists())

    def test_carte_refusee_puis_reussie(self):
        c, jeton = self.commande_carte(self.client)
        rep = self.payer(self.client, jeton, carte="4000 0000 0000 0002")
        rep = self.client.get(rep["Location"], follow=True)
        self.assertContains(rep, "Paiement refusé")
        self.recharger(c)
        self.assertEqual(c.statut, Commande.VALIDEE)
        rep = self.client.post(reverse("payer", args=[c.reference]))    # nouvelle tentative
        self.payer(self.client, self.jeton_passerelle(rep))
        self.recharger(c)
        self.assertEqual(c.statut, Commande.PAYEE)

    def test_abandon_expiration(self):
        c, _ = self.commande_carte(self.client)
        self.recharger(self.thym)
        self.assertEqual(self.thym.stock_reserve, 1)
        self.assertAlmostEqual((c.echeance - c.date_creation).total_seconds(), 15 * 60, delta=5)
        self._expirer(c)
        self.recharger(self.thym)
        self.assertEqual(c.statut, Commande.EXPIREE)
        self.assertEqual(self.thym.stock_reserve, 0)

    def test_notification_rejouee(self):
        c, jeton = self.commande_carte(self.client)
        self.payer(self.client, jeton, perdre=True)
        corps = passerelle.corps_notification(self.derniere_tx(c))
        r1, r2 = self._notifier(corps), self._notifier(corps)
        self.assertEqual((r1.status_code, r2.status_code), (200, 200))
        self.assertEqual(r2.content, b"deja recu")
        self.assertEqual(Facture.objects.filter(commande=c).count(), 1)
        self.assertEqual(c.paiements.filter(statut=Paiement.PAYE).count(), 1)
        self.assertTrue(JournalPaiement.objects.filter(resultat=JournalPaiement.DOUBLON).exists())

    def test_mauvaise_signature(self):
        c, jeton = self.commande_carte(self.client)
        self.payer(self.client, jeton, perdre=True)
        corps = passerelle.corps_notification(self.derniere_tx(c))
        rep = self._notifier(corps, signature="f" * 64)
        self.assertEqual(rep.status_code, 400)
        self.assertEqual(rep.content, b"refuse")             # aucune explication à l'appelant
        self.recharger(c)
        self.assertEqual(c.statut, Commande.VALIDEE)
        self.assertTrue(JournalPaiement.objects.filter(resultat=JournalPaiement.REJETEE_SIGNATURE).exists())

    def test_montant_different(self):
        c, jeton = self.commande_carte(self.client)
        self.payer(self.client, jeton, perdre=True)
        d = json.loads(passerelle.corps_notification(self.derniere_tx(c)))
        d["montant"] = "1.000"
        d["event_id"] = "evt_" + uuid.uuid4().hex
        rep = self._notifier(json.dumps(d).encode())
        self.assertEqual(rep.status_code, 400)
        # devise différente : rejet aussi
        d["montant"], d["devise"], d["event_id"] = str(c.total_ttc), "EUR", "evt_" + uuid.uuid4().hex
        self.assertEqual(self._notifier(json.dumps(d).encode()).status_code, 400)
        self.recharger(c)
        self.assertEqual(c.statut, Commande.VALIDEE)
        self.assertEqual(JournalPaiement.objects.filter(resultat=JournalPaiement.REJETEE_MONTANT).count(), 2)

    def test_notification_perdue_rapprochement(self):
        c, jeton = self.commande_carte(self.client)
        rep = self.payer(self.client, jeton, perdre=True)
        page = self.client.get(rep["Location"], follow=True)
        self.assertContains(page, "en cours de vérification")   # le retour navigateur ne valide pas
        self.recharger(c)
        self.assertEqual(c.statut, Commande.VALIDEE)
        self.staff.post(reverse("gestion_rapprochement"))
        self.recharger(c)
        self.assertEqual(c.statut, Commande.PAYEE)
        self.assertEqual(Facture.objects.filter(commande=c).count(), 1)
        # si la notification perdue arrive finalement : doublon, rien de plus
        self._notifier(passerelle.corps_notification(self.derniere_tx(c)))
        self.assertEqual(Facture.objects.filter(commande=c).count(), 1)

    def test_paiement_apres_expiration(self):
        # stock encore disponible -> réactivation
        c, jeton = self.commande_carte(self.client)
        self._expirer(c)
        self.payer(self.client, jeton)
        self.recharger(c)
        self.assertEqual(c.statut, Commande.PAYEE)
        # stock épuisé entre-temps -> remboursement
        c2, jeton2 = self.commande_carte(Client(), self.dernier)
        self._expirer(c2)
        self.commander(Client(), self.dernier, 1)      # un autre client prend le dernier pot
        self.payer(Client(), jeton2)
        self.recharger(c2, self.dernier)
        self.assertEqual(c2.statut, Commande.REMBOURSEE)
        self.assertTrue(c2.paiements.filter(statut=Paiement.REMBOURSE).exists())
        self.assertGreaterEqual(self.dernier.disponible, 0)

    def test_annulation_apres_paiement(self):
        c, jeton = self.commande_carte(self.client, self.thym, 2)
        self.payer(self.client, jeton)
        self.action(c, "annuler", motif="Annulation après paiement")
        self.recharger(c, self.thym)
        self.assertEqual(c.statut, Commande.ANNULEE)
        self.assertEqual(self.thym.stock, 10)
        self.assertTrue(c.paiements.filter(statut=Paiement.REMBOURSE).exists())
        avoir = Facture.objects.get(commande=c, type=Facture.AVOIR)
        self.assertEqual(avoir.total_ttc, -c.total_ttc)
        self.assertEqual(Facture.objects.filter(commande=c, type=Facture.FACTURE).count(), 1)  # jamais supprimée

    def test_retour_partiel(self):
        c, jeton = self.commande_carte(self.client, self.thym, 3)
        self.payer(self.client, jeton)
        for a in ("preparer", "expedier", "livrer"):
            self.action(c, a)
        ligne = c.lignes.get(produit=self.thym)
        self.action(c, "retour_partiel", **{f"rendre_{ligne.id}": "1", "motif": "Un pot rendu", "intact": "1"})
        self.recharger(c, self.thym)
        self.assertEqual(c.statut, Commande.LIVREE)
        self.assertTrue(c.retour_partiel)
        self.assertEqual(self.thym.stock, 10 - 3 + 1)
        avoir = Facture.objects.get(commande=c, type=Facture.AVOIR)
        self.assertEqual(avoir.total_ttc, D("-28.890"))      # 27,000 + 7 % = 28,890

    def test_double_clic(self):
        # double clic sur « Payer » (passerelle)
        c, jeton = self.commande_carte(self.client)
        self.payer(self.client, jeton)
        rep = self.payer(self.client, jeton)
        self.assertContains(self.client.get(rep["Location"], follow=True), "déjà été traité")
        self.assertEqual(c.paiements.filter(statut=Paiement.PAYE).count(), 1)
        # double clic sur « Commander » : même clé -> une seule commande, stock réservé une fois
        cle = uuid.uuid4().hex
        cl = Client()
        self.ajouter(cl, self.cuillere, 1)
        cl.post(reverse("commander"), self.infos(cle=cle))
        self.ajouter(cl, self.cuillere, 1)
        cl.post(reverse("commander"), self.infos(cle=cle))
        self.assertEqual(Commande.objects.filter(cle_idempotence=cle).count(), 1)
        self.recharger(self.cuillere)
        self.assertEqual(self.cuillere.stock_reserve, 1)

    def test_dernier_article_deux_acheteurs(self):
        a, b = Client(), Client()
        self.ajouter(a, self.dernier)
        self.ajouter(b, self.dernier)
        self.commander(a, mode="CARTE")
        rep = b.post(reverse("commander"), self.infos(mode="COD"), follow=True)
        self.assertContains(rep, "plus disponible")
        self.recharger(self.dernier)
        self.assertEqual((self.dernier.stock, self.dernier.stock_reserve), (1, 1))

    def test_passerelle_en_panne(self):
        self.staff.post(reverse("gestion_panne"))
        self.assertTrue(ReglagesSimulation.get().passerelle_en_panne)
        self.ajouter(self.client, self.thym, 1)
        rep = self.client.post(reverse("commander"), self.infos(mode="CARTE"))
        self.assertContains(rep, "momentanément indisponible")
        self.assertContains(rep, "paiement à la livraison")
        self.assertEqual(Commande.objects.count(), 0)
        self.assertEqual(self.client.session["panier"], {str(self.thym.pk): 1})   # panier conservé
        self.recharger(self.thym)
        self.assertEqual(self.thym.stock_reserve, 0)
        rep, c = self.commander(self.client, mode="COD")                           # bascule vers le COD
        self.assertEqual(c.statut, Commande.A_CONFIRMER)

    # ---------------------------------------------------------- règles en plus
    def test_cod_plafond_500(self):
        self.dernier.stock = 10
        self.dernier.save()
        self.ajouter(self.client, self.dernier, 6)          # 6 x 87,740 > 500 TND
        rep = self.client.post(reverse("commander"), self.infos(mode="COD"))
        self.assertContains(rep, "limité à 500,000 TND")
        self.assertEqual(Commande.objects.count(), 0)

    def test_transition_interdite(self):
        _, c = self.commander(self.client, self.thym, 1)
        rep = self.action(c, "livrer", montant_encaisse="10")     # « À confirmer » -> « Livrée » interdit
        self.assertContains(self.staff.get(rep["Location"]), "Refusé")
        self.recharger(c)
        self.assertEqual(c.statut, Commande.A_CONFIRMER)
        # une notification « payé » n'agit pas sur une commande annulée
        c2, jeton = self.commande_carte(Client())
        self.action(c2, "annuler")
        self.payer(Client(), jeton)
        self.recharger(c2)
        self.assertEqual(c2.statut, Commande.ANNULEE)
