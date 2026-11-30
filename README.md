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
Ouvre ensuite ton navigateur à l'adresse `(http://localhost:8000/)`.

## 📊 Format du fichier Excel à importer (`.xlsx`)

L'importeur (`excel_service.py`) accepte un classeur **Excel (`.xlsx`)** (ou un fichier Google Sheets exporté au format `.xlsx`). Il détecte automatiquement les onglets hebdomadaire et quotidien grâce à leurs en-têtes de colonnes, normalise les dates (`AAAA-MM-JJ` ou `JJ/MM–JJ/MM`) ainsi que les durées en minutes, et alimente la base locale `ironman.db`.

### 1. Onglet `Planning_Hebdo_Import` (Vue macroscopique hebdomadaire)

Définit le volume cible et les directives globales de chaque semaine d'entraînement :

| Colonne | Format / Exemple | Description |
| :--- | :--- | :--- |
| **`Semaine`** | `S01`, `S02`... | Identifiant unique de la semaine |
| **`Date début`** | `2026-10-05` | Date du lundi (format ISO `AAAA-MM-JJ`) |
| **`Date fin`** | `2026-10-11` | Date du dimanche (format ISO `AAAA-MM-JJ`) |
| **`Phase`** | `Base`, `Seuil/tempo`, `Assimilation` | Bloc de périodisation en cours |
| **`Volume total (min)`** | `465` | Volume hebdomadaire total en minutes |
| **`Natation`** | `95` | Volume natation prévu (en minutes) |
| **`Vélo`** | `250` | Volume cyclisme prévu (en minutes) |
| **`CAP`** | `120` | Volume course à pied prévu (en minutes) |
| **`Musculation`** | `0` | Volume renforcement prévu (en minutes) |
| **`Consignes clés`** | `CAP Z2 < 150 bpm \| Vélo long : 60-70 g glucides/h` | Règles et priorités transmises au Coach IA |

---

### 2. Onglet `Planning quotidien` (Détail séance par séance)

Décrit chaque séance journalière servant de référence de comparaison au Coach IA (`justification_ecart_excel`) :

| Colonne | Format / Exemple | Description |
| :--- | :--- | :--- |
| **`Semaine`** | `S09` | Identifiant de la semaine (doit correspondre à l'onglet hebdo) |
| **`Date début`** | `2026-11-30` | Date du lundi de la semaine (`AAAA-MM-JJ`) |
| **`Dates`** | `30/11–06/12` | Plage de dates lisible de la semaine |
| **`Phase`** | `Seuil/tempo` | Nom de la phase d'entraînement |
| **`Jour`** | `Lun`, `Mar`, `Mer`, `Jeu`, `Ven`, `Sam`, `Dim` | Jour de la semaine |
| **`Discipline`** | `Natation`, `Vélo`, `CAP`, `Repos`, `Musculation` | Sport ou jour de repos |
| **`Durée min`** | `65` (`0` si repos) | Durée cible en minutes |
| **`Distance cible`** | `11.5 km`, `1.9 km`, `85 km` | Distance indicative de la séance |
| **`Intensité`** | `Z1/Z2`, `Z2`, `Seuil`, `Technique`, `Repos` | Zone cardiaque ou filière travaillée |
| **`Contenu`** | `Échauffement Z2 + 5x5 min seuil (récup 2 min)` | Structure détaillée de la séance |
| **`Nutrition / consigne`** | `60-70 g glucides/h + 500-750 ml/h` | Protocole d'hydratation, nutrition ou limite FC |
| **`Statut séance`** | `À faire`, `Fait`, `Partiel`, `Annulé` | État d'avancement (les semaines `À faire` sont ciblées en priorité) |
| **`RPE réel`** *(optionnel)* | `6` | Ressenti d'effort sur 10 |
| **`Notes`** *(optionnel)* | Texte libre | Observations complémentaires |

> **Note :** D'autres onglets informatifs (comme `À lire` ou `Repères & Nutrition`) peuvent être présents dans le classeur sans perturber l'importation.
