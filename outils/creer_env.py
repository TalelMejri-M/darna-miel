"""
Crée le fichier .env à partir de .env.example, avec des secrets ALÉATOIRES.
Utilisé par lancer.bat au premier lancement. Ne remplace jamais un .env existant.
"""
import secrets
from pathlib import Path

racine = Path(__file__).resolve().parent.parent
env, modele = racine / ".env", racine / ".env.example"
if env.exists():
    print(".env existe déjà : rien à faire.")
else:
    texte = modele.read_text(encoding="utf-8")
    texte = texte.replace("DJANGO_SECRET_KEY=\n", f"DJANGO_SECRET_KEY={secrets.token_urlsafe(50)}\n")
    texte = texte.replace("PASSERELLE_SECRET_HMAC=\n", f"PASSERELLE_SECRET_HMAC={secrets.token_hex(32)}\n")
    env.write_text(texte, encoding="utf-8")
    print(".env créé avec des secrets aléatoires (ce fichier ne va jamais sur GitHub).")
