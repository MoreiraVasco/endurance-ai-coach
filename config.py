import os
from dotenv import load_dotenv

load_dotenv()

GARMIN_EMAIL = os.getenv("GARMIN_EMAIL")
GARMIN_PASSWORD = os.getenv("GARMIN_PASSWORD")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# Nombre de jours d'historique Garmin à synchroniser (30 par défaut si absent du .env)
JOURS_SYNCHRO = int(os.getenv("JOURS_SYNCHRO", 30))

# Paramètres techniques non sensibles (conservés dans config.py et sur GitHub)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
#GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
DB_PATH = os.getenv("DB_PATH", "data/ironman.db")
EXCEL_PATH = os.getenv("EXCEL_PATH", "data/Programme_final_IRONMAN_V3.xlsx")