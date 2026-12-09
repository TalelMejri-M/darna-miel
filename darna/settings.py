"""
Configuration Django du projet « Darna Miel ».

Tous les secrets (clé Django, mot de passe MySQL, secret HMAC de la passerelle)
sont lus dans le fichier .env, qui n'est jamais envoyé sur GitHub.
"""
import os
from decimal import Decimal
from pathlib import Path

import pymysql
from dotenv import load_dotenv

# PyMySQL se fait passer pour « mysqlclient » : Django l'utilise alors comme driver MySQL.
pymysql.install_as_MySQLdb()

BASE_DIR = Path(__file__).resolve().parent.parent

# Lecture du fichier .env (s'il existe) dans les variables d'environnement.
load_dotenv(BASE_DIR / ".env")


def env_bool(nom, defaut=False):
    """Lit une variable d'environnement « True/False »."""
    return os.getenv(nom, str(defaut)).strip().lower() in ("1", "true", "yes", "oui")


# --- Sécurité -----------------------------------------------------------------
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    raise RuntimeError(
        "DJANGO_SECRET_KEY est vide : copie .env.example en .env et remplis-le "
        "(ou lance simplement lancer.bat qui le fait pour toi)."
    )

DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = [h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = []

# En ligne sur Render : l'adresse publique est fournie par l'hébergeur.
RENDER_HOST = os.getenv("RENDER_EXTERNAL_HOSTNAME")
if RENDER_HOST:
    ALLOWED_HOSTS.append(RENDER_HOST)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_HOST}")

# Cookies protégés contre JavaScript, protection contre l'affichage dans un cadre.
SESSION_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
# Ces réglages s'activent uniquement quand le site est en HTTPS (site en ligne).
if env_bool("DJANGO_HTTPS", False):
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 3600
    # L'hébergeur termine le HTTPS puis transmet la requête au site : on lui fait confiance pour le dire.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# --- Applications ---------------------------------------------------------------
INSTALLED_APPS = [
    "boutique",   # en premier : ses gabarits (connexion, mot de passe) passent avant ceux de l'admin
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "darna.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "boutique.context_processors.boutique",
            ],
        },
    },
]

WSGI_APPLICATION = "darna.wsgi.application"

# --- Base de données : MySQL/MariaDB de XAMPP, en utf8mb4 ---------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.getenv("DB_NAME", "darna_market"),
        "USER": os.getenv("DB_USER", "root"),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "3306"),
        "OPTIONS": {
            "charset": "utf8mb4",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
        "TEST": {"CHARSET": "utf8mb4", "COLLATION": "utf8mb4_unicode_ci"},
    }
}

# En ligne : base PostgreSQL de l'hébergeur, donnée par la variable DATABASE_URL.
if os.getenv("DATABASE_URL"):
    import dj_database_url

    DATABASES = {"default": dj_database_url.parse(os.environ["DATABASE_URL"], conn_max_age=600)}

# --- Mots de passe ----------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "connexion"
LOGIN_REDIRECT_URL = "accueil"
LOGOUT_REDIRECT_URL = "accueil"

# --- Langue, fuseau horaire --------------------------------------------------------
LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Africa/Tunis"
USE_I18N = True
USE_TZ = True

# --- Fichiers statiques (CSS, images, JS) ------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
if os.getenv("RENDER"):
    # En ligne : fichiers compressés et mis en cache longtemps (nom avec empreinte).
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }


DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- E-mails : affichés dans la console (fenêtre noire), aucun envoi réel ------------
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = "Darna Miel <ne-pas-repondre@darna-miel.example>"

# --- Cache (sert à limiter les essais de connexion répétés) --------------------------
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --- Règles métier -------------------------------------------------------------------
DEVISE = "TND"
COMMANDE_EXPIRATION_MINUTES = int(os.getenv("COMMANDE_EXPIRATION_MINUTES", "15"))
COD_MONTANT_MAX = Decimal(os.getenv("COD_MONTANT_MAX", "500.000"))
COD_APPELS_MAX = int(os.getenv("COD_APPELS_MAX", "3"))
CONNEXION_ESSAIS_MAX = 5          # essais ratés avant blocage temporaire
CONNEXION_BLOCAGE_SECONDES = 900  # 15 minutes

# --- Passerelle de paiement (mode test) ----------------------------------------------
PASSERELLE_SECRET_HMAC = os.getenv("PASSERELLE_SECRET_HMAC", "")
if not PASSERELLE_SECRET_HMAC:
    raise RuntimeError("PASSERELLE_SECRET_HMAC est vide dans .env.")

# --- Journal (logs) : paiements et stock, sans numéro de carte ni secret ---------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "[{asctime}] {levelname} {name} : {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "loggers": {
        "boutique": {"handlers": ["console"], "level": "INFO"},
        # erreurs du serveur visibles dans le journal de l'hébergeur, même avec DEBUG=False
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
    },
}
