"""Adresses principales du projet."""
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Darna Miel - administration"
admin.site.site_title = "Darna Miel"
admin.site.index_title = "Gestion du catalogue et des données"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("boutique.urls")),
]
