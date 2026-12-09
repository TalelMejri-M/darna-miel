"""Formulaires du site (Django vérifie les données et ajoute le jeton CSRF)."""
import uuid

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User

from .models import Commande, ZoneLivraison


class CommandeForm(forms.Form):
    nom_complet = forms.CharField(label="Nom et prénom", max_length=120)
    email = forms.EmailField(label="E-mail")
    telephone = forms.RegexField(label="Téléphone", regex=r"^\+?[0-9 ]{8,15}$",
                                 error_messages={"invalid": "Numéro invalide (8 chiffres minimum)."})
    adresse = forms.CharField(label="Adresse", max_length=200)
    ville = forms.CharField(label="Ville", max_length=80)
    zone = forms.ModelChoiceField(label="Zone de livraison", queryset=ZoneLivraison.objects.all(), empty_label=None)
    mode_paiement = forms.ChoiceField(label="Mode de paiement", choices=Commande.MODES, widget=forms.RadioSelect,
                                      initial=Commande.COD)
    accepte_cgv = forms.BooleanField(label="J'ai lu et j'accepte les conditions générales de vente")
    # Clé unique générée à l'affichage du formulaire : protège contre le double clic sur « Commander ».
    cle_idempotence = forms.CharField(widget=forms.HiddenInput, max_length=64)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            self.initial.setdefault("cle_idempotence", uuid.uuid4().hex)


class InscriptionForm(UserCreationForm):
    email = forms.EmailField(label="E-mail")
    first_name = forms.CharField(label="Prénom", max_length=60)
    last_name = forms.CharField(label="Nom", max_length=60)

    class Meta:
        model = User
        fields = ("email", "first_name", "last_name")

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError("Un compte existe déjà avec cet e-mail. Utilisez « mot de passe oublié ».")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = self.cleaned_data["email"]   # on se connecte avec son e-mail
        user.email = self.cleaned_data["email"]
        if commit:
            user.save()
        return user


class ConnexionForm(AuthenticationForm):
    username = forms.CharField(label="E-mail (ou identifiant)", max_length=150)


class ContactForm(forms.Form):
    nom = forms.CharField(max_length=100)
    email = forms.EmailField(label="E-mail")
    sujet = forms.CharField(max_length=150)
    message = forms.CharField(widget=forms.Textarea(attrs={"rows": 5}), max_length=3000)


class PasserelleCarteForm(forms.Form):
    """Formulaire de la PASSERELLE simulée (pas de la boutique)."""
    numero = forms.CharField(label="Numéro de carte", max_length=23,
                             widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "numeric",
                                                           "placeholder": "1234 5678 9012 3456"}))
    expiration = forms.RegexField(label="Expiration (MM/AA)", regex=r"^(0[1-9]|1[0-2])/\d{2}$",
                                  widget=forms.TextInput(attrs={"placeholder": "MM/AA", "autocomplete": "off"}))
    cvc = forms.RegexField(label="CVC", regex=r"^\d{3}$", widget=forms.PasswordInput(attrs={"autocomplete": "off"}))
    perdre_notification = forms.BooleanField(
        label="Mode test : ne pas transmettre la notification à la boutique (simule une perte)", required=False)
