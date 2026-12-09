"""Variables disponibles dans tous les gabarits (templates)."""
from .panier import Panier


def boutique(request):
    return {"nb_articles_panier": Panier(request).nombre_articles()}
