# Darna Miel

Boutique en ligne de miel tunisien : thym (zaatar), romarin (klil), fleur d'oranger (zhar), eucalyptus, jujubier (sidr) et toutes fleurs, en pots de 250 g, 500 g et 1 kg, avec des coffrets cadeaux et des accessoires.

Développée avec **Django 4.2 LTS**. Livraison dans toute la Tunisie, paiement à la livraison ou par carte.

> Le paiement par carte fonctionne en **mode test** : aucune carte n'est débitée et aucun numéro de carte n'est enregistré.

---

## Fonctionnalités

**Boutique**
- Catalogue par catégories, recherche, une fiche par miel avec choix du format (250 g, 500 g, 1 kg).
- Panier, commande et compte client : inscription, connexion, mot de passe oublié, historique des commandes.
- Livraison par zones (Grand Tunis, Nord, Sahel et Centre, Sud), frais recalculés en direct.
- Paiement à la livraison (jusqu'à 500 TND) ou par carte, sur une page de paiement séparée.
- Factures et avoirs consultables en ligne.
- Pages légales : CGV, mentions légales, confidentialité, livraison et paiement, contact.
- Affichage adapté au téléphone, bandeau de cookies.

**Espace de gestion** (`/gestion/`, réservé à l'équipe)
- Suivi des commandes : confirmation par appel, préparation, expédition, livraison, retours totaux ou partiels.
- Caisse du jour : montant dû, montant encaissé, écarts.
- Factures et avoirs, journal des paiements, mouvements de stock.
- Rapprochement avec la passerelle de paiement.

**Fiabilité**
- **Stock** : réservation atomique à la validation, verrouillage des lignes. Deux clients ne peuvent pas acheter le dernier pot, et le stock ne devient jamais négatif (contraintes `CHECK`).
- **Montants** : calculs en `Decimal` avec 3 décimales (millimes). La TVA est calculée ligne par ligne, avec HT + TVA = TTC.
- **Factures** : numérotation continue `FA-AAAA-00001`. Une facture n'est jamais supprimée : une annulation ou un retour crée un avoir `AV-…`.
- **Paiement par carte** : seul le serveur de la passerelle confirme un paiement.
  - Il envoie une notification signée **HMAC-SHA256**, vérifiée en temps constant.
  - Les notifications sont idempotentes (une notification rejouée ne fait rien de plus).
  - Le montant et la devise sont contrôlés.
  - Une commande non payée expire après 15 minutes et libère son stock.
  - Un rapprochement rattrape les notifications perdues.
- **Sécurité** :
  - secrets dans des variables d'environnement ;
  - protection CSRF ;
  - connexion bloquée 15 minutes après 5 essais ratés ;
  - redirections limitées au site ;
  - cookies sécurisés et HSTS en HTTPS.

## Technologies

| | |
|---|---|
| Langage | Python 3.12 / 3.13 |
| Framework | Django 4.2 LTS |
| Base de données | MySQL / MariaDB (local), PostgreSQL (en ligne) |
| En ligne | Render, gunicorn, WhiteNoise |
| Interface | Gabarits Django, CSS sur mesure, JavaScript léger (sans framework) |

---

## Installation locale (Windows)

**Prérequis :**
- [XAMPP](https://www.apachefriends.org), avec MySQL démarré ;
- [Python 3.12 ou plus récent](https://www.python.org), installé avec l'option « Add python.exe to PATH ».

**Lancement :** double-cliquer sur `lancer.bat`. Le script :
1. crée l'environnement virtuel et installe les dépendances ;
2. génère le fichier `.env` avec des secrets aléatoires ;
3. crée la base `darna_market` (utf8mb4) et ses tables ;
4. importe le catalogue et les clients de `donnees_demo/` ;
5. crée les comptes de démonstration ;
6. ouvre **http://127.0.0.1:8000/**.

En local, les e-mails (confirmation de commande, mot de passe oublié) s'affichent dans la fenêtre du serveur.

| Script | Rôle |
|---|---|
| `lancer.bat` | installe et lance le site |
| `reinitialiser.bat` | supprime la base et repart de zéro |
| `sauvegarde.bat` | exporte la base dans `sauvegardes/` |

<details><summary>Installation manuelle</summary>

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env          &REM puis remplir DJANGO_SECRET_KEY et PASSERELLE_SECRET_HMAC
.venv\Scripts\python manage.py creer_base
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py importer_csv
.venv\Scripts\python manage.py creer_comptes_demo
.venv\Scripts\python manage.py runserver
```
</details>

### Comptes de démonstration (local)

| Rôle | Identifiant | Mot de passe |
|---|---|---|
| Administrateur | `admin` | `DarnaAdmin2026!` |
| Client | `client@darna-miel.example` | `ClientMiel2026!` |

Ces mots de passe ne servent qu'en local. Ils se changent dans `.env` (`DEMO_ADMIN_PASSWORD`, `DEMO_CLIENT_PASSWORD`). En ligne, le mot de passe administrateur est généré par l'hébergeur.

### Cartes de test

| Numéro | Résultat |
|---|---|
| `4242 4242 4242 4242` | paiement accepté |
| `4000 0000 0000 0002` | paiement refusé |

Date d'expiration : n'importe quelle date future. Cryptogramme : 3 chiffres au choix.

---

## Mise en ligne sur Render

Le fichier `render.yaml` décrit tout le déploiement :
- une base **PostgreSQL** ;
- le **service web** : `build.sh` installe, collecte les fichiers statiques, applique les migrations, importe le catalogue et crée les comptes, puis `gunicorn` lance le site ;
- les **secrets**, générés par Render.

1. Pousser le dépôt sur GitHub.
2. Sur [render.com](https://render.com) : **New → Blueprint**, choisir le dépôt, puis **Apply**.
3. Le site est publié en HTTPS sur `https://<nom>.onrender.com`.

Le mot de passe administrateur se lit dans Render : service `darna-miel` → **Environment** → `DEMO_ADMIN_PASSWORD`.

À savoir sur l'offre gratuite :
- le site se met en veille après 15 minutes sans visite (premier chargement d'environ 1 minute) ;
- la base PostgreSQL gratuite expire au bout de 30 jours.

### Variables d'environnement

| Variable | Rôle |
|---|---|
| `DJANGO_SECRET_KEY` | clé secrète Django |
| `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_HTTPS` | mode, domaines autorisés, HTTPS |
| `DATABASE_URL` | base PostgreSQL (en ligne) ; sinon `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` (MySQL) |
| `PASSERELLE_SECRET_HMAC` | secret de signature des notifications de paiement |
| `COMMANDE_EXPIRATION_MINUTES`, `COD_MONTANT_MAX`, `COD_APPELS_MAX` | règles de commande |
| `DEMO_ADMIN_PASSWORD`, `DEMO_CLIENT_PASSWORD` | comptes de démonstration |

Modèle sans valeurs : `.env.example`. Le fichier `.env` n'est jamais versionné.

---

## Règles de la boutique

| Règle | Valeur |
|---|---|
| Devise | dinar tunisien (TND), 3 décimales |
| TVA | miel 7 %, coffrets 13 %, accessoires et livraison 19 % |
| Livraison (HT) | Grand Tunis 6,000 · Nord 7,500 · Sahel et Centre 7,000 · Sud 10,000 |
| Paiement à la livraison | jusqu'à 500,000 TND TTC ; commande annulée après 3 appels sans réponse |
| Commande par carte non payée | expire après 15 minutes, stock libéré |
| Paiement reçu après expiration | commande réactivée si le stock est disponible, sinon remboursée |
| Facture | à la livraison encaissée (paiement à la livraison) ou à la confirmation du paiement (carte) |

### Statuts d'une commande

```mermaid
stateDiagram-v2
    [*] --> A_confirmer : paiement à la livraison
    [*] --> Validee : carte (stock réservé 15 min)
    A_confirmer --> En_preparation : appel confirmé
    A_confirmer --> Annulee : annulation / 3 appels sans réponse
    Validee --> Payee : notification vérifiée
    Validee --> Expiree : 15 min sans paiement
    Validee --> Annulee
    Expiree --> Payee : paiement tardif, stock disponible
    Expiree --> Remboursee : paiement tardif, stock épuisé
    Payee --> En_preparation
    Payee --> Annulee : remboursement + avoir
    En_preparation --> Expediee
    En_preparation --> Annulee
    Expediee --> Livree : encaissement + facture
    Expediee --> Retournee : refus / client absent
    Livree --> Retournee : retour + avoir
```

Tout autre passage est refusé (table `TRANSITIONS` dans `boutique/workflow.py`). Chaque changement est historisé.

---

## Import du catalogue

```bat
.venv\Scripts\python manage.py importer_csv --produits chemin\produits.csv --clients chemin\clients.csv
```

- Format : séparateur `;`, UTF-8, décimales avec `,` ou `.`.
- Produits : la clé est la colonne `reference`. Une référence existante est mise à jour, sans créer de doublon.
- Clients : la clé est l'e-mail. Le client choisit son mot de passe avec « mot de passe oublié ».
- Chaque import produit un rapport dans `rapports/` : lignes lues, créées, mises à jour, et lignes rejetées avec la raison.

## Tests

```bat
.venv\Scripts\python manage.py test boutique
```

**41 tests**, répartis dans 4 fichiers :

| Fichier | Contenu |
|---|---|
| `test_parcours.py` | achat complet, comptes, panier, livraison, factures, administration, import, pages légales, sécurité |
| `test_paiement.py` | paiement à la livraison et par carte : refus, expiration, notifications rejouées, falsifiées ou perdues, remboursements, retours, panne |
| `test_concurrence.py` | 5 acheteurs simultanés pour le dernier article : un seul gagnant |
| `test_design.py` | cartes produit et choix du format |

## Organisation du code

```
darna/settings.py              configuration (variables d'environnement)
boutique/models.py             produits, stock, commandes, paiements, factures, journaux
boutique/argent.py             calculs en Decimal, TVA par ligne
boutique/stock.py              réservation atomique, décompte, libération, retours
boutique/workflow.py           statuts et transitions, paiement à la livraison, expiration
boutique/factures.py           factures et avoirs numérotés sans trou
boutique/passerelle.py         passerelle de paiement en mode test
boutique/notifications.py      réception des notifications (HMAC, idempotence)
boutique/rapprochement.py      rapprochement boutique / passerelle
boutique/import_csv.py         import CSV avec rapport
boutique/views*.py             boutique, page de paiement, espace de gestion
boutique/management/commands/  creer_base, importer_csv, creer_comptes_demo,
                               expirer_commandes, rapprocher, sauvegarder, restaurer
donnees_demo/                  catalogue et clients de démonstration
render.yaml, build.sh          déploiement sur Render
```

## Crédits photos

- `oranger.jpg` : « Honey and Clementines », Roberta Sorge (Unsplash), CC0.
- `cuillere.jpg` : « Honey dipper », Matankic, CC0.
- `fleurs.jpg` : « Runny hunny », Scott Bauer, USDA ARS, domaine public.
- `rucher.jpg` : « Abeilles sur un cadre (Colmar) », Gzen92, CC BY-SA 4.0.
- Les autres photos sont des images d'illustration, à remplacer par des photos de nos produits avant une exploitation commerciale.
