"""Filtres utilisables dans les gabarits : {{ montant|tnd }}"""
from django import template

from boutique.argent import format_tnd

register = template.Library()


@register.filter
def tnd(montant):
    return format_tnd(montant)


@register.filter
def taux(valeur):
    """19.00 -> « 19 % »"""
    return f"{valeur.normalize():f} %" if valeur is not None else ""
