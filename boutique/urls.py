"""Adresses (URL) de la boutique."""
from django.contrib.auth import views as auth_views
from django.urls import path

from . import views, views_gestion, views_passerelle

urlpatterns = [
    # Catalogue et achat
    path("", views.accueil, name="accueil"),
    path("catalogue/", views.catalogue, name="catalogue"),
    path("produit/<slug:slug>/", views.produit, name="produit"),
    path("panier/", views.panier, name="panier"),
    path("panier/<int:produit_id>/", views.panier_modifier, name="panier_modifier"),
    path("commander/", views.commander, name="commander"),
    path("commande/<str:reference>/", views.commande_detail, name="commande_detail"),
    path("commande/<str:reference>/payer/", views.payer, name="payer"),
    path("commande/<str:reference>/retour-paiement/", views.retour_paiement, name="retour_paiement"),
    path("facture/<str:numero>/", views.facture, name="facture"),
    # Réception des notifications de la passerelle (webhook)
    path("paiement/notification/", views.notification_paiement, name="notification_paiement"),

    # Passerelle simulée (représente le site de l'opérateur de paiement)
    path("paiement-securise/<str:jeton>/", views_passerelle.page, name="passerelle_page"),
    path("paiement-securise/<str:jeton>/payer/", views_passerelle.payer, name="passerelle_payer"),

    # Compte client
    path("compte/inscription/", views.inscription, name="inscription"),
    path("compte/connexion/", views.ConnexionView.as_view(), name="connexion"),
    path("compte/deconnexion/", auth_views.LogoutView.as_view(), name="deconnexion"),
    path("compte/commandes/", views.mes_commandes, name="mes_commandes"),
    path("compte/mot-de-passe-oublie/", auth_views.PasswordResetView.as_view(), name="password_reset"),
    path("compte/mot-de-passe-oublie/envoye/", auth_views.PasswordResetDoneView.as_view(), name="password_reset_done"),
    path("compte/reinitialiser/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("compte/reinitialiser/termine/", auth_views.PasswordResetCompleteView.as_view(), name="password_reset_complete"),

    # Pages légales et contact
    path("contact/", views.contact, name="contact"),
    path("pages/<slug:nom>/", views.page, name="page"),

    # Espace de gestion (staff)
    path("gestion/", views_gestion.tableau_de_bord, name="gestion"),
    path("gestion/commande/<str:reference>/", views_gestion.commande, name="gestion_commande"),
    path("gestion/commande/<str:reference>/action/", views_gestion.action, name="gestion_action"),
    path("gestion/commande/<str:reference>/notification/", views_gestion.outil_notification, name="gestion_notification"),
    path("gestion/caisse/", views_gestion.caisse, name="gestion_caisse"),
    path("gestion/rapprochement/", views_gestion.lancer_rapprochement, name="gestion_rapprochement"),
    path("gestion/panne/", views_gestion.basculer_panne, name="gestion_panne"),
    path("gestion/journal/", views_gestion.journal, name="gestion_journal"),
    path("gestion/factures/", views_gestion.factures, name="gestion_factures"),
]
