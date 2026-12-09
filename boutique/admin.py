"""
Administration Django (/admin/) : catalogue, clients, commandes, factures, journaux.
Les factures et les journaux sont en LECTURE SEULE et ne peuvent pas être supprimés.
"""
from django.contrib import admin

from .models import (AppelClient, Categorie, Commande, Facture, HistoriqueStatut, JournalPaiement, LigneCommande,
                     LigneFacture, MessageContact, MouvementStock, Paiement, ProfilClient, Produit,
                     ReglagesSimulation, TransactionPasserelle, ZoneLivraison)


class LectureSeule(admin.ModelAdmin):
    """Ni ajout, ni modification, ni suppression : uniquement consultation."""
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class InlineLectureSeule(admin.TabularInline):
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Categorie)
class CategorieAdmin(admin.ModelAdmin):
    list_display = ("nom", "slug", "ordre")
    prepopulated_fields = {"slug": ("nom",)}


@admin.register(Produit)
class ProduitAdmin(admin.ModelAdmin):
    list_display = ("reference", "nom", "format", "categorie", "prix_ht", "taux_tva", "prix_ttc", "stock",
                    "stock_reserve", "disponible", "actif")
    list_editable = ("prix_ht", "actif")
    list_filter = ("categorie", "taux_tva", "actif")
    search_fields = ("reference", "nom")
    prepopulated_fields = {"slug": ("nom", "reference")}
    readonly_fields = ("stock_reserve", "date_maj")
    actions = None   # pas de suppression en masse

    def save_model(self, request, obj, form, change):
        """Un changement de stock fait dans l'admin est noté dans le journal des mouvements."""
        ancien = Produit.objects.filter(pk=obj.pk).values_list("stock", flat=True).first() if change else 0
        super().save_model(request, obj, form, change)
        if obj.stock != ancien:
            MouvementStock.objects.create(produit=obj, type=MouvementStock.AJUSTEMENT, quantite=obj.stock - (ancien or 0),
                                          stock_apres=obj.stock, reserve_apres=obj.stock_reserve,
                                          note=f"Modifié dans l'admin par {request.user.username}")

    def has_delete_permission(self, request, obj=None):
        # Un produit déjà commandé est protégé par la base (PROTECT) ; on préfère le désactiver.
        return obj is not None and not obj.mouvements.exclude(type="IMPORT").exists()


@admin.register(ZoneLivraison)
class ZoneAdmin(admin.ModelAdmin):
    list_display = ("nom", "code", "frais_ht", "taux_tva", "frais_ttc", "delai", "cod_autorise")


@admin.register(ProfilClient)
class ProfilClientAdmin(admin.ModelAdmin):
    list_display = ("user", "telephone", "ville", "zone", "importe")
    list_filter = ("zone", "importe")
    search_fields = ("user__email", "user__last_name", "telephone")


class LigneCommandeInline(InlineLectureSeule):
    model = LigneCommande
    fields = ("reference", "libelle", "quantite", "prix_unitaire_ht", "taux_tva", "montant_ht", "montant_tva",
              "montant_ttc", "quantite_retournee")


class HistoriqueInline(InlineLectureSeule):
    model = HistoriqueStatut


class PaiementInline(InlineLectureSeule):
    model = Paiement


@admin.register(Commande)
class CommandeAdmin(LectureSeule):
    """Consultation seulement : les statuts se changent avec les boutons de /gestion/ (transitions contrôlées)."""
    list_display = ("reference", "date_creation", "nom_complet", "mode_paiement", "statut", "total_ttc", "zone")
    list_filter = ("statut", "mode_paiement", "zone")
    search_fields = ("reference", "nom_complet", "email", "telephone")
    inlines = [LigneCommandeInline, PaiementInline, HistoriqueInline]

    def has_change_permission(self, request, obj=None):
        return False


class LigneFactureInline(InlineLectureSeule):
    model = LigneFacture


@admin.register(Facture)
class FactureAdmin(LectureSeule):
    list_display = ("numero", "type", "date", "commande", "client_nom", "total_ht", "total_tva", "total_ttc")
    list_filter = ("type",)
    search_fields = ("numero", "commande__reference", "client_nom")
    inlines = [LigneFactureInline]


@admin.register(MouvementStock)
class MouvementStockAdmin(LectureSeule):
    list_display = ("date", "produit", "type", "quantite", "stock_apres", "reserve_apres", "commande", "note")
    list_filter = ("type",)


@admin.register(JournalPaiement)
class JournalPaiementAdmin(LectureSeule):
    list_display = ("date", "resultat", "reference_commande", "statut_annonce", "montant_annonce", "event_id", "detail")
    list_filter = ("resultat",)


@admin.register(TransactionPasserelle)
class TransactionPasserelleAdmin(LectureSeule):
    list_display = ("date_creation", "reference_commande", "montant", "devise", "statut", "notification_envoyee")


admin.site.register(AppelClient, LectureSeule)
admin.site.register(MessageContact, LectureSeule)
admin.site.register(ReglagesSimulation)
