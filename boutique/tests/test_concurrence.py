"""
Concurrence réelle : plusieurs acheteurs valident EN MÊME TEMPS
(threads séparés, chacun avec sa propre connexion MySQL) pour le dernier pot.
TransactionTestCase est nécessaire pour que les threads voient les mêmes données.
"""
import threading

from django.db import connection
from django.test import Client, TransactionTestCase
from django.urls import reverse

from boutique.models import Commande, Produit

from .outils import DonneesMixin


class ConcurrenceDernierArticle(DonneesMixin, TransactionTestCase):
    def setUp(self):
        self.creer_donnees()

    def test_validation_simultanee(self):
        nb = 5
        clients = [Client() for _ in range(nb)]
        for c in clients:
            self.ajouter(c, self.dernier, 1)
        depart = threading.Barrier(nb)
        erreurs = []

        def acheter(client):
            try:
                depart.wait()   # tout le monde clique au même moment
                client.post(reverse("commander"), self.infos())
            except Exception as e:   # noqa: BLE001
                erreurs.append(e)
            finally:
                connection.close()

        fils = [threading.Thread(target=acheter, args=(c,)) for c in clients]
        for f in fils:
            f.start()
        for f in fils:
            f.join()

        self.assertEqual(erreurs, [])
        p = Produit.objects.get(pk=self.dernier.pk)
        self.assertEqual(Commande.objects.count(), 1, "un seul achat doit réussir")
        self.assertEqual((p.stock, p.stock_reserve), (1, 1))
        self.assertGreaterEqual(p.disponible, 0)
