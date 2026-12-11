# 🏊‍♂️🚴‍♂️🏃‍♂️ ironman_app — Coach IA & Suivi Télémétrique

Application web locale développée avec **FastAPI** pour piloter une préparation **Ironman**. Elle centralise la télémétrie **Garmin Connect**, un planning macroscopique **Excel** et un moteur d'arbitrage par **IA (Google Gemini)** afin d'adapter chaque semaine d'entraînement à l'état physiologique réel de l'athlète.

---

## ✨ Fonctionnalités principales

* **Synchronisation de la montre (Garmin ou COROS) :** extraction automatique des séances (natation, cyclisme, course à pied) et des métriques physiologiques (fréquence cardiaque, allure/puissance, charge d'entraînement, HRV, sommeil). Voir [Montre connectée](#montre-connectée-garmin-ou-coros).
* **Suivi de charge & efficacité :** calcul et visualisation sur tableau de bord dynamique (**Chart.js**) de l'**ACWR** (*Acute:Chronic Workload Ratio*), de l'état de fatigue et du découplage / efficacité aérobie (**EF**).
* **Coach Macro (Gemini) :** génération d'un macro-planning complet (jusqu'à la course ou sur N semaines) à partir du profil d'entraînement actif et des 28 derniers jours Garmin. S01 repart du niveau de la dernière semaine de charge réelle, calculé par l'app sur les 4 dernières semaines complètes (sans la semaine en cours ni les semaines allégées, sous 85 % de la plus chargée) : même volume de natation + vélo + course (±5 %, au plus 1,3 fois la moyenne de ces semaines après une coupure) et sorties longues vélo et course au moins égales aux dernières faites. La suite de la saison (montée, semaines allégées, pic, affûtage) est calculée par l'app : voir [Structure de saison](#structure-de-saison-macro-planning). L'onglet `Reperes_Objectifs` de l'Excel montre ce repère et ce que S01 en a fait. Le plan est construit par blocs de 8 semaines (un bloc incomplet est redemandé ; un plan qui reste incomplet n'est jamais importé), exporté en `.xlsx` puis importé en base. Chaque bloc obtenu est gardé en base : si la génération s'interrompt (Google saturé, quota journalier…), la relancer d'ici le vendredi de la même semaine, avec le même profil (réglages inchangés) et le même nombre de semaines, reprend au premier bloc manquant : les semaines déjà générées ne sont pas redemandées à Gemini, même après une synchro Garmin ou une réactivation du profil, et le repère de départ de S01 reste celui de la première tentative.
* **Coach Hebdomadaire (Gemini) :** programme détaillé de la semaine, aligné sur la semaine correspondante du macro-planning, avec justification des écarts (`justification_ecart_excel`), étapes structurées envoyables sur la montre Garmin et date réelle de chaque séance.
* **Garde-fous communs aux deux coachs :** quotas fixes par discipline (0 = aucune séance), jours fixes, jours de repos obligatoires, plafonds des sorties longues (volume, consignes et étapes Garmin recalculés), semaine de course verrouillée. Chaque correction automatique est affichée sous le bilan du coach.
* **Contrôles de charge de la semaine (garde-fou commun) :**
  * **Volume :** le volume d'endurance (natation + vélo + course à pied, déjà réalisé compris) peut dépasser de 10 % le volume prévu : celui de la semaine du macro-planning, figé à l'import, sinon le volume cible du profil. Au-delà, les séances d'endurance les plus longues sont raccourcies (d'un quart au plus, jamais sous 30 min), jamais une course ni une séance intense. Dans le macro-planning, une semaine à plus de 5 % sous le volume visé par la structure de saison est complétée : ses séances faciles d'endurance sont allongées (d'un quart au plus, 15 % en course à pied, plafonds de sortie longue du profil respectés). Les courses, les séances intenses, la veille et le lendemain d'un objectif ne sont jamais allongés, ni la semaine d'un objectif de niveau 2 ou 3. Pour le coach hebdomadaire, un programme à plus de 10 % sous le volume du macro-planning est seulement signalé.
  * **Intensité :** au plus 2 séances intenses de vélo ou de course à pied (seuil, VMA, Z4-Z5) par semaine dans les phases légères (base, reprise, récupération, assimilation, affûtage, semaine de course), 3 dans les autres (développement, seuil, endurance, spécifique, pic…), et jamais deux jours intenses de suite. La séance en trop devient une endurance facile de même durée. La natation, le tempo (Z3) et l'allure Ironman ne comptent pas comme intenses ; une course compte toujours comme intense.
  * **Règles d'agencement cochées dans le profil :** séance intense la veille d'une sortie longue rendue facile ; sorties longues vélo et course à pied séparées sur les deux jours du week-end ; natation et course à pied jamais intenses le même jour (seule règle où la natation intense compte).
  * La semaine de la compétition principale n'est pas plafonnée en volume (affûtage).
* **Import de planning macroscopique (`.xlsx`) :** lecture du programme théorique semaine par semaine et suivi de l'avancement ; les séances réalisées (même jour, même discipline qu'une activité Garmin ou manuelle) passent automatiquement à « Fait ».
* **Base locale privée (SQLite) :** stockage local dans `data/ironman.db` incluant les séances saisies manuellement (ex. renforcement musculaire) sans les renvoyer vers des services tiers.

### En-tête

* **Profil ▾** (nom du profil actif) : « Profil & Objectifs » et « Seuils & Zones ».
* **Ajouter ▾** : séance de muscu, import d'un planning Excel.
* **⌚ Montre ▾ | Sync** : « Sync » importe les séances et la récupération de la montre choisie ; le menu ⌚ propose « Enrichir les séances » et « Montre et compte ».
* **Générer Training IA** : programme de la semaine, après la fenêtre d'[état de forme](#état-de-forme-de-la-semaine).
* **⚙** : clés API Gemini du coach IA et compte de la montre (fenêtre « Connexions »).
* **Ligne de la saison**, sous les boutons : course visée et compte à rebours, prochaine course intermédiaire, phase et volume cible. Un clic sur une course ouvre « Profil & Objectifs ».
* Sous 1024 px de large, les boutons passent sous le titre et l'en-tête ne reste plus fixé en haut de l'écran.

### Montre connectée (Garmin ou COROS)

* **Choix de la marque :** dans l'en-tête, « Montre et compte » (menu ⌚) ouvre la fenêtre « Montre connectée ». « Sync » et « Enrichir les séances » utilisent la montre choisie ; changer de montre ne supprime rien, les séances déjà importées restent dans l'historique.
* **Garmin :** connexion depuis la fenêtre ⌚ avec l'e-mail et le mot de passe du compte Garmin Connect, puis le code de validation si Garmin en envoie un (e-mail ou SMS). Le mot de passe n'est jamais enregistré : seuls les jetons de session restent sur le PC, dans `.garmin_tokens/` (ignoré par Git). « Reconnecter » sert quand la session a expiré.
* **COROS :** connexion par le serveur officiel de COROS. « Connecter mon compte COROS » ouvre la page COROS dans un nouvel onglet : l'athlète s'y connecte et autorise l'accès, l'application ne voit jamais son mot de passe. Les jetons restent sur le PC dans `.coros_tokens/` (ignoré par Git) ; la connexion dure 180 jours et se prolonge à chaque synchro.
* **Données COROS :** séances détaillées lues dans leur fichier FIT (courbe, tours, zones cardiaques, puissance, SWOLF), HRV de nuit, FC de repos, score de sommeil et état de récupération (affiché à la place du Training Readiness). COROS limite les fichiers FIT à **50 par 24 h** : au-delà, les séances arrivent en résumé (durée, distance, FC, charge) avec un badge « résumé », et « Enrichir les séances » (menu ⌚) les complète plus tard (10 par clic, les plus récentes d'abord).
* **Envoi des séances :** « Envoyer Garmin » ou « Envoyer COROS », sur chaque séance du plan, la place dans le calendrier de la montre choisie ; la montre la récupère à sa prochaine synchronisation (pour COROS, avec l'app COROS). Échauffement, séries, récupérations et retour au calme gardent leurs cibles de FC, d'allure ou de puissance ; une étape sans durée ni distance se termine au bouton tour.
* **Particularités COROS :** COROS ne reçoit que la course à pied, le vélo et le trail, d'aujourd'hui à J+90 ; pour les autres séances (natation, renforcement, enchaînement, date passée), la carte l'indique à la place du bouton. L'allure n'est pas une cible possible à vélo. Une série de plus de 20 répétitions est découpée en blocs successifs, et un trail qui comporte des étapes en durée part en course à pied (à lancer en mode Trail Run sur la montre). Les consignes de la séance et de ses étapes vont dans sa description (1 000 caractères au plus). Renvoyer une séance la met à jour au lieu de la doubler, tant qu'elle n'est pas réalisée : `.coros_tokens/seances_envoyees.json` garde la trace des envois. COROS ne laisse pas une application supprimer ni déplacer une séance : si un nouveau plan change la date d'une séance déjà envoyée, supprime l'ancienne dans l'app COROS.
* **Diagnostic :** COROS répond surtout en texte libre. Si une donnée manque après une synchro, le bouton « Diagnostic » de la fenêtre enregistre les réponses brutes de COROS (dont le calendrier des 7 prochains jours) dans `data/diagnostic_coros.json`, sans mot de passe ni jeton, pour adapter la lecture.

### FC de repos et zone 2

* **FC de repos :** Garmin la calcule comme la plus basse moyenne sur 30 min de la journée. Si la montre n'est pas portée la nuit, elle est relevée en journée et surestimée. Toutes les valeurs plausibles (30 à 120 BPM) sont conservées ; la **FC de repos de référence** est la médiane des nuits mesurées (jours avec HRV ou score de sommeil) des 30 derniers jours, ou à défaut le quartile bas des relevés. Elle est affichée sur le tableau de bord et transmise au coach.
* **FC max :** 2e plus haute FC max de séance (course et vélo, 12 derniers mois), chaque valeur étant vérifiée sur la courbe cardiaque pour écarter les pics isolés.
* **Plafond Z2 automatique :** méthode de Karvonen, FC repos + 68 % de (FC max − FC repos), borné entre 125 et 175 BPM. Le temps « Z2 et en dessous » / « au-dessus » de chaque séance totalise toujours sa durée.
* **Nom des séances envoyées à la montre (Garmin ou COROS) :** préfixé par l'objectif du profil actif (ex. Ironman en 2027 → `IM27`, 70.3 en 2028 → `70.3 2028`).

### Semaine planifiée

Une seule règle pour toute l'application : **du lundi au vendredi**, le coach planifie la **semaine en cours** ; **le samedi et le dimanche**, il planifie la **semaine suivante**. En cours de semaine, les jours déjà passés ne sont plus planifiés et les séances déjà réalisées sont déduites des quotas.

### État de forme de la semaine

Le bouton **Générer Training IA** ouvre la fenêtre « Ton état cette semaine » : *Rien à signaler*, *En forme*, *Fatigué(e)*, *Malade* ou *Blessé(e)*, avec des précisions facultatives (500 caractères au plus).

* **Prise en compte par le coach :** l'état et les précisions sont transmis au coach hebdomadaire avant les données Garmin. Fatigue, maladie et blessure priment sur les quotas du profil et sur le volume prévu par le macro-planning (semaine allégée, pas d'intensité, repos si besoin). Le coach explique en tête de ses ajustements comment il en a tenu compte.
* **Blessure :** les sports cochés « à éviter » sont retirés du programme par le garde-fou, ainsi que les enchaînements vélo-course qui les contiennent et le déblocage vélo de la veille de course si le vélo est à éviter. Leurs séances peuvent être remplacées par un autre sport, au-delà de son quota fixe, mais jamais pour un sport au quota 0. Le nombre de remplacements est limité aux séances libérées : le quota fixe restant du sport à éviter ou, s'il est en IA auto, son nombre moyen de séances par semaine sur les 28 derniers jours.
* **Suivi :** l'état apparaît en tête des points clés du plan. Il est enregistré avec le rapport et transmis au coach la semaine suivante. Un état déclaré il y a moins de 14 jours est proposé à nouveau à l'ouverture de la fenêtre.
* **API :** `POST /api/generer-training` accepte un corps JSON facultatif `{"etat": "blessure", "precisions": "…", "disciplines_a_eviter": ["course"]}`. Sans corps, le comportement est celui d'avant.

### Structure de saison (macro-planning)

L'application calcule elle-même, sans appel Gemini, la nature et le volume de chaque semaine du macro-planning (`services/structure_saison.py`). Le **volume cible** du profil est un **total renfo compris** : c'est le volume du pic de la préparation. La structure est construite à rebours depuis la course principale :

| Période | Règle |
|---|---|
| **Semaine de course et affûtage** | Ironman : 3 semaines, à 80 % puis 65 % du pic, puis environ 40 % la semaine de course (hors course, sans renfo). 70.3 ou moins : 2 semaines, à 65 % puis 40 %. |
| **Pic** | 3 semaines au volume du pic juste avant l'affûtage, soit 4 à 5 semaines avant la course. |
| **Avant le pic** | Cycles de 3 semaines de charge et 1 semaine allégée (-30 % par rapport à la semaine de charge qui précède). Les cycles sont alignés sur la course : les semaines allégées tombent aux mêmes dates, quel que soit le jour de la génération. |
| **Premier cycle** | Il tient compte des semaines de charge réelles enchaînées juste avant S01. S01 n'est allégée que si l'athlète sort d'au moins 2 semaines de charge. La semaine allégée est avancée en S01 s'il en sort de 3 et que la prochaine est encore à 2 semaines ou plus. |
| **Montée** | Elle part de la dernière semaine de charge réelle (repère de S01, renfo compris) et ne dépasse jamais +8 % d'une semaine de charge à la suivante. Le mode se choisit dans **Profil & Objectifs** (bloc 2, « Montée du volume jusqu'au pic ») : **Régulière** (par défaut) donne la même hausse à chaque semaine de charge, pour atteindre le volume cible au début du pic ; **Au plus vite** applique +8 % à chaque semaine de charge jusqu'au volume cible, puis le maintient jusqu'au pic. Si le temps manque, le pic reste sous le volume cible, et l'Excel le signale. |
| **Objectif intermédiaire de niveau 3** | Sa semaine devient une semaine allégée, sans décaler le pic ni l'affûtage. |

* **Renfo :** la part de renfo comptée dans chaque total est celle de la dernière semaine de charge réelle. Sans renfo enregistré, c'est 45 min par séance du quota fixe ; c'est 0 si ce quota est nul.
* **Ce que reçoit Gemini :** pour chaque bloc, la phase, le type de chaque semaine et son volume total visé (renfo compris, ±5 %). L'application impose la phase et le marquage « Assimilation » des semaines allégées et d'affûtage. Le garde-fou complète une semaine trop légère et raccourcit une semaine trop chargée (voir *Contrôles de charge*).
* **Sans date de course :** le cycle de l'athlète se poursuit (une semaine allégée après 3 semaines de charge), et la montée va jusqu'à la dernière semaine de charge du plan.
* **Sans historique d'entraînement** (aucun repère de départ) : Gemini fixe la progression comme avant, avec une semaine allégée (-30 %) toutes les 4 semaines.
* **Excel :** l'onglet `Reperes_Objectifs` résume la montée (« Volume hebdo cible ») et le calendrier : semaines allégées, affûtage et course (« Structure de saison (app) »). L'onglet `Macro_Hebdo` ajoute en dernière colonne le « Volume visé app (min) » de chaque semaine ; cette colonne est ignorée au réimport.
* **Coach hebdomadaire :** inchangé. Il suit la semaine importée du macro-planning, avec son volume figé à l'import.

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

### Appels à Gemini

* **Clés API :** saisies dans la fenêtre ⚙ « Connexions » de l'en-tête (clé gratuite sur Google AI Studio). Plusieurs clés nommées peuvent être enregistrées (10 au plus) ; une seule sert à la fois et « Utiliser » passe sur une autre dès l'appel suivant. Chaque clé est vérifiée auprès de Google sans génération (rien n'est décompté du quota), puis enregistrée sur le PC dans `.connexions/` (ignoré par Git), chiffrée avec le compte Windows : copiée sur un autre PC ou lue depuis un autre compte, elle est inutilisable. Le serveur ne renvoie jamais une clé à l'interface, seulement ses 4 derniers caractères. Une clé `GEMINI_API_KEY` du `.env` s'ajoute à la liste en un clic (« Ajouter à la liste »). Sans clé, la fenêtre s'ouvre au lieu de lancer la génération ; une erreur de quota ou de clé refusée nomme la clé en cause. Les quotas gratuits de Google sont comptés par projet : deux clés d'un même projet partagent le même quota.
* **Réponse structurée :** chaque coach impose à Gemini la structure exacte de sa réponse : champs et types, jours de la semaine, types d'étapes et de cibles Garmin, et le nombre exact de semaines de chaque bloc du macro-planning. Si l'API refuse cette structure, l'appel est refait sans elle ; la réponse passe de toute façon par les garde-fous.
* **Relance automatique :** une relance après une erreur temporaire de Google ou du réseau (500, 502, 503, 504 : attente d'une minute, car une saturation de Google dure souvent plus de quelques secondes et chaque essai peut compter dans le quota journalier de l'offre gratuite), une limite de requêtes par minute (429 : délai indiqué par Google, 60 s au plus) ou une réponse vide / JSON invalide. Un quota journalier épuisé n'est pas relancé.
* **Modèle par coach :** `GEMINI_MODEL_MACRO` et `GEMINI_MODEL_HEBDO` (facultatifs, dans le `.env`) choisissent un modèle différent pour le coach macro (ex. un modèle plus puissant : il est appelé rarement mais structure toute la saison) ou pour le coach hebdomadaire. Sans eux, les deux coachs utilisent `GEMINI_MODEL`. Si le modèle dédié reste indisponible (quota, saturation, réponse inexploitable, modèle introuvable ou réservé aux comptes payants), l'appel bascule sur `GEMINI_MODEL`. Exemple (décembre 2026) : `GEMINI_MODEL_MACRO="gemini-4-neon"`, plus puissant que `gemini-4-hydrogen` mais non disponible avec une clé gratuite : il faut activer la facturation du projet Google AI Studio, qui rend alors payants tous les appels de cette clé.

---

## 🗂️ Architecture du projet

```text
ironman_app/
├── app.py                      # Application FastAPI (montage des routes et de l'interface)
├── config.py                   # Variables d'environnement (.env), dossiers du code et des données
├── Lancer_Ironman.bat          # Lancement rapide sous Windows (http://127.0.0.1:7255)
├── requirements.txt            # Dépendances Python, aux versions testées
├── deploiement/
│   ├── Envoyer_vers_Linux.bat  # Installe ou met à jour l'application sur un serveur Linux, par SSH
│   ├── envoyer_vers_linux.ps1  # Lancé par le .bat : envoi du code, copie facultative de la base
│   ├── linux/installer.sh      # Côté serveur : Python 3.13 (uv), dépendances, service systemd
│   ├── Fabriquer_installateur_Windows.bat  # Produit dist\EnduranceAICoach-Setup-<version>.exe, à partager
│   └── windows/                # Lanceur (fenêtre dédiée), recettes PyInstaller et Inno Setup, notice
├── core/
│   ├── database.py             # Connexion SQLite, création et migration des tables
│   ├── secrets_locaux.py       # Secrets saisis sur le site (chiffrés avec le compte Windows)
│   ├── cles_gemini.py          # Clés API Gemini nommées, dont une seule utilisée à la fois
│   ├── repositories.py         # Requêtes métier (profils, activités, contexte macro, suivi « Fait »)
│   └── utils.py                # Règle de la semaine planifiée, disciplines, lecture tolérante des valeurs
├── routers/                    # Routes API : accueil, coach, connexions, macro_plan, montre, profile, workouts
├── services/
│   ├── coach_unifier.py        # Contexte athlète unifié, appel Gemini régulé, garde-fous communs
│   ├── prompts.py              # Coach Hebdomadaire (prompt + validation du JSON)
│   ├── gemini_macro_planner.py # Coach Macro (génération par blocs de 8 semaines)
│   ├── structure_saison.py     # Structure de saison du macro (cycles 3+1, montée, pic, affûtage), sans Gemini
│   ├── excel_macro_exporter.py # Export .xlsx du macro-planning IA
│   ├── excel_service.py        # Import / export des plannings Excel
│   ├── garmin_service.py       # Garmin Connect : activités, récupération, envoi des séances
│   ├── coros_service.py        # COROS : connexion officielle, activités, récupération, diagnostic
│   ├── coros_seances.py        # COROS : envoi des séances du plan au calendrier (création ou mise à jour)
│   ├── fit_decoder.py          # Lecture des fichiers FIT (format standard des montres)
│   ├── activite_fit.py         # Séance de l'application construite depuis un fichier FIT
│   └── metrics_service.py      # Zones, ACWR, découplage, efficacité aérobie
├── static/                     # Interface web (index.html, css/, img/, js/ en modules ES, vendor/ : Tailwind et Chart.js)
└── data/                       # Base SQLite et fichiers locaux (ignorés par Git, sauf exemples)
```

---

## 🚀 Installation et démarrage

### 1. Prérequis
* **Python 3.11+**
* Un compte **Garmin Connect** ou **COROS**
* Une clé API **Google Gemini**

### 2. Installation des dépendances
```bash
git clone https://github.com/MoreiraVasco/ironman_app.git
cd ironman_app
pip install -r requirements.txt
```

### 3. Connexions (depuis le site)
Aucun fichier à créer : au premier lancement, la fenêtre ⚙ « Connexions » s'ouvre pour saisir une clé API Gemini (d'autres peuvent être ajoutées ensuite), et le compte de la montre se connecte dans la fenêtre ⌚ (Garmin : e-mail, mot de passe et code de validation ; COROS : page officielle COROS).

Le fichier `.env` à la racine du projet (ignoré par Git) devient **facultatif**. Il sert aux réglages avancés ci-dessous ; une clé `GEMINI_API_KEY` ou des identifiants `GARMIN_EMAIL` / `GARMIN_PASSWORD` qu'il contiendrait encore restent lus en secours, mais une clé saisie sur le site est prioritaire :

```env
# Optionnel : modèle Gemini (sinon la valeur par défaut de config.py)
# GEMINI_MODEL="..."
# Optionnel : modèle dédié au coach macro et/ou au coach hebdomadaire (sinon GEMINI_MODEL)
# GEMINI_MODEL_MACRO="gemini-4-neon"
# GEMINI_MODEL_HEBDO="..."
# Optionnel : dossier des données (base, jetons des montres, clés) ; par défaut, le dossier du projet
# ENDURANCE_DATA_DIR="D:/endurance-donnees"
# Optionnel : emplacements (un chemin relatif part du dossier des données, quel que soit le dossier de lancement)
# DB_PATH="data/ironman.db"
# GARMIN_TOKEN_DIR=".garmin_tokens"
# COROS_TOKEN_DIR=".coros_tokens"
# CONNEXIONS_DIR=".connexions"
```

### 4. Lancement de l'application
* **Sous Windows :** double-clique sur `Lancer_Ironman.bat`.
* **En ligne de commande :**
  ```bash
  uvicorn app:app --host 127.0.0.1 --port 7255 --reload
  ```
Ouvre ensuite ton navigateur à l'adresse `http://127.0.0.1:7255/`.

> **Sécurité :** l'application n'a pas d'authentification et agit sur ton compte Garmin ou COROS ; c'est aussi elle qui enregistre la clé Gemini et connecte le compte de la montre. Elle écoute donc uniquement sur ton PC (`127.0.0.1`), et ses fenêtres de connexion refusent les demandes envoyées par un autre site ouvert dans le navigateur. N'utilise `--host 0.0.0.0` que sur un réseau de confiance.

### 5. Serveur Linux et Tailscale (PC + téléphone)

L'application peut tourner sur une petite machine Linux toujours allumée (testé sur une Jetson Xavier NX, JetPack 5 / Ubuntu 20.04). Le PC et le téléphone l'ouvrent alors dans leur navigateur grâce à **Tailscale**, et toutes les données restent sur ce serveur. N'utilise qu'une installation à la fois, le serveur ou le PC : sinon, tu auras deux bases qui divergent.

* **Prérequis :** Linux 64 bits avec systemd, et une connexion SSH par clé depuis le PC (par exemple un alias `xavier` dans `~/.ssh/config`). Le Python du système n'est pas utilisé : `uv` installe Python 3.13 dans le dossier de l'application.
* **Installation et mises à jour, depuis le PC :** double-clique sur `deploiement\Envoyer_vers_Linux.bat` (cible SSH `xavier`), ou lance-le avec `-Cible utilisateur@machine`. Il envoie le code, jamais le `.env`, la base, les jetons ni les clés, puis l'installe. La version précédente est gardée, et reprise si la nouvelle ne démarre pas.
* **Copier ta base sur le serveur :** `deploiement\Envoyer_vers_Linux.bat -CopierBase`. La base qui était sur le serveur est gardée en `avant-copie.ironman.db`. Les clés Gemini et la montre sont à ressaisir sur le serveur : sur le PC, Windows les chiffre et elles sont illisibles ailleurs.
* **Sur le serveur :** `~/endurance-coach/app` (code), `donnees` (base, jetons, clés), `venv` et `outils` (Python). Le service `endurance-coach` écoute sur `127.0.0.1:7255` : `systemctl --user status endurance-coach`, journal avec `journalctl --user-unit endurance-coach -f`.
* **Une seule fois sur le serveur, avec sudo :**
  ```bash
  sudo loginctl enable-linger $USER                # l'appli démarre avec la machine, même sans session ouverte
  sudo timedatectl set-timezone Europe/Paris       # fuseau de l'athlète, sinon les dates se décalent après minuit
  curl -fsSL https://tailscale.com/install.sh | sh # installe Tailscale
  sudo tailscale up                                # affiche un lien pour relier la machine à ton compte Tailscale
  sudo tailscale serve --bg 7255                   # met l'appli en HTTPS, pour tes appareils seulement
  ```
* **PC et téléphone :** installe l'application Tailscale, connecte-la au même compte, puis ouvre l'adresse `https://…ts.net` affichée par `tailscale serve status`.
* **Sécurité :** l'application n'a pas de mot de passe. `tailscale serve` ne la montre qu'aux appareils de ton compte Tailscale ; n'utilise jamais `tailscale funnel`, qui l'ouvrirait à tout Internet.

### 6. Installateur Windows (partager l'application)

Pour qu'une autre personne utilise l'application sans rien installer d'autre, il suffit de lui envoyer un lien vers un seul fichier : `EnduranceAICoach-Setup-<version>.exe`.

* **Fabriquer l'installateur :** double-clique sur `deploiement\Fabriquer_installateur_Windows.bat`. Prérequis, une seule fois : Python 3.13 et Inno Setup 6 (`winget install JRSoftware.InnoSetup`). Le script :
  1. prépare son propre environnement Python dans `construction\` ;
  2. crée le programme avec PyInstaller ;
  3. vérifie qu'il n'embarque ni le `.env`, ni la base, ni les jetons ou les clés ;
  4. l'essaie sans fenêtre ni réseau ;
  5. produit `dist\EnduranceAICoach-Setup-<version>.exe`.

  Les dossiers `construction\` et `dist\` sont ignorés par Git.
* **Nouvelle version :** augmente `VERSION` dans `config.py`, puis refabrique. Le nouvel installateur, lancé par-dessus l'ancien, garde les données.
* **Chez la personne :**
  * L'installation ne demande pas de droits administrateur. Elle va dans `%LOCALAPPDATA%\Programs\Endurance AI Coach`, avec une icône sur le Bureau et dans le menu Démarrer.
  * L'application s'ouvre dans sa propre fenêtre, avec WebView2, le moteur d'Edge présent dans Windows 10 et 11. Sans WebView2, elle s'ouvre dans le navigateur.
  * Elle n'écoute que sur ce PC.
  * Les données sont dans `%LOCALAPPDATA%\Endurance AI Coach` : base, clés, sessions des montres et journal (`journal\endurance-coach.log`).
  * Au premier lancement, la base est vierge. Un guide de démarrage propose les réglages : clé du coach IA, montre, objectif et seuils. Une base existante ne l'affiche pas.
* **Partage :**
  * Joins au lien la notice `deploiement\windows\Notice_installation.md`.
  * L'installateur n'est pas signé : au lancement, Windows SmartScreen affiche un avertissement, et la notice explique comment le passer.
  * Pour le lien : une *Release* GitHub (dépôt public, fichier joint à la release) ou un lien de partage Google Drive ou OneDrive.
* **Ton installation de développement ne change pas :** `Lancer_Ironman.bat` garde le port 7255 et le dossier du projet. L'application installée prend un port à partir de 7256, et ses données sont dans son propre dossier.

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
