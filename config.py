import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Nom et version de l'application (fenêtre Windows, installateur) : version à augmenter pour chaque nouvel installateur
NOM_APPLICATION = "Endurance AI Coach"
VERSION = "1.5.0"

# Dossier du projet (code et interface), quel que soit le dossier depuis lequel l'application est lancée.
BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")


def chemin_projet(valeur: str) -> str:
    """Chemin absolu d'un fichier du code : un chemin relatif part du dossier du projet."""
    chemin = Path(valeur).expanduser()
    return str(chemin if chemin.is_absolute() else BASE_DIR / chemin)


# Dossier des données (base, jetons des montres, clés) : celui du projet par défaut. ENDURANCE_DATA_DIR le place
# ailleurs (serveur Linux, installateur Windows), pour qu'une mise à jour du code n'y touche jamais.
DATA_DIR = Path(chemin_projet(os.getenv("ENDURANCE_DATA_DIR") or ".")).resolve()
if DATA_DIR != BASE_DIR:
    # Réglages avancés propres à cette installation (sans remplacer ceux déjà définis)
    load_dotenv(DATA_DIR / ".env")


def chemin_donnees(valeur: str) -> str:
    """Chemin absolu d'une donnée : un chemin relatif part du dossier des données (DATA_DIR)."""
    chemin = Path(valeur).expanduser()
    return str(chemin if chemin.is_absolute() else DATA_DIR / chemin)



# Facultatifs depuis que l'IA du coach et le compte Garmin se renseignent sur le site (bouton ⚙ et fenêtre ⌚) :
# ces valeurs du .env ne servent plus que de secours (la clé saisie sur le site est prioritaire).
GARMIN_EMAIL = os.getenv("GARMIN_EMAIL")
GARMIN_PASSWORD = os.getenv("GARMIN_PASSWORD")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# Nombre de jours d'historique Garmin à synchroniser (30 par défaut si absent du .env)
JOURS_SYNCHRO = int(os.getenv("JOURS_SYNCHRO", 30))

# Paramètres techniques non sensibles (conservés dans config.py et sur GitHub)
# Modèle Gemini utilisé quand la connexion de la fenêtre ⚙ n'en choisit pas (les autres IA ont toujours le leur)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
# Modèle dédié à un coach (facultatif ; vide = GEMINI_MODEL), ex. un modèle plus puissant pour le macro-planning
GEMINI_MODEL_MACRO = os.getenv("GEMINI_MODEL_MACRO", "")
GEMINI_MODEL_HEBDO = os.getenv("GEMINI_MODEL_HEBDO", "")
# Base SQLite : data/endurance.db. Une base créée sous l'ancien nom par les premières versions reste utilisée tant
# qu'elle n'est pas renommée ; seul le serveur la renomme, à son démarrage (core.database.adopter_nom_actuel_base).
BASE_PAR_DEFAUT = chemin_donnees("data/endurance.db")
ANCIENNE_BASE_PAR_DEFAUT = chemin_donnees("data/ironman.db")
if os.getenv("DB_PATH"):
    DB_PATH = chemin_donnees(os.getenv("DB_PATH"))
elif os.path.exists(ANCIENNE_BASE_PAR_DEFAUT) and not os.path.exists(BASE_PAR_DEFAUT):
    DB_PATH = ANCIENNE_BASE_PAR_DEFAUT
else:
    DB_PATH = BASE_PAR_DEFAUT
# Jetons de session Garmin Connect (réutilisés pour éviter une reconnexion à chaque synchro)
GARMIN_TOKEN_DIR = chemin_donnees(os.getenv("GARMIN_TOKEN_DIR", ".garmin_tokens"))
# Connexion COROS (jetons OAuth du serveur officiel, propres à ce PC) et adresse de la passerelle COROS
COROS_TOKEN_DIR = chemin_donnees(os.getenv("COROS_TOKEN_DIR", ".coros_tokens"))
COROS_MCP_GATEWAY = os.getenv("COROS_MCP_GATEWAY", "https://mcp.coros.com")
# Secrets saisis sur le site (clés des IA du coach, e-mail Garmin), chiffrés avec le compte Windows
CONNEXIONS_DIR = chemin_donnees(os.getenv("CONNEXIONS_DIR", ".connexions"))
STATIC_DIR = str(BASE_DIR / "static")

# Noms d'hôte acceptés en plus de 127.0.0.1, localhost et des adresses Tailscale (*.ts.net), séparés par des virgules
# (ex. « monserveur.lan » si l'application est ouverte sous ce nom). « * » désactive ce contrôle (déconseillé).
HOTES_AUTORISES = [h.strip().lower() for h in os.getenv("ENDURANCE_HOTES_AUTORISES", "").split(",") if h.strip()]

# Avertissement de mise à jour : seul le programme Windows installé (PyInstaller) cherche une version plus récente dans
# les « Releases » de ce dépôt GitHub, au plus une fois par jour. ENDURANCE_VERIFIER_MAJ=0 ou 1 force le choix.
DEPOT_GITHUB = "MoreiraVasco/endurance-ai-coach"
URL_DERNIERE_VERSION = os.getenv(
    "ENDURANCE_URL_MISE_A_JOUR", f"https://api.github.com/repos/{DEPOT_GITHUB}/releases/latest"
)
VERIFIER_MISES_A_JOUR = os.getenv("ENDURANCE_VERIFIER_MAJ", "1" if getattr(sys, "frozen", False) else "0") == "1"
