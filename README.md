🏊‍♂️🚴‍♂️🏃‍♂️ Ironman App — Coach IA & Suivi Physiologique

Application web locale développée en Python (FastAPI) permettant de piloter une préparation Ironman en croisant un planning d'entraînement théorique (Excel) avec les données physiologiques réelles issues de Garmin Connect, arbitrées par un coach intelligent propulsé par Google Gemini.

🎯 Objectif du projet

Un plan d'entraînement statique ne tient pas compte de la fatigue accumulée au fil des semaines. ironman_app agit comme un couche d'adaptation hebdomadaire :

Importe la semaine cible depuis le fichier Excel de périodisation (Programme_final_IRONMAN_V3.xlsx).

Synchronise les activités et métriques physiologiques depuis Garmin Connect (charge aiguë/chronique ACWR, état de fatigue, découplage aérobie).

Génère un programme hebdomadaire ajusté via Gemini, en justifiant systématiquement chaque modification (ou maintien) par rapport au plan Excel initial (justification_ecart_excel).

✨ Fonctionnalités principales

Synchronisation Garmin Connect (garmin_service.py) : récupération automatique des dernières séances et stockage persistant des jetons d'authentification dans .garmin_tokens/.

Lecture du plan directeur (excel_service.py) : extraction des séances prévues (natation, vélo, course à pied, bricks, phases de travail) pour la semaine à venir.

Arbitrage par Coach IA (coach_service.py) :

Analyse croisée entre le volume/intensité prévus sur Excel et l'état de forme Garmin.

Génération structurée au format JSON.

Explication détaillée sur chaque séance (justification_ecart_excel) pour comprendre pourquoi une séance est maintenue, allégée ou réorganisée.

Tableau de bord web (app.py & static/) : interface locale claire pour synchroniser Garmin, lancer la génération hebdomadaire et consulter les séances détaillées.

Base de données locale (database.py) : historisation des séances synchronisées et des plans générés dans ironman.db (SQLite).

🗂️ Architecture du projet

ironman_app/
├── app.py                  # Serveur FastAPI et routes API (/api/dashboard, /api/sync-garmin, etc.)
├── coach_service.py        # Intégration Google Gemini, prompt système et génération du plan JSON
├── garmin_service.py       # Connexion et extraction des données Garmin Connect
├── excel_service.py        # Lecture et parsing du planning Excel de référence
├── database.py             # Gestion de la base SQLite (ironman.db)
├── config.py               # Chargement des variables d'environnement et paramètres modèles
├── Lancer_Ironman.bat      # Script de démarrage rapide sous Windows
├── static/                 # Interface frontend (HTML, CSS, app.js)
├── .env                    # Secrets locaux (non versionné)
└── .gitignore              # Exclusion des secrets, tokens, base SQLite et fichiers Excel


🚀 Installation et configuration

1. Prérequis

Python 3.11+

Un compte Garmin Connect

Une clé API Google Gemini (Google AI Studio)

2. Installation des dépendances

Clone le dépôt puis installe les bibliothèques nécessaires :

git clone https://github.com/MoreiraVasco/ironman_app.git
cd ironman_app
pip install fastapi uvicorn google-genai python-dotenv garminconnect openpyxl


3. Configuration des variables d'environnement

Crée un fichier .env à la racine du projet et renseigne tes identifiants :

GEMINI_API_KEY="votre_cle_api_gemini"
GARMIN_EMAIL="votre.email@exemple.com"
GARMIN_PASSWORD="votre_mot_de_passe_garmin"


4. Fichier Excel de référence

Place ton fichier de planification (Programme_final_IRONMAN_V3.xlsx) à la racine du dossier ironman_app (celui-ci est automatiquement ignoré par Git pour préserver tes données personnelles).

💻 Utilisation

Démarrage rapide (Windows)

Double-clique simplement sur Lancer_Ironman.bat pour démarrer le serveur local et ouvrir l'interface.

Démarrage manuel (Terminal)

uvicorn app:app --reload


Ouvre ensuite ton navigateur à l'adresse : http://127.0.0.1:8000

Clique sur Synchroniser Garmin pour récupérer tes dernières séances et mettre à jour ta charge d'entraînement.

Lance la génération du programme pour obtenir tes séances de la semaine accompagnées des justifications d'écart par rapport au planning Excel.

🔒 Sécurité & Confidentialité

Ce dépôt est configuré via .gitignore pour ne jamais exposer de données sensibles :

Les clés API et mots de passe restent isolés dans .env.

Les sessions Garmin (.garmin_tokens/), l'historique sportif (ironman.db) et le tableur personnel (*.xlsx) restent strictement locaux sur ta machine.
