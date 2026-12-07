# 🏊‍♂️🚴‍♂️🏃‍♂️ ironman_app — Coach IA & Suivi Télémétrique

Application web locale développée avec **FastAPI** pour piloter une préparation **Ironman**. Elle centralise la télémétrie **Garmin Connect**, un planning macroscopique **Excel** et un moteur d'arbitrage par **IA (Google Gemini)** afin d'adapter chaque semaine d'entraînement à l'état physiologique réel de l'athlète.

---

## ✨ Fonctionnalités principales

* **Synchronisation Garmin Connect :** extraction automatique des séances (natation, cyclisme, course à pied) et des métriques physiologiques (fréquence cardiaque, allure/puissance, charge d'entraînement).
* **Suivi de charge & efficacité :** calcul et visualisation sur tableau de bord dynamique (**Chart.js**) de l'**ACWR** (*Acute:Chronic Workload Ratio*), de l'état de fatigue et du découplage / efficacité aérobie (**EF**).
* **Coach Macro (Gemini) :** génération d'un macro-planning complet (jusqu'à la course ou sur N semaines) à partir du profil d'entraînement actif et des 28 derniers jours Garmin. Le plan est construit par blocs de 8 semaines (un bloc incomplet est redemandé ; un plan qui reste incomplet n'est jamais importé), exporté en `.xlsx` puis importé en base.
* **Coach Hebdomadaire (Gemini) :** programme détaillé de la semaine, aligné sur la semaine correspondante du macro-planning, avec justification des écarts (`justification_ecart_excel`), étapes structurées envoyables sur la montre Garmin et date réelle de chaque séance.
* **Garde-fous communs aux deux coachs :** quotas fixes par discipline (0 = aucune séance), jours fixes, jours de repos obligatoires, plafonds des sorties longues (volume, consignes et étapes Garmin recalculés), semaine de course verrouillée. Chaque correction automatique est affichée sous le bilan du coach.
* **Import de planning macroscopique (`.xlsx`) :** lecture du programme théorique semaine par semaine et suivi de l'avancement ; les séances réalisées (même jour, même discipline qu'une activité Garmin ou manuelle) passent automatiquement à « Fait ».
* **Base locale privée (SQLite) :** stockage local dans `data/ironman.db` incluant les séances saisies manuellement (ex. renforcement musculaire) sans les renvoyer vers des services tiers.

### FC de repos et zone 2

* **FC de repos :** Garmin la calcule comme la plus basse moyenne sur 30 min de la journée. Si la montre n'est pas portée la nuit, elle est relevée en journée et surestimée. Toutes les valeurs plausibles (30 à 120 BPM) sont conservées ; la **FC de repos de référence** est la médiane des nuits mesurées (jours avec HRV ou score de sommeil) des 30 derniers jours, ou à défaut le quartile bas des relevés. Elle est affichée sur le tableau de bord et transmise au coach.
* **FC max :** 2e plus haute FC max de séance (course et vélo, 12 derniers mois), chaque valeur étant vérifiée sur la courbe cardiaque pour écarter les pics isolés.
* **Plafond Z2 automatique :** méthode de Karvonen, FC repos + 68 % de (FC max − FC repos), borné entre 125 et 175 BPM. Le temps « Z2 et en dessous » / « au-dessus » de chaque séance totalise toujours sa durée.
* **Nom des séances envoyées à Garmin :** préfixé par l'objectif du profil actif (ex. Ironman en 2027 → `IM27`, 70.3 en 2028 → `70.3 2028`).

### Semaine planifiée

Une seule règle pour toute l'application : **du lundi au vendredi**, le coach planifie la **semaine en cours** ; **le samedi et le dimanche**, il planifie la **semaine suivante**. En cours de semaine, les jours déjà passés ne sont plus planifiés et les séances déjà réalisées sont déduites des quotas.

### État de forme de la semaine

Le bouton **Générer Training IA** ouvre la fenêtre « Ton état cette semaine » : *Rien à signaler*, *En forme*, *Fatigué(e)*, *Malade* ou *Blessé(e)*, avec des précisions facultatives (500 caractères au plus).

* **Prise en compte par le coach :** l'état et les précisions sont transmis au coach hebdomadaire avant les données Garmin. Fatigue, maladie et blessure priment sur les quotas du profil et sur le volume prévu par le macro-planning (semaine allégée, pas d'intensité, repos si besoin). Le coach explique en tête de ses ajustements comment il en a tenu compte.
* **Blessure :** les sports cochés « à éviter » sont retirés du programme par le garde-fou, ainsi que les enchaînements vélo-course qui les contiennent et le déblocage vélo de la veille de course si le vélo est à éviter. Leurs séances peuvent être remplacées par un autre sport, au-delà de son quota fixe, mais jamais pour un sport au quota 0. Le nombre de remplacements est limité aux séances libérées : le quota fixe restant du sport à éviter ou, s'il est en IA auto, son nombre moyen de séances par semaine sur les 28 derniers jours.
* **Suivi :** l'état apparaît en tête des points clés du plan. Il est enregistré avec le rapport et transmis au coach la semaine suivante. Un état déclaré il y a moins de 14 jours est proposé à nouveau à l'ouverture de la fenêtre.
* **API :** `POST /api/generer-training` accepte un corps JSON facultatif `{"etat": "blessure", "precisions": "…", "disciplines_a_eviter": ["course"]}`. Sans corps, le comportement est celui d'avant.

### Objectifs intermédiaires

Un profil peut contenir, en plus de sa compétition principale, des **courses intermédiaires** (ex. un 10 km pendant la prépa d'un Ironman). Elles se règlent dans **Profil & Objectifs** (bloc 1), avec pour chacune : nom, date, sport (course à pied, vélo, natation, triathlon / multisport), distance, chrono visé et **niveau d'envie de performer**.

| Niveau | Effet sur le programme |
|---|---|
| **1 — Pour le plaisir** | Course d'entraînement, sans affûtage : elle remplace une séance de sa discipline et le volume de la semaine ne change pas. |
| **2 — Bien performer** | Pas de séance dure ni longue les 2 jours avant ; veille limitée à une séance facile de 45 min, lendemain à une séance de récupération d'1 h ; le reste de la prépa continue. |
| **3 — Performance maximale** | Semaine allégée d'environ 30 %, veille limitée à 30 min, repos complet le lendemain puis quelques jours faciles. |

* **Coachs :** les courses à venir (ou courues depuis moins de 14 jours) et les règles de leur niveau sont transmises au coach macro et au coach hebdomadaire. La compétition principale reste prioritaire : son affûtage n'est jamais décalé.
* **Garde-fou commun :** le jour J, la course est ajoutée au programme (« Course à pied — Objectif », « Vélo — Objectif », « Natation — Objectif » ou « Compétition — Objectif intermédiaire »), avec une durée tirée du chrono visé ou estimée d'après tes seuils. Elle compte comme une séance de sa discipline dans les quotas. Aux niveaux 2 et 3 (et pour un triathlon), le jour J est réservé à la course ; la veille et le lendemain sont encadrés comme décrit ci-dessus (une seule séance gardée : si elle est trop longue ou intense, elle devient une séance courte et facile ; un renforcement reste, en version légère), et aucune séance n'y est déplacée. Une course dont le sport est déclaré « à éviter » (blessure) n'est pas programmée.
* **Affichage :** la prochaine course apparaît dans l'en-tête à côté de la compétition principale, et les séances de course sont mises en évidence en rose dans le programme.

---

## 🗂️ Architecture du projet

```text
ironman_app/
├── app.py                      # Application FastAPI (montage des routes et de l'interface)
├── config.py                   # Variables d'environnement (.env) et paramètres globaux
├── Lancer_Ironman.bat          # Lancement rapide sous Windows (http://127.0.0.1:7255)
├── core/
│   ├── database.py             # Connexion SQLite, création et migration des tables
│   ├── repositories.py         # Requêtes métier (profils, activités, contexte macro, suivi « Fait »)
│   └── utils.py                # Règle de la semaine planifiée, disciplines, lecture tolérante des valeurs
├── routers/                    # Routes API : coach, macro_plan, profile, workouts
├── services/
│   ├── coach_unifier.py        # Contexte athlète unifié, appel Gemini régulé, garde-fous communs
│   ├── prompts.py              # Coach Hebdomadaire (prompt + validation du JSON)
│   ├── gemini_macro_planner.py # Coach Macro (génération par blocs de 8 semaines)
│   ├── excel_macro_exporter.py # Export .xlsx du macro-planning IA
│   ├── excel_service.py        # Import / export des plannings Excel
│   ├── garmin_service.py       # Garmin Connect : activités, récupération, envoi des séances
│   └── metrics_service.py      # Zones, ACWR, découplage, efficacité aérobie
├── static/                     # Interface web (index.html, css/, js/ en modules ES)
└── data/                       # Base SQLite et fichiers locaux (ignorés par Git, sauf exemples)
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
pip install fastapi uvicorn google-genai garminconnect openpyxl python-dotenv
```

### 3. Configuration (`.env`)
Crée un fichier `.env` à la racine du projet pour renseigner tes identifiants locaux (ce fichier est ignoré par Git) :

```env
GEMINI_API_KEY="ta_cle_api_gemini"
GARMIN_EMAIL="ton.email@exemple.com"
GARMIN_PASSWORD="ton_mot_de_passe_garmin"
# Optionnel : modèle Gemini (sinon la valeur par défaut de config.py)
# GEMINI_MODEL="..."
# Optionnel : emplacements (un chemin relatif part du dossier du projet, quel que soit le dossier de lancement)
# DB_PATH="data/ironman.db"
# GARMIN_TOKEN_DIR=".garmin_tokens"
```

### 4. Lancement de l'application
* **Sous Windows :** double-clique sur `Lancer_Ironman.bat`.
* **En ligne de commande :**
  ```bash
  uvicorn app:app --host 127.0.0.1 --port 7255 --reload
  ```
Ouvre ensuite ton navigateur à l'adresse `http://127.0.0.1:7255/`.

> **Sécurité :** l'application n'a pas d'authentification et agit sur ton compte Garmin. Elle écoute donc uniquement sur ton PC (`127.0.0.1`). N'utilise `--host 0.0.0.0` que sur un réseau de confiance.

## 📊 Format du fichier Excel à importer (`.xlsx`)

L'importeur (`services/excel_service.py`) accepte un classeur **Excel (`.xlsx`)** (ou un fichier Google Sheets exporté au format `.xlsx`). Il détecte automatiquement les onglets hebdomadaire et quotidien grâce à leurs en-têtes de colonnes, normalise les dates (`AAAA-MM-JJ` ou `JJ/MM–JJ/MM`) ainsi que les durées en minutes, et alimente la base locale `ironman.db`.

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

> **Note :** D'autres onglets informatifs (comme `À lire` ou `Repères & Nutrition`) peuvent être présents dans le classeur sans perturber l'importation. La ligne d'en-tête est recherchée parmi les 10 premières lignes : elle doit contenir au moins 3 libellés courts, dont `Semaine` et `Discipline` (onglet quotidien) ou `Volume total` (onglet hebdomadaire).
>
> À chaque nouvel import, les semaines déjà commencées de l'ancien plan sont archivées (table `planning_macro_archive`) pour que l'alerte « cycle 3:1 » du coach garde l'historique prévu/réalisé.
