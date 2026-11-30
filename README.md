# 🏊‍♂️🚴‍♂️🏃‍♂️ ironman_app — Coach IA & Suivi Télémétrique

Application web locale développée avec **FastAPI** pour piloter une préparation **Ironman**. Elle centralise la télémétrie **Garmin Connect**, un planning macroscopique **Excel** et un moteur d'arbitrage par **IA (Google Gemini)** afin d'adapter chaque semaine d'entraînement à l'état physiologique réel de l'athlète.

---

## ✨ Fonctionnalités principales

* **Synchronisation Garmin Connect :** extraction automatique des séances (natation, cyclisme, course à pied) et des métriques physiologiques (fréquence cardiaque, allure/puissance, charge d'entraînement).
* **Suivi de charge & efficacité :** calcul et visualisation sur tableau de bord dynamique (**Chart.js**) de l'**ACWR** (*Acute:Chronic Workload Ratio*), de l'état de fatigue et du découplage / efficacité aérobie (**EF**).
* **Import de planning macroscopique (`.xlsx`) :** lecture du programme théorique semaine par semaine et suivi de l'avancement.
* **Génération & arbitrage par IA (Gemini) :** création du programme hebdomadaire détaillé au format JSON structuré, avec justification systématique des écarts par rapport au planning Excel (`justification_ecart_excel`).
* **Base locale privée (SQLite) :** stockage local dans `ironman.db` incluant les séances saisies manuellement (ex. renforcement musculaire) sans les renvoyer vers des services tiers.

---

## 🗂️ Architecture du projet

```text
ironman_app/
├── app.py               # Serveur FastAPI et routes API (/api/dashboard, /api/sync-garmin, etc.)
├── coach_service.py     # Intégration Google Gemini, prompt engineering et validation JSON
├── garmin_service.py    # Authentification et récupération des données Garmin Connect
├── excel_service.py     # Lecture et import des plannings d'entraînement Excel (.xlsx)
├── database.py          # Gestion de la base SQLite locale (ironman.db)
├── config.py            # Chargement des variables d'environnement et paramètres globaux
├── Lancer_Ironman.bat   # Script de lancement rapide sous Windows
└── static/              # Interface web (HTML/CSS/JS) et graphiques Chart.js
```

---

## 🚀 Installation et démarrage

### 1. Prérequis
* **Python 3.11+**
* Un compte **Garmin Connect**
* Une clé API **Google Gemini**

### 2. Installation des dépendances
```bash
git clone https://github.com/MoreiraVasco/ironman_app.git
cd ironman_app
pip install fastapi uvicorn google-genai garminconnect pandas openpyxl python-dotenv
```

### 3. Configuration (`.env`)
Crée un fichier `.env` à la racine du projet pour renseigner tes identifiants locaux (ce fichier est ignoré par Git) :

```env
GEMINI_API_KEY="ta_cle_api_gemini"
GARMIN_EMAIL="ton.email@exemple.com"
GARMIN_PASSWORD="ton_mot_de_passe_garmin"
```

### 4. Lancement de l'application
* **Sous Windows :** double-clique sur `Lancer_Ironman.bat`.
* **En ligne de commande :**
  ```bash
  uvicorn app:app --host 0.0.0.0 --port 8000 --reload
  ```
Ouvre ensuite ton navigateur à l'adresse `[http://127.0.0.1:8000](http://127.0.0.1:8000)`.
