"""
Modèles (tables MySQL) de la boutique Darna Miel.

Règles importantes :
- l'argent est stocké en DecimalField à 3 décimales (millimes), jamais en float ;
- le stock ne peut jamais être négatif (contraintes CHECK dans la base) ;
- une facture n'est jamais supprimée (delete() lève une erreur).
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

# Champ « argent » réutilisé partout : 12 chiffres dont 3 après la virgule.
def champ_argent(**kwargs):
    return models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"), **kwargs)


# =============================================================================
# Catalogue
# =============================================================================
class Categorie(models.Model):
    nom = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=80, unique=True)
    ordre = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "nom"]
        verbose_name = "catégorie"

    def __str__(self):
        return self.nom


class Produit(models.Model):
    TAUX_TVA = [
        (Decimal("7.00"), "7 % (miel)"),
        (Decimal("13.00"), "13 % (coffrets)"),
        (Decimal("19.00"), "19 % (accessoires, livraison)"),
    ]

    # La référence est la CLÉ UNIQUE utilisée par l'import CSV.
    reference = models.CharField("référence", max_length=30, unique=True)
    nom = models.CharField(max_length=150)
    slug = models.SlugField(max_length=160, unique=True)
    categorie = models.ForeignKey(Categorie, on_delete=models.PROTECT, related_name="produits", verbose_name="catégorie")
    format = models.CharField(max_length=40, blank=True, help_text="Ex. : 250 g, 500 g, 1 kg")
    description = models.TextField(blank=True)
    prix_ht = champ_argent(verbose_name="prix HT (TND)")
    taux_tva = models.DecimalField("taux de TVA (%)", max_digits=5, decimal_places=2, choices=TAUX_TVA, default=Decimal("7.00"))
    # stock = quantité physiquement en entrepôt ; stock_reserve = quantité mise de côté
    # pour des commandes validées mais pas encore payées/livrées.
    stock = models.IntegerField("stock physique", default=0)
    stock_reserve = models.IntegerField("stock réservé", default=0)
    image = models.CharField(max_length=100, default="miel-generique.svg", help_text="Nom du fichier dans static/boutique/img/")
    actif = models.BooleanField(default=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["categorie__ordre", "nom"]
        constraints = [
            # La base refuse tout stock négatif, même en cas de bug dans le code.
            models.CheckConstraint(check=Q(stock__gte=0), name="stock_jamais_negatif"),
            models.CheckConstraint(check=Q(stock_reserve__gte=0), name="reserve_jamais_negative"),
            models.CheckConstraint(check=Q(stock_reserve__lte=F("stock")), name="reserve_inferieure_au_stock"),
            models.CheckConstraint(check=Q(prix_ht__gte=0), name="prix_positif"),
        ]

    def __str__(self):
        return f"{self.nom} ({self.reference})"

    def get_absolute_url(self):
        return reverse("produit", args=[self.slug])

    @property
    def disponible(self):
        """Quantité qu'un client peut encore acheter."""
        return self.stock - self.stock_reserve

    @property
    def prix_ttc(self):
        from .argent import arrondir
        return arrondir(self.prix_ht * (1 + self.taux_tva / 100))


class MouvementStock(models.Model):
    """Journal de tous les mouvements de stock (traçabilité complète)."""
    RESERVATION, LIBERATION, DECOMPTE, RETOUR, IMPORT, AJUSTEMENT = (
        "RESERVATION", "LIBERATION", "DECOMPTE", "RETOUR", "IMPORT", "AJUSTEMENT")
    TYPES = [
        (RESERVATION, "Réservation (commande validée)"),
        (LIBERATION, "Libération (expiration / annulation / refus)"),
        (DECOMPTE, "Décompte définitif (payée / livrée)"),
        (RETOUR, "Retour en stock (produit intact)"),
        (IMPORT, "Import CSV"),
        (AJUSTEMENT, "Ajustement manuel"),
    ]
    produit = models.ForeignKey(Produit, on_delete=models.PROTECT, related_name="mouvements")
    commande = models.ForeignKey("Commande", on_delete=models.PROTECT, null=True, blank=True, related_name="mouvements")
    type = models.CharField(max_length=20, choices=TYPES)
    quantite = models.IntegerField()
    stock_apres = models.IntegerField("stock physique après")
    reserve_apres = models.IntegerField("réservé après")
    note = models.CharField(max_length=200, blank=True)
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "mouvement de stock"
        verbose_name_plural = "mouvements de stock"

    def __str__(self):
        return f"{self.date:%d/%m %H:%M} {self.type} {self.produit.reference} x{self.quantite}"


# =============================================================================
# Clients et livraison
# =============================================================================
class ZoneLivraison(models.Model):
    code = models.CharField(max_length=20, unique=True)
    nom = models.CharField(max_length=60)
    gouvernorats = models.CharField(max_length=200, blank=True)
    frais_ht = champ_argent(verbose_name="frais de livraison HT")
    taux_tva = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("19.00"))
    delai = models.CharField(max_length=40, default="2 à 3 jours")
    cod_autorise = models.BooleanField("paiement à la livraison autorisé", default=True)
    ordre = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["ordre"]
        verbose_name = "zone de livraison"
        verbose_name_plural = "zones de livraison"

    def __str__(self):
        return self.nom

    @property
    def frais_ttc(self):
        from .argent import arrondir
        return arrondir(self.frais_ht * (1 + self.taux_tva / 100))


class ProfilClient(models.Model):
    """Informations en plus du compte Django (User)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profil")
    telephone = models.CharField(max_length=20, blank=True)
    adresse = models.CharField(max_length=200, blank=True)
    ville = models.CharField(max_length=80, blank=True)
    zone = models.ForeignKey(ZoneLivraison, on_delete=models.SET_NULL, null=True, blank=True)
    importe = models.BooleanField("importé du CSV", default=False)

    class Meta:
        verbose_name = "profil client"

    def __str__(self):
        return self.user.email or self.user.username


# =============================================================================
# Commandes
# =============================================================================
class Commande(models.Model):
    COD, CARTE = "COD", "CARTE"
    MODES = [(COD, "Paiement à la livraison"), (CARTE, "Carte bancaire (simulée)")]

    # Statuts de commande (le panier vit dans la session, pas en base).
    A_CONFIRMER = "A_CONFIRMER"
    VALIDEE = "VALIDEE"
    PAYEE = "PAYEE"
    EXPIREE = "EXPIREE"
    EN_PREPARATION = "EN_PREPARATION"
    EXPEDIEE = "EXPEDIEE"
    LIVREE = "LIVREE"
    ANNULEE = "ANNULEE"
    RETOURNEE = "RETOURNEE"
    REMBOURSEE = "REMBOURSEE"
    STATUTS = [
        (A_CONFIRMER, "À confirmer (COD)"),
        (VALIDEE, "Validée (en attente de paiement)"),
        (PAYEE, "Payée"),
        (EXPIREE, "Expirée"),
        (EN_PREPARATION, "En préparation"),
        (EXPEDIEE, "Expédiée"),
        (LIVREE, "Livrée"),
        (ANNULEE, "Annulée"),
        (RETOURNEE, "Retournée"),
        (REMBOURSEE, "Remboursée"),
    ]

    # Où en est le stock de cette commande (évite de libérer ou décompter deux fois).
    STOCK_RESERVE, STOCK_DECOMPTE, STOCK_LIBERE, STOCK_REMIS = "RESERVE", "DECOMPTE", "LIBERE", "REMIS"
    ETATS_STOCK = [(STOCK_RESERVE, "Réservé"), (STOCK_DECOMPTE, "Décompté"),
                   (STOCK_LIBERE, "Libéré"), (STOCK_REMIS, "Remis en stock")]

    reference = models.CharField(max_length=20, unique=True, blank=True)
    # Clé envoyée par le formulaire : un double clic sur « Commander » ne crée qu'une commande.
    cle_idempotence = models.CharField(max_length=64, unique=True)
    client = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="commandes")
    nom_complet = models.CharField(max_length=120)
    email = models.EmailField()
    telephone = models.CharField(max_length=20)
    adresse = models.CharField(max_length=200)
    ville = models.CharField(max_length=80)
    zone = models.ForeignKey(ZoneLivraison, on_delete=models.PROTECT)
    mode_paiement = models.CharField(max_length=10, choices=MODES)
    statut = models.CharField(max_length=20, choices=STATUTS)
    etat_stock = models.CharField(max_length=10, choices=ETATS_STOCK, default=STOCK_RESERVE)

    # Totaux FIGÉS à la validation (la notification de paiement doit les retrouver).
    total_ht = champ_argent()
    total_tva = champ_argent()
    total_ttc = champ_argent()
    devise = models.CharField(max_length=3, default="TND")

    date_creation = models.DateTimeField(default=timezone.now)
    echeance = models.DateTimeField("échéance de paiement (carte)", null=True, blank=True)
    nb_appels_sans_reponse = models.PositiveSmallIntegerField(default=0)
    motif = models.CharField("motif (annulation, retour…)", max_length=200, blank=True)
    montant_encaisse = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    ecart_caisse = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    retour_partiel = models.BooleanField(default=False)

    class Meta:
        ordering = ["-date_creation"]

    def __str__(self):
        return self.reference or f"Commande #{self.pk}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.reference:
            # Référence lisible construite à partir de l'identifiant : CMD-000042
            self.reference = f"CMD-{self.pk:06d}"
            super().save(update_fields=["reference"])

    def get_absolute_url(self):
        return reverse("commande_detail", args=[self.reference])

    @property
    def est_expiree_en_theorie(self):
        return self.statut == self.VALIDEE and self.echeance and timezone.now() >= self.echeance

    @property
    def montant_du(self):
        return self.total_ttc


class LigneCommande(models.Model):
    """Une ligne de commande. La livraison est aussi une ligne (produit vide)."""
    commande = models.ForeignKey(Commande, on_delete=models.CASCADE, related_name="lignes")
    produit = models.ForeignKey(Produit, on_delete=models.PROTECT, null=True, blank=True)
    reference = models.CharField(max_length=30)
    libelle = models.CharField(max_length=200)
    quantite = models.PositiveIntegerField()
    prix_unitaire_ht = champ_argent()
    taux_tva = models.DecimalField(max_digits=5, decimal_places=2)
    montant_ht = champ_argent()
    montant_tva = champ_argent()
    montant_ttc = champ_argent()
    quantite_retournee = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.libelle} x{self.quantite}"

    @property
    def est_livraison(self):
        return self.produit_id is None


class HistoriqueStatut(models.Model):
    """Trace de chaque changement de statut (qui, quand, pourquoi)."""
    commande = models.ForeignKey(Commande, on_delete=models.CASCADE, related_name="historique")
    ancien = models.CharField(max_length=20, blank=True)
    nouveau = models.CharField(max_length=20)
    note = models.CharField(max_length=250, blank=True)
    auteur = models.CharField(max_length=80, blank=True)
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["date", "id"]


class AppelClient(models.Model):
    """Note d'appel datée (confirmation téléphonique du paiement à la livraison)."""
    CONFIRME, SANS_REPONSE, ANNULE = "CONFIRME", "SANS_REPONSE", "ANNULE"
    RESULTATS = [(CONFIRME, "Confirmé"), (SANS_REPONSE, "Sans réponse"), (ANNULE, "Annulé par le client")]
    commande = models.ForeignKey(Commande, on_delete=models.CASCADE, related_name="appels")
    resultat = models.CharField(max_length=20, choices=RESULTATS)
    note = models.CharField(max_length=200, blank=True)
    auteur = models.CharField(max_length=80, blank=True)
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["date", "id"]


# =============================================================================
# Paiements
# =============================================================================
class Paiement(models.Model):
    """Un paiement (ou une tentative) rattaché à une commande."""
    A_ENCAISSER, ENCAISSE = "A_ENCAISSER", "ENCAISSE"           # COD
    EN_ATTENTE, PAYE, REFUSE = "EN_ATTENTE", "PAYE", "REFUSE"    # carte
    ANNULE, REMBOURSE = "ANNULE", "REMBOURSE"
    STATUTS = [(A_ENCAISSER, "À encaisser (COD)"), (ENCAISSE, "Encaissé (COD)"),
               (EN_ATTENTE, "En attente (carte)"), (PAYE, "Payé (carte)"), (REFUSE, "Refusé (carte)"),
               (ANNULE, "Annulé"), (REMBOURSE, "Remboursé")]
    commande = models.ForeignKey(Commande, on_delete=models.PROTECT, related_name="paiements")
    mode = models.CharField(max_length=10, choices=Commande.MODES)
    statut = models.CharField(max_length=20, choices=STATUTS)
    montant = champ_argent()
    devise = models.CharField(max_length=3, default="TND")
    transaction_passerelle = models.CharField(max_length=64, blank=True)
    date = models.DateTimeField(default=timezone.now)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["date", "id"]


class JournalPaiement(models.Model):
    """
    Journal de TOUTES les notifications et demandes envoyées à la passerelle.
    Ne contient JAMAIS de numéro de carte ni de secret.
    """
    ACCEPTEE, DOUBLON, REJETEE_SIGNATURE, REJETEE_MONTANT, REJETEE_INCONNUE, IGNOREE, REQUETE, RAPPROCHEMENT = (
        "ACCEPTEE", "DOUBLON", "REJETEE_SIGNATURE", "REJETEE_MONTANT", "REJETEE_INCONNUE", "IGNOREE", "REQUETE", "RAPPROCHEMENT")
    RESULTATS = [(ACCEPTEE, "Acceptée"), (DOUBLON, "Doublon ignoré (idempotence)"),
                 (REJETEE_SIGNATURE, "Rejetée : signature invalide"), (REJETEE_MONTANT, "Rejetée : montant ou devise"),
                 (REJETEE_INCONNUE, "Rejetée : commande inconnue"), (IGNOREE, "Ignorée (statut incompatible)"),
                 (REQUETE, "Requête envoyée à la passerelle"), (RAPPROCHEMENT, "Rapprochement")]
    date = models.DateTimeField(default=timezone.now)
    event_id = models.CharField(max_length=64, blank=True)
    reference_commande = models.CharField(max_length=30, blank=True)
    statut_annonce = models.CharField(max_length=20, blank=True)
    montant_annonce = models.CharField(max_length=30, blank=True)
    devise_annoncee = models.CharField(max_length=10, blank=True)
    resultat = models.CharField(max_length=20, choices=RESULTATS)
    detail = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "journal des paiements"
        verbose_name_plural = "journal des paiements"


class NotificationTraitee(models.Model):
    """Idempotence : un event_id ne peut être traité qu'une seule fois (contrainte UNIQUE)."""
    event_id = models.CharField(max_length=64, unique=True)
    date = models.DateTimeField(default=timezone.now)


# =============================================================================
# Factures et avoirs
# =============================================================================
class CompteurFacture(models.Model):
    """Compteur par type et par année ; verrouillé pendant l'attribution d'un numéro."""
    type = models.CharField(max_length=10)
    annee = models.PositiveIntegerField()
    dernier_numero = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("type", "annee")]


class FactureSuppressionInterdite(Exception):
    pass


class Facture(models.Model):
    FACTURE, AVOIR = "FACTURE", "AVOIR"
    TYPES = [(FACTURE, "Facture"), (AVOIR, "Avoir")]
    numero = models.CharField(max_length=20, unique=True)
    type = models.CharField(max_length=10, choices=TYPES)
    commande = models.ForeignKey(Commande, on_delete=models.PROTECT, related_name="documents")
    # Rempli seulement pour une FACTURE : garantit (UNIQUE) une seule facture par commande.
    commande_facturee = models.OneToOneField(Commande, on_delete=models.PROTECT, null=True, blank=True, related_name="facture")
    facture_origine = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="avoirs")
    date = models.DateTimeField(default=timezone.now)
    client_nom = models.CharField(max_length=120)
    client_adresse = models.CharField(max_length=300)
    total_ht = champ_argent()
    total_tva = champ_argent()
    total_ttc = champ_argent()
    motif = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["date", "id"]

    def __str__(self):
        return self.numero

    def delete(self, *args, **kwargs):
        raise FactureSuppressionInterdite("On ne supprime jamais une facture : émettre un avoir.")

    def get_absolute_url(self):
        return reverse("facture", args=[self.numero])


class LigneFacture(models.Model):
    facture = models.ForeignKey(Facture, on_delete=models.PROTECT, related_name="lignes")
    reference = models.CharField(max_length=30)
    libelle = models.CharField(max_length=200)
    quantite = models.IntegerField()
    prix_unitaire_ht = champ_argent()
    taux_tva = models.DecimalField(max_digits=5, decimal_places=2)
    montant_ht = champ_argent()
    montant_tva = champ_argent()
    montant_ttc = champ_argent()

    class Meta:
        ordering = ["id"]


# =============================================================================
# Passerelle de paiement en mode test : ces tables représentent le « serveur de la passerelle ».
# Elles ne contiennent AUCUN numéro de carte.
# =============================================================================
class TransactionPasserelle(models.Model):
    EN_ATTENTE, PAYE, REFUSE = "EN_ATTENTE", "PAYE", "REFUSE"
    STATUTS = [(EN_ATTENTE, "En attente"), (PAYE, "Payé"), (REFUSE, "Refusé")]
    jeton = models.CharField(max_length=64, unique=True)
    reference_commande = models.CharField(max_length=30)
    montant = champ_argent()
    devise = models.CharField(max_length=3)
    statut = models.CharField(max_length=20, choices=STATUTS, default=EN_ATTENTE)
    notification_envoyee = models.BooleanField(default=False)
    event_id = models.CharField(max_length=64, blank=True)
    date_creation = models.DateTimeField(default=timezone.now)
    date_reponse = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation"]
        verbose_name = "transaction (passerelle simulée)"


class ReglagesSimulation(models.Model):
    """Interrupteurs de démonstration (une seule ligne en base)."""
    passerelle_en_panne = models.BooleanField(default=False)

    class Meta:
        verbose_name = "réglages de simulation"
        verbose_name_plural = "réglages de simulation"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class MessageContact(models.Model):
    nom = models.CharField(max_length=100)
    email = models.EmailField()
    sujet = models.CharField(max_length=150)
    message = models.TextField()
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-date"]
        verbose_name = "message de contact"
