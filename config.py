import os
from pathlib import Path
from dotenv import load_dotenv

# Dossier du projet : tous les chemins relatifs (base, Excel, jetons Garmin, interface) partent d'ici,
# quel que soit le dossier depuis lequel l'application est lancée.
BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")


def chemin_projet(valeur: str) -> str:
    """Retourne un chemin absolu : un chemin relatif est résolu depuis le dossier du projet."""
    chemin = Path(valeur).expanduser()
    return str(chemin if chemin.is_absolute() else BASE_DIR / chemin)



GARMIN_EMAIL = os.getenv("GARMIN_EMAIL")
GARMIN_PASSWORD = os.getenv("GARMIN_PASSWORD")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# Nombre de jours d'historique Garmin à synchroniser (30 par défaut si absent du .env)
JOURS_SYNCHRO = int(os.getenv("JOURS_SYNCHRO", 30))

# Paramètres techniques non sensibles (conservés dans config.py et sur GitHub)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
#GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
# Modèle dédié à un coach (facultatif ; vide = GEMINI_MODEL), ex. un modèle plus puissant pour le macro-planning
GEMINI_MODEL_MACRO = os.getenv("GEMINI_MODEL_MACRO", "")
GEMINI_MODEL_HEBDO = os.getenv("GEMINI_MODEL_HEBDO", "")
DB_PATH = chemin_projet(os.getenv("DB_PATH", "data/ironman.db"))
EXCEL_PATH = chemin_projet(os.getenv("EXCEL_PATH", "data/Programme_final_IRONMAN_V3.xlsx"))
# Jetons de session Garmin Connect (réutilisés pour éviter une reconnexion à chaque synchro)
GARMIN_TOKEN_DIR = chemin_projet(os.getenv("GARMIN_TOKEN_DIR", ".garmin_tokens"))
STATIC_DIR = str(BASE_DIR / "static")