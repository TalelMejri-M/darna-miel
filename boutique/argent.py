"""
Calculs d'argent en dinars tunisiens (TND), 3 décimales (millimes).

On utilise toujours Decimal (calcul exact), jamais float (calcul approché :
0.1 + 0.2 = 0.30000000000000004 en float).
"""
from collections import OrderedDict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MILLIME = Decimal("0.001")


def arrondir(montant):
    """Arrondit au millime le plus proche (0,0005 -> 0,001)."""
    return Decimal(montant).quantize(MILLIME, rounding=ROUND_HALF_UP)


def lire_decimal(texte):
    """Lit « 12,500 » ou « 12.500 » ; lève ValueError si ce n'est pas un nombre."""
    try:
        valeur = Decimal(str(texte).strip().replace(" ", "").replace(",", "."))
    except (InvalidOperation, ValueError):
        raise ValueError(f"« {texte} » n'est pas un montant valide")
    if not valeur.is_finite():
        raise ValueError(f"« {texte} » n'est pas un montant valide")
    return valeur


def calculer_ligne(prix_unitaire_ht, quantite, taux_tva):
    """
    Calcule une ligne : HT = PU x Qté (arrondi), TVA = HT x taux (arrondi), TTC = HT + TVA.
    Comme TTC est la somme de HT et TVA déjà arrondis, HT + TVA = TTC est toujours vrai.
    """
    ht = arrondir(Decimal(prix_unitaire_ht) * quantite)
    tva = arrondir(ht * Decimal(taux_tva) / 100)
    return ht, tva, ht + tva


def totaliser(lignes):
    """lignes = objets avec montant_ht, montant_tva, montant_ttc. Renvoie (HT, TVA, TTC)."""
    ht = sum((l.montant_ht for l in lignes), Decimal("0.000"))
    tva = sum((l.montant_tva for l in lignes), Decimal("0.000"))
    ttc = sum((l.montant_ttc for l in lignes), Decimal("0.000"))
    return ht, tva, ttc


def recap_tva(lignes):
    """Regroupe par taux : {taux: {"base": HT, "tva": TVA}} (affiché sur la facture)."""
    recap = OrderedDict()
    for l in sorted(lignes, key=lambda x: x.taux_tva):
        r = recap.setdefault(l.taux_tva, {"base": Decimal("0.000"), "tva": Decimal("0.000")})
        r["base"] += l.montant_ht
        r["tva"] += l.montant_tva
    return recap


def format_tnd(montant):
    """12345.5 -> « 12 345,500 TND »"""
    if montant is None:
        return "—"
    m = arrondir(montant)
    signe = "-" if m < 0 else ""
    entier, dec = f"{abs(m):.3f}".split(".")
    groupes = []
    while len(entier) > 3:
        groupes.insert(0, entier[-3:])
        entier = entier[:-3]
    groupes.insert(0, entier)
    return f"{signe}{' '.join(groupes)},{dec} TND"
