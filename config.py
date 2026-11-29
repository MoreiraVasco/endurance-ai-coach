import os
from dotenv import load_dotenv

# Charge les variables depuis le fichier .env situé à la racine du projet
load_dotenv()

# Secrets lus depuis .env (jamais envoyés sur GitHub)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GARMIN_EMAIL = os.getenv("GARMIN_EMAIL")
GARMIN_PASSWORD = os.getenv("GARMIN_PASSWORD")

# Paramètres techniques non sensibles (conservés dans config.py et sur GitHub)
GEMINI_MODEL = "gemini-4-hydrogen"
DB_PATH = "ironman.db"