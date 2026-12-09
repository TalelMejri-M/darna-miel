"""
Le PANIER est gardé dans la session du navigateur (pas encore une commande).
Il ne réserve aucun stock : un panier abandonné ne bloque pas la vente.
On n'y garde que {id produit: quantité} ; les prix sont toujours relus en base.
"""
from .models import Produit

CLE = "panier"


class Panier:
    def __init__(self, request):
        self.session = request.session
        self.donnees = {str(k): int(v) for k, v in self.session.get(CLE, {}).items()}

    def _sauver(self):
        self.session[CLE] = self.donnees
        self.session.modified = True

    def definir(self, produit_id, quantite):
        if quantite <= 0:
            self.donnees.pop(str(produit_id), None)
        else:
            self.donnees[str(produit_id)] = quantite
        self._sauver()

    def quantite(self, produit_id):
        return self.donnees.get(str(produit_id), 0)

    def vider(self):
        self.donnees = {}
        self._sauver()

    def nombre_articles(self):
        return sum(self.donnees.values())

    def comme_dict(self):
        return {int(k): v for k, v in self.donnees.items()}

    def lignes(self):
        produits = Produit.objects.in_bulk([int(k) for k in self.donnees])
        return [(produits[int(k)], q) for k, q in self.donnees.items() if int(k) in produits]
