# 🏊‍♂️🚴‍♂️🏃‍♂️ Endurance AI Coach — Coach IA & Suivi Télémétrique

Application de coaching pour préparer un **triathlon longue distance** (3,8 / 180 / 42,2 km), un **mi-distance** (1,9 / 90 / 21,1 km) ou une autre course d'endurance. Elle rassemble :

* les séances et la récupération de ta **montre Garmin ou COROS** ;
* un **macro-planning** de saison, importé ou exporté en Excel ;
* deux **coachs IA**, un pour la saison et un pour la semaine, encadrés par des garde-fous calculés par l'application. Tu choisis l'IA : Gemini, GPT, Claude, Mistral, une autre, ou une IA locale.

Chaque semaine d'entraînement s'adapte ainsi à ton état réel. L'application tourne de trois façons :

* **programme Windows** à installer, pour les autres utilisateurs ;
* **serveur web local** (FastAPI), pour le développement ;
* **serveur Linux** toujours allumé, ouvert depuis le PC et le téléphone par Tailscale.

Tes données restent chez toi, dans une base SQLite.

---

## Sommaire

1. [Installer l'application (Windows)](#-installer-lapplication-windows)
2. [Fonctionnalités](#-fonctionnalités)
3. [Règles d'entraînement appliquées par l'application](#-règles-dentraînement-appliquées-par-lapplication)
4. [Architecture du projet](#️-architecture-du-projet)
5. [Développement : installation et lancement](#-développement--installation-et-lancement)
6. [Serveur Linux et Tailscale (PC + téléphone)](#️-serveur-linux-et-tailscale-pc--téléphone)
7. [Installateur Windows et nouvelles versions](#-installateur-windows-et-nouvelles-versions)
8. [Format du fichier Excel à importer](#-format-du-fichier-excel-à-importer-xlsx)
9. [Sécurité et données personnelles](#-sécurité-et-données-personnelles)
10. [Tester sans risque](#-tester-sans-risque)
11. [Limites connues et pistes d'amélioration](#️-limites-connues-et-pistes-damélioration)
12. [Licence et mentions légales](#️-licence-et-mentions-légales)

---

## 📥 Installer l'application (Windows)

Pour l'utiliser sans rien installer d'autre, télécharge le Setup de la dernière version :

**https://github.com/MoreiraVasco/endurance-ai-coach/releases/latest**

Ouvre la rubrique **Assets** et télécharge `EnduranceAICoach-Setup-<version>.exe`. Ce lien mène toujours à la dernière version publiée.

* L'installation se fait sans droits administrateur. Elle met des icônes sur le Bureau et dans le menu Démarrer.
* L'installateur n'est pas signé. Windows SmartScreen affiche donc un avertissement : clique sur « Informations complémentaires », puis sur « Exécuter quand même ».
* Au premier lancement, un guide propose les réglages : clé du coach IA, montre, objectif et seuils.
* Il te faut une **IA** (la plus simple : une clé API Gemini, gratuite sur Google AI Studio ; voir [IA du coach](#ia-du-coach)) et un compte **Garmin Connect** ou **COROS**.
* **Mises à jour :** à partir de la version 1.1.0, un bandeau prévient quand une nouvelle version sort. Le bouton « Mettre à jour » s'occupe de tout, et tes données sont gardées.

La notice complète pour les utilisateurs est dans [deploiement/windows/Notice_installation.md](deploiement/windows/Notice_installation.md).

---

## ✨ Fonctionnalités

* **Synchronisation de la montre (Garmin ou COROS) :** import automatique des séances (natation, vélo, course à pied, renforcement) et des métriques de récupération : fréquence cardiaque, allure ou puissance, charge, HRV, sommeil. Voir [Montre connectée](#montre-connectée-garmin-ou-coros).
* **Tableau de bord :** graphiques **Chart.js** de l'**ACWR** (*Acute:Chronic Workload Ratio*), de l'état de fatigue, du découplage et de l'efficacité aérobie (**EF**). Il affiche aussi la FC de repos de référence et le temps en zone 2 de chaque séance.
* **Coach Macro :** génère le macro-planning de la saison, jusqu'à la course ou sur N semaines. L'application calcule elle-même la structure de la saison, et l'IA remplit les séances. Le plan est exporté en `.xlsx`, puis importé en base. Voir [Coach Macro](#coach-macro).
* **Coach Hebdomadaire :** construit le programme détaillé de la semaine, aligné sur le macro-planning. Il tient compte de ton [état de forme](#état-de-forme-de-la-semaine) et justifie ses écarts (`justification_ecart_excel`). Chaque séance a sa date réelle et des étapes envoyables à la montre.
* **Garde-fous :** quotas, jours fixes, repos, plafonds de volume et d'intensité, courses intermédiaires. Ils sont appliqués par l'application après chaque réponse de l'IA, et chaque correction est affichée sous le bilan du coach.
* **IA au choix :** Gemini, GPT, Claude, Mistral, OpenRouter, tout service compatible OpenAI ou une IA locale, avec une IA de secours en cas de panne ou de quota épuisé. Voir [IA du coach](#ia-du-coach).
* **Envoi des séances à la montre :** chaque séance du plan peut être envoyée au calendrier Garmin ou COROS, avec ses étapes et ses cibles.
* **Planning Excel :** import d'un planning, lecture dans un calendrier semaine par semaine, suivi de l'avancement et passage automatique des séances réalisées à « Fait ». Voir [Programme Excel](#programme-excel).
* **Téléphone :** la séance du jour en premier et les onglets en bas de l'écran. Voir [Sur téléphone](#sur-téléphone).
* **Séances manuelles :** le renforcement musculaire se saisit dans l'application. Il reste dans la base locale et n'est envoyé à aucun service.
* **Profils d'entraînement :** plusieurs profils (objectif, quotas, règles), dont un actif à la fois, avec des objectifs intermédiaires.
* **Programme Windows :** une fenêtre dédiée, un guide de démarrage et des mises à jour en un clic.

### En-tête

* **Profil ▾** (nom du profil actif) : « Profil & Objectifs » et « Seuils & Zones ».
* **Ajouter ▾** : séance de muscu, import d'un planning Excel.
* **⌚ Montre ▾ | Sync** :
  * « Sync » importe les séances et la récupération de la montre choisie ;
  * le menu ⌚ propose « Enrichir les séances » et « Montre et compte ».
* **Générer Training IA** : programme de la semaine, après la fenêtre d'[état de forme](#état-de-forme-de-la-semaine).
* **⚙** : IA du coach et compte de la montre (fenêtre « Connexions »).
* **Ligne de la saison**, sous les boutons :
  * course visée et compte à rebours ;
  * prochaine course intermédiaire ;
  * phase et volume cible.

  Un clic sur une course ouvre « Profil & Objectifs ».
* Sous 1024 px de large, les boutons passent sous le titre, et l'en-tête ne reste plus fixé en haut de l'écran.
* **Bandeau de mise à jour** (programme Windows seulement) : il apparaît en haut de la page quand une version plus récente est publiée.

### Programme Excel

L'onglet « Programme Excel » montre le plan de la saison, importé ou généré par l'application. Il a cinq vues :

* **Semaine** s'ouvre sur la semaine en cours :
  * en haut, une barre par semaine montre le volume prévu, les semaines allégées et les courses ; un clic ouvre la semaine ;
  * en dessous, un calendrier du lundi au dimanche ; un clic sur une séance affiche son déroulé, sa nutrition, son statut et sa note.
* **Toutes les séances** : tableau avec une recherche et des filtres par semaine, discipline, phase et statut. Un clic sur une date ouvre la séance dans le calendrier.
* **Vue d'ensemble** : totaux du plan, thèmes des blocs et une ligne par semaine.
* **Repères & Nutrition** et **À lire & Onglets bruts** : le reste du classeur.

« Gérer le plan » permet de générer un plan avec l'IA, de refaire la trame du profil, d'importer un classeur ou d'exporter le plan. Les trois premières actions remplacent le plan actuel. Le statut et la note d'une séance sont gardés si le nouveau plan la contient encore : même semaine, même date et même discipline.

### Sur téléphone

Sous 768 px de large, la page change de disposition :

* **Onglets** en bas de l'écran : « Semaine », « Plan », « Stats » et « Histo ».
* **Semaine** commence par la séance du jour. Viennent ensuite les indicateurs, puis les jours suivants.
  * « Fait » marque la séance comme faite ; un second appui annule.
  * « Montre » l'envoie au calendrier de la montre. Ce bouton n'apparaît que si le coach hebdomadaire a écrit la séance.
  * « Note » enregistre le ressenti (RPE) et un commentaire.
* **Plan** affiche une semaine à la fois, en liste : chaque séance se déplie.
* **En-tête** : la course visée et le compte à rebours remplacent le nom de l'application.

### Montre connectée (Garmin ou COROS)

* **Choix de la marque :** dans l'en-tête, « Montre et compte » (menu ⌚) ouvre la fenêtre « Montre connectée ».
  * « Sync » et « Enrichir les séances » utilisent la montre choisie.
  * Changer de montre ne supprime rien : les séances déjà importées restent dans l'historique.
* **Garmin :**
  * Connexion depuis la fenêtre ⌚ avec l'e-mail et le mot de passe du compte Garmin Connect, puis le code de validation si Garmin en envoie un (e-mail ou SMS).
  * Le mot de passe n'est jamais enregistré. Seuls les jetons de session restent sur le PC, dans `.garmin_tokens/`.
  * « Reconnecter » sert quand la session a expiré.
* **COROS :**
  * La connexion passe par le serveur officiel de COROS. « Connecter mon compte COROS » ouvre la page COROS dans un nouvel onglet : l'athlète s'y connecte et autorise l'accès. L'application ne voit jamais son mot de passe.
  * Les jetons restent sur le PC dans `.coros_tokens/`. La connexion dure 180 jours et se prolonge à chaque synchro.
* **Données COROS :**
  * séances détaillées lues dans leur fichier FIT : courbe, tours, zones cardiaques, puissance, SWOLF ;
  * HRV de nuit, FC de repos, score de sommeil ;
  * état de récupération, affiché à la place du Training Readiness.

  COROS limite les fichiers FIT à **50 par 24 h**. Au-delà, les séances arrivent en résumé (durée, distance, FC, charge), avec un badge « résumé ». « Enrichir les séances » (menu ⌚) les complète plus tard, 10 par clic, les plus récentes d'abord.
* **Envoi des séances :**
  * « Envoyer Garmin » ou « Envoyer COROS » (« Montre » sur téléphone), sur chaque séance du plan, la place dans le calendrier de la montre choisie.
  * La montre la récupère à sa prochaine synchronisation ; pour COROS, avec l'app COROS.
  * Échauffement, séries, récupérations et retour au calme gardent leurs cibles de FC, d'allure ou de puissance.
  * Une étape sans durée ni distance se termine au bouton tour.
* **Particularités COROS :**
  * COROS ne reçoit que la course à pied, le vélo et le trail, d'aujourd'hui à J+90. Pour les autres séances (natation, renforcement, enchaînement, date passée), la carte l'indique à la place du bouton.
  * L'allure n'est pas une cible possible à vélo.
  * Une série de plus de 20 répétitions est découpée en blocs successifs.
  * Un trail qui comporte des étapes en durée part en course à pied : il faut le lancer en mode Trail Run sur la montre.
  * Les consignes de la séance et de ses étapes vont dans sa description (1 000 caractères au plus).
  * Renvoyer une séance la met à jour au lieu de la doubler, tant qu'elle n'est pas réalisée. Le fichier `.coros_tokens/seances_envoyees.json` garde la trace des envois.
  * COROS ne laisse pas une application supprimer ni déplacer une séance. Si un nouveau plan change la date d'une séance déjà envoyée, supprime l'ancienne dans l'app COROS.
* **Diagnostic :** COROS répond surtout en texte libre. Si une donnée manque après une synchro, le bouton « Diagnostic » de la fenêtre enregistre les réponses brutes de COROS dans `data/diagnostic_coros.json`, dont le calendrier des 7 prochains jours. Ce fichier ne contient ni mot de passe ni jeton, et sert à adapter la lecture.
* **Nom des séances envoyées :** il commence par l'objectif du profil actif, par exemple `LD27` pour un triathlon longue distance en 2027, ou `MD28` pour un mi-distance en 2028.

### FC de repos et zone 2

* **FC de repos :**
  * Garmin la calcule comme la plus basse moyenne sur 30 min de la journée. Si la montre n'est pas portée la nuit, elle est relevée en journée et surestimée.
  * Toutes les valeurs plausibles (30 à 120 BPM) sont conservées.
  * La **FC de repos de référence** est la médiane des nuits mesurées (jours avec HRV ou score de sommeil) des 30 derniers jours, ou à défaut le quartile bas des relevés. Elle est affichée sur le tableau de bord et transmise au coach.
* **FC max :** c'est la 2e plus haute FC max de séance (course et vélo, 12 derniers mois). Chaque valeur est vérifiée sur la courbe cardiaque, pour écarter les pics isolés.
* **Plafond Z2 automatique :** méthode de Karvonen, FC repos + 68 % de (FC max − FC repos), entre 125 et 175 BPM.
* **Seuils automatiques** (`services/seuils_auto.py`) : dans « Seuils & Zones », la case « Auto » du seuil course, de la FTP ou de la CSS les fait calculer avec les séances des 12 dernières semaines, à chaque synchro et à l'enregistrement. Décochée, la valeur saisie est gardée.
  * **Seuil course :** meilleur effort continu de 12 à 45 min (sinon 8 ou 3,5 min), ramené à une heure par la formule de Riegel. La FC doit atteindre 88 % de la FC max pendant l'effort ou juste après.
  * **FTP :** 95 % de la meilleure puissance sur 20 min ou 90 % sur 8 min, avec une FC moyenne d'au moins 80 % de la FC max. Une sortie sans cardio ne compte pas.
  * **CSS :** (temps du 400 m − temps du 200 m) / 2, d'après une séance de type test où le 200 m est nagé au moins 3 % plus vite. Une séance aux distances impossibles (plus rapide que 1:10/100 m) est écartée.
  * Sans effort probant, la valeur enregistrée est gardée, et la fenêtre dit pourquoi.
* Le temps « Z2 et en dessous » et le temps « au-dessus » de chaque séance totalisent toujours sa durée.

### IA du coach

Les deux coachs fonctionnent avec l'IA de ton choix. Elle se règle dans la fenêtre ⚙ « Connexions » de l'en-tête.

| Fournisseur | Ce qu'il faut |
|---|---|
| **Google Gemini** | Clé gratuite sur Google AI Studio (nombre de requêtes par jour limité) |
| **Mistral** | Clé créée sur console.mistral.ai |
| **OpenAI (GPT)** | Clé et crédit sur platform.openai.com ; l'abonnement ChatGPT ne comprend pas l'API |
| **Anthropic (Claude)** | Clé et crédit sur platform.claude.com ; l'abonnement Claude ne comprend pas l'API |
| **OpenRouter** | Une seule clé pour de nombreux modèles, dont certains gratuits |
| **IA locale** | Adresse de la machine où tourne Ollama, LM Studio, llama.cpp ou vLLM (voir [IA locale](#ia-locale)) |
| **Autre service** | Adresse (« base URL ») et clé de tout service compatible avec l'API d'OpenAI |

* **Ajouter une IA :** choisis le fournisseur, colle la clé ou l'adresse, clique sur « Vérifier et choisir le modèle », puis sur « Ajouter cette IA ».
  * La vérification ne demande aucune génération : rien n'est décompté du quota.
  * Tu peux enregistrer jusqu'à 10 IA nommées. « Utiliser » passe sur une autre dès l'appel suivant.
  * « Essayer » demande une toute petite réponse réelle, qui compte dans le quota ou la facture.
  * « Modèle » change le modèle sans ressaisir la clé.
* **IA de secours :** le bouton « Secours » désigne une deuxième IA. Elle prend le relais si la première est en panne, saturée, à court de quota ou de crédit, ou si sa réponse est inexploitable. Une clé refusée ne déclenche pas le relais : l'application te demande de la corriger.
* **IA affichée :** le programme de la semaine indique l'IA et le modèle qui l'ont écrit, et si c'était celle de secours.
* **Avancement de la génération :** pendant le macro-planning et le programme de la semaine, un panneau montre où en est le coach, en phrases simples.
  * Étapes : lecture du profil, structure de saison, thèmes des blocs, chaque bloc de semaines du macro-planning avec une barre « 8 / 20 semaines », vérification et enregistrement.
  * Imprévus sous l'étape concernée : IA saturée, relance automatique avec son compte à rebours, changement de modèle, relais par l'IA de secours.
  * « Plus de détails » affiche les lignes techniques de la console du serveur.
  * Le panneau se ferme seul 15 s après une réussite. En cas d'échec, il reste ouvert avec le message.
* **Clés :**
  * Elles sont enregistrées dans `.connexions/`, chiffrées avec le compte Windows. Copiées sur un autre PC ou lues depuis un autre compte, elles sont inutilisables.
  * Le serveur ne renvoie jamais une clé à l'interface, seulement ses 4 derniers caractères.
  * Les clés Gemini enregistrées avec une version précédente sont reprises automatiquement.
  * Une clé `GEMINI_API_KEY` du `.env` s'ajoute à la liste en un clic (« Ajouter à la liste »).
  * Sans IA, la fenêtre s'ouvre au lieu de lancer la génération.
* **Réponse structurée :**
  * Chaque coach impose la structure exacte de la réponse : champs et types, jours de la semaine, types d'étapes et de cibles, et nombre de semaines de chaque bloc du macro-planning.
  * Si le service refuse cette structure, l'appel est refait sans elle. La réponse passe de toute façon par les garde-fous, les mêmes pour toutes les IA.
* **Relance automatique :** une seule relance, dans ces trois cas. Un seul appel est envoyé à la fois.
  * Erreur temporaire du service ou du réseau : l'application attend une minute avec Gemini, 15 s avec les autres. Une IA locale injoignable n'est pas relancée.
  * Limite de requêtes par minute : elle attend le délai indiqué par le service, 60 s au plus.
  * Réponse vide ou inexploitable.

  Avec une IA de secours, seule une réponse inexploitable est redemandée : dans les autres cas, le secours prend le relais tout de suite. Un quota journalier épuisé n'est jamais relancé.
* **Claude :** si les filtres de sécurité d'un modèle récent bloquent une demande, Anthropic la confie à un autre modèle Claude. Le modèle affiché est celui qui a répondu.
* **Gemini, modèle par coach (facultatif) :** ces réglages du `.env` ne servent qu'à une connexion Gemini dont le modèle est laissé sur « Automatique ».
  * `GEMINI_MODEL_MACRO` et `GEMINI_MODEL_HEBDO` choisissent un modèle différent pour le coach macro ou pour le coach hebdomadaire. Sans eux, les deux coachs utilisent `GEMINI_MODEL`.
  * Si le modèle choisi reste indisponible, l'appel bascule sur `GEMINI_MODEL`.
  * Exemple (décembre 2026) : `GEMINI_MODEL_MACRO="gemini-4-neon"` est plus puissant que `gemini-4-hydrogen`, mais il n'est pas disponible avec une clé gratuite. Il faut activer la facturation du projet Google AI Studio, ce qui rend payants tous les appels de cette clé.

#### IA locale

L'IA tourne sur ton PC ou sur une autre machine, sans clé ni quota, et tes données ne sont envoyées à aucun service d'IA.

1. Installe [Ollama](https://ollama.com/download) sur la machine, puis télécharge un modèle avec `ollama pull <modèle>`.
2. Si l'application tourne sur une **autre** machine, Ollama doit accepter les connexions du réseau. Sous Linux, lance `sudo systemctl edit ollama.service`, ajoute les deux lignes ci-dessous, puis `sudo systemctl restart ollama` :
   ```ini
   [Service]
   Environment="OLLAMA_HOST=0.0.0.0"
   ```
   Ollama ne demande pas de mot de passe : ne le fais que sur un réseau de confiance, et n'ouvre jamais ce port sur Internet.
3. Dans ⚙, choisis « IA locale » et saisis l'adresse : `localhost` si c'est la même machine, sinon par exemple `192.168.1.20`. Le port d'Ollama (11434) est ajouté tout seul.
4. Clique sur « Essayer » : l'application mesure la vitesse et estime la durée minimale d'un programme de la semaine.

* **Modèle :** il doit lire au moins 20 000 tokens environ. L'application prévient si ce n'est pas le cas, et règle elle-même la taille du contexte d'Ollama. Avec un autre serveur (LM Studio, llama.cpp), règle-la dans ce serveur.
* **Durée :** compte plusieurs dizaines de minutes par programme sur une petite machine comme une Jetson Xavier NX. L'application attend jusqu'à 2 h par réponse. Un macro-planning demande plusieurs réponses.
* **Qualité :** un petit modèle suit moins bien les consignes qu'un grand modèle en ligne. Les garde-fous corrigent la charge et les jours, pas la pertinence des séances.

---

## 🧭 Règles d'entraînement appliquées par l'application

### Semaine planifiée

Une seule règle vaut pour toute l'application :

* **du lundi au vendredi**, le coach planifie la **semaine en cours** ;
* **le samedi et le dimanche**, il planifie la **semaine suivante**.

En cours de semaine, les jours déjà passés ne sont plus planifiés, et les séances déjà réalisées sont déduites des quotas.

### Coach Macro

* **Données de départ :** le profil d'entraînement actif et les 28 derniers jours de la montre.
* **Point de départ de S01 :**
  * S01 repart du niveau de la dernière semaine de charge réelle. L'application le calcule sur les 4 dernières semaines complètes, sans la semaine en cours ni les semaines allégées (sous 85 % de la plus chargée).
  * S01 garde le même volume de natation, vélo et course, à ±5 %. Après une coupure, ce volume ne dépasse pas 1,3 fois la moyenne de ces semaines.
  * Les sorties longues vélo et course sont au moins égales aux dernières faites.
  * L'onglet `Reperes_Objectifs` de l'Excel montre ce repère et ce que S01 en a fait.
* **Suite de la saison :** montée, semaines allégées, pic et affûtage sont calculés par l'application. Voir [Structure de saison](#structure-de-saison-macro-planning).
* **Séances clés :** une courte demande préalable à l'IA fixe le thème de chaque bloc d'après tes forces et faiblesses. Voir [Thèmes des blocs](#thèmes-des-blocs).
* **Génération par blocs de 8 semaines :**
  * Un bloc incomplet est redemandé, et un plan qui reste incomplet n'est jamais importé.
  * Chaque bloc obtenu est gardé en base.
* **Reprise après une interruption** (Google saturé, quota journalier…) : relance la génération d'ici le vendredi de la même semaine, avec le même profil (réglages inchangés) et le même nombre de semaines.
  * Elle reprend au premier bloc manquant.
  * Les semaines déjà générées ne sont pas redemandées à l'IA, même après une synchro de la montre ou une réactivation du profil.
  * Le repère de départ de S01 et les thèmes des blocs restent ceux de la première tentative.

### Garde-fous communs aux deux coachs

Ces règles s'appliquent toujours :

* quotas fixes par discipline (0 = aucune séance) ;
* jours fixes et jours de repos obligatoires ;
* discipline en « IA auto » absente de l'épreuve (ex. objectif 10 km) : aucune natation, sauf si les consignes ou l'objectif en parlent ou si une course à venir en contient ; vélo ou course à pied en complément facile, facultatif. Un quota fixe est toujours respecté ;
* moment de la journée choisi pour un jour fixe (matin, midi ou soir) : il est inscrit sur la séance ;
* jour à plusieurs séances : chacune indique quand la faire (matin, midi, soir, ou « à la suite » de la précédente), et elles sont rangées dans cet ordre. Le profil prime, puis la proposition du coach ; sans proposition, l'application répartit les séances dans la journée (`services/moments_journee.py`). C'est aussi vrai à l'affichage d'un plan importé ou plus ancien ;
* plafonds des sorties longues (le volume, les consignes et les étapes de la montre sont recalculés) ;
* semaine de course verrouillée.

Chaque correction automatique est affichée sous le bilan du coach.

**Contrôles de charge de la semaine :**

* **Volume :**
  * Le volume d'endurance (natation + vélo + course à pied, séances déjà réalisées comprises) peut dépasser de 10 % le volume prévu. Le volume prévu est celui de la semaine du macro-planning, figé à l'import, ou à défaut le volume cible du profil.
  * Au-delà, les séances d'endurance les plus longues sont raccourcies : d'un quart au plus, jamais sous 30 min. Une course ou une séance intense n'est jamais raccourcie.
  * Dans le macro-planning, une semaine à plus de 5 % sous le volume visé par la structure de saison est complétée. Ses séances faciles d'endurance sont allongées : d'un quart au plus, 15 % en course à pied, en respectant les plafonds de sortie longue du profil.
  * Ne sont jamais allongés : les courses, les séances intenses, la veille et le lendemain d'un objectif, ni la semaine d'un objectif de niveau 2 ou 3.
  * Pour le coach hebdomadaire, un programme à plus de 10 % sous le volume du macro-planning est seulement signalé.
* **Intensité :**
  * Au plus 2 séances intenses de vélo ou de course à pied (seuil, VMA, Z4-Z5) par semaine dans les phases légères : base, reprise, récupération, assimilation, affûtage, semaine de course.
  * Au plus 3 dans les autres phases : développement, seuil, endurance, spécifique, pic…
  * Jamais deux jours intenses de suite. La séance en trop devient une endurance facile de même durée.
  * La natation, le tempo (Z3) et l'allure longue distance ne comptent pas comme intenses. Une course compte toujours comme intense.
* **Règles d'agencement cochées dans le profil :**
  * une séance intense la veille d'une sortie longue est rendue facile ;
  * les sorties longues vélo et course à pied sont séparées sur les deux jours du week-end ;
  * natation et course à pied ne sont jamais intenses le même jour. C'est la seule règle où la natation intense compte.
* La semaine de la compétition principale n'est pas plafonnée en volume (affûtage).

### État de forme de la semaine

Le bouton **Générer Training IA** ouvre la fenêtre « Ton état cette semaine ». Les choix sont *Rien à signaler*, *En forme*, *Fatigué(e)*, *Malade* ou *Blessé(e)*, avec des précisions facultatives (500 caractères au plus).

* **Prise en compte par le coach :**
  * L'état et les précisions sont transmis au coach hebdomadaire avant les données de la montre.
  * Fatigue, maladie et blessure priment sur les quotas du profil et sur le volume prévu par le macro-planning : semaine allégée, pas d'intensité, repos si besoin.
  * Le coach explique en tête de ses ajustements comment il en a tenu compte.
* **Blessure :**
  * Le garde-fou retire du programme les sports cochés « à éviter ». Il retire aussi les enchaînements vélo-course qui les contiennent, et le déblocage vélo de la veille de course si le vélo est à éviter.
  * Ces séances peuvent être remplacées par un autre sport, au-delà de son quota fixe, mais jamais par un sport au quota 0.
  * Le nombre de remplacements est limité aux séances libérées. C'est le quota fixe restant du sport à éviter ou, s'il est en IA auto, son nombre moyen de séances par semaine sur les 28 derniers jours.
* **Suivi :**
  * L'état apparaît en tête des points clés du plan.
  * Il est enregistré avec le rapport, puis transmis au coach la semaine suivante.
  * Un état déclaré il y a moins de 14 jours est proposé à nouveau à l'ouverture de la fenêtre.
* **API :** `POST /api/generer-training` accepte un corps JSON facultatif, par exemple `{"etat": "blessure", "precisions": "…", "disciplines_a_eviter": ["course"]}`. Sans corps, l'état de forme est ignoré.

### Structure de saison (macro-planning)

L'application calcule elle-même, sans appel à l'IA, la nature et le volume de chaque semaine du macro-planning (`services/structure_saison.py`). Le **volume cible** du profil est un **total renfo compris** : c'est le volume du pic de la préparation. La structure est construite à rebours depuis la course principale :

| Période | Règle |
|---|---|
| **Semaine de course et affûtage** | Triathlon longue distance : 3 semaines, à 80 % puis 65 % du pic, puis environ 40 % la semaine de course (hors course, sans renfo). Mi-distance ou moins : 2 semaines, à 65 % puis 40 %. Le format est reconnu à ses distances ou à des mots comme « longue distance », « mi-distance », « half » ou « 70.3 ». |
| **Pic** | 3 semaines au volume du pic juste avant l'affûtage, soit 4 à 5 semaines avant la course. |
| **Avant le pic** | Cycles de 3 semaines de charge et 1 semaine allégée (-30 % par rapport à la semaine de charge qui précède). Les cycles sont alignés sur la course : les semaines allégées tombent aux mêmes dates, quel que soit le jour de la génération. |
| **Premier cycle** | Il tient compte des semaines de charge réelles enchaînées juste avant S01. S01 n'est allégée que si l'athlète sort d'au moins 2 semaines de charge. La semaine allégée est avancée en S01 s'il en sort de 3 et que la prochaine est encore à 2 semaines ou plus. |
| **Montée** | Elle part de la dernière semaine de charge réelle (repère de S01, renfo compris) et ne dépasse jamais +8 % d'une semaine de charge à la suivante. Le mode se choisit dans **Profil & Objectifs** (bloc 2, « Montée du volume jusqu'au pic ») : **Régulière** (par défaut) donne la même hausse à chaque semaine de charge, pour atteindre le volume cible au début du pic ; **Au plus vite** applique +8 % à chaque semaine de charge jusqu'au volume cible, puis le maintient jusqu'au pic. Si le temps manque, le pic reste sous le volume cible, et l'Excel le signale. |
| **Objectif intermédiaire de niveau 3** | Sa semaine devient une semaine allégée, sans décaler le pic ni l'affûtage. |

* **Renfo :**
  * La part de renfo comptée dans chaque total est celle de la dernière semaine de charge réelle.
  * Sans renfo enregistré, c'est 45 min par séance du quota fixe, ou 0 si ce quota est nul.
* **Ce que reçoit l'IA :**
  * Pour chaque bloc : la phase, le type de chaque semaine et son volume total visé (renfo compris, ±5 %).
  * L'application impose la phase et le marquage « Assimilation » des semaines allégées et d'affûtage.
  * Le garde-fou complète une semaine trop légère et raccourcit une semaine trop chargée (voir *Contrôles de charge*).
* **Sans date de course :** le cycle de l'athlète se poursuit (une semaine allégée après 3 semaines de charge), et la montée va jusqu'à la dernière semaine de charge du plan.
* **Sans historique d'entraînement** (aucun repère de départ) : l'IA fixe la progression, avec une semaine allégée (-30 %) toutes les 4 semaines.
* **Excel :**
  * L'onglet `Reperes_Objectifs` résume la montée (« Volume hebdo cible ») et le calendrier : semaines allégées, affûtage et course (« Structure de saison (app) »).
  * L'onglet `Macro_Hebdo` ajoute en dernière colonne le « Volume visé app (min) » de chaque semaine. Cette colonne est ignorée au réimport.
* **Coach hebdomadaire :** il suit la semaine importée du macro-planning, avec son volume figé à l'import.

### Thèmes des blocs

Chaque bloc du macro-planning (3 semaines de charge et 1 allégée en général) a **une priorité** : un sport et une qualité, par exemple « Course à pied — Seuil ». En triathlon, une séance clé d'un deuxième sport s'y ajoute, pour que le vélo et la course à pied progressent toute la saison. Les séances intenses changent donc au fil de la saison, mais chaque bloc reste cohérent.

* **Forces et faiblesses** (`services/profil_performance.py`, sans IA) :
  * Elles sont lues dans les séances des 12 dernières semaines : tours, fréquence cardiaque, puissance.
  * L'athlète est comparé à lui-même, par exemple ses 400 m à son allure seuil. Ce que la montre ne permet pas de juger est « non mesuré », jamais deviné.
  * Dans la fenêtre des seuils, tu peux corriger chaque qualité : ton avis passe avant la montre.
  * Un seuil estimé différent du seuil enregistré, ou un chrono visé trop ambitieux, est signalé. Tes réglages ne sont jamais changés à ta place.
* **Choix du thème** (`services/strategie_blocs.py`) : l'IA reçoit ces données, les phases de la saison et les courses, et choisit la priorité de chaque bloc en la justifiant. L'application vérifie chaque choix et le remplace s'il ne tient pas :
  * qualité adaptée à la phase (pas de VMA ni de PMA au pic ou à l'affûtage) ;
  * pas de priorité sur un point fort tant qu'une autre qualité est à travailler ;
  * une ou deux séances clés, de la famille du thème ;
  * équilibre des sports en triathlon : deux blocs de suite au plus sur le même sport, le vélo prioritaire au moins aussi souvent que la course à pied, la natation dans un bloc sur quatre au plus.
  * Si l'IA ne répond pas, l'application choisit les thèmes elle-même.
* **Objectif principal :** il est rappelé à l'IA, qui doit dire ce que chaque bloc lui apporte. Au pic et à l'affûtage, tous les sports passent à l'allure de course. Les thèmes ne changent pas le volume prévu par sport.
* **Deuxième séance clé :** chaque semaine de charge à partir de 7 h d'endurance, une semaine sur deux en dessous. Elle n'est pas posée à côté de l'autre séance intense si un autre jour est possible, et les plafonds des garde-fous restent les mêmes.
* **Séances** (`services/bibliotheque_seances.py`) : une trentaine de séances types de 4 niveaux, écrites avec tes seuils et leurs étapes de montre. Une séance clé monte d'un niveau à chaque semaine de charge où elle revient. Le reste est de l'entretien (en natation, il peut comprendre des séries au seuil), et un test de 20 min peut remplacer la séance clé d'une semaine allégée.
* **Hors thème :** les autres séances intenses ou soutenues de vélo et de course à pied deviennent de l'endurance facile, et leur contenu le dit.
* **Coach hebdomadaire :** il reprend les séances clés de la semaine, avec tes seuils du moment. Une fatigue, une maladie ou une blessure déclarée suspend le thème. Si le coach allège la semaine, la séance clé n'est pas ajoutée de force.
* **Affichage :** les thèmes sont dans la « Vue d'ensemble » du [Programme Excel](#programme-excel) et dans l'onglet `Reperes_Objectifs` du classeur. Le bloc en cours est rappelé dans la vue « Semaine ». Un Excel importé à la main n'a pas de thème : le coach hebdomadaire suit alors le classeur.

### Objectifs intermédiaires

Un profil peut contenir, en plus de sa compétition principale, des **courses intermédiaires**, par exemple un 10 km pendant la prépa d'un triathlon longue distance. Elles se règlent dans **Profil & Objectifs** (bloc 1). Pour chacune, tu indiques :

* le nom et la date ;
* le sport : course à pied, vélo, natation, triathlon ou multisport ;
* la distance et le chrono visé ;
* le **niveau d'envie de performer**.

| Niveau | Effet sur le programme |
|---|---|
| **1 — Pour le plaisir** | Course d'entraînement, sans affûtage : elle remplace une séance de sa discipline et le volume de la semaine ne change pas. |
| **2 — Bien performer** | Pas de séance dure ni longue les 2 jours avant ; veille limitée à une séance facile de 45 min, lendemain à une séance de récupération d'1 h ; le reste de la prépa continue. |
| **3 — Performance maximale** | Semaine allégée d'environ 30 %, veille limitée à 30 min, repos complet le lendemain puis quelques jours faciles. |

* **Coachs :**
  * Le coach macro et le coach hebdomadaire reçoivent les courses à venir, ou courues depuis moins de 14 jours, avec les règles de leur niveau.
  * La compétition principale reste prioritaire : son affûtage n'est jamais décalé.
* **Garde-fou commun :**
  * Le jour J, la course est ajoutée au programme : « Course à pied — Objectif », « Vélo — Objectif », « Natation — Objectif » ou « Compétition — Objectif intermédiaire ».
  * Sa durée est tirée du chrono visé, ou estimée d'après tes seuils.
  * Elle compte comme une séance de sa discipline dans les quotas.
  * Aux niveaux 2 et 3, et pour un triathlon, le jour J est réservé à la course, et aucune séance n'est déplacée sur la veille ni sur le lendemain.
  * La veille et le lendemain sont encadrés comme décrit dans le tableau, avec une seule séance gardée. Si elle est trop longue ou intense, elle devient une séance courte et facile. Un renforcement reste, en version légère.
  * Une course dont le sport est déclaré « à éviter » (blessure) n'est pas programmée.
* **Affichage :** la prochaine course apparaît dans l'en-tête à côté de la compétition principale. Les séances de course sont mises en évidence en rose dans le programme.

---

## 🗂️ Architecture du projet

```text
Interface (static/, modules JS)  ──HTTP──>  routers/ (API FastAPI)  ──>  services/ (coachs, montres, Excel, calculs)
                                                                   └──>  core/ (base SQLite, secrets, règles communes)
Programme Windows : deploiement/windows/lanceur.py démarre le serveur sur 127.0.0.1 et l'affiche dans une fenêtre WebView2.
```

```text
endurance-ai-coach/
├── app.py                      # Application FastAPI : routes, interface, cache désactivé pour l'interface
├── config.py                   # Version, réglages (.env), dossiers du code et des données, dépôt GitHub des mises à jour
├── Lancer_Endurance_Coach.bat  # Lancement rapide en développement sous Windows (http://127.0.0.1:7255)
├── LICENSE                     # Licence MIT du code
├── MENTIONS_LEGALES.md         # Licence en français, composants tiers, marques, données, avertissement santé
├── requirements.txt            # Dépendances Python, aux versions testées
├── core/
│   ├── database.py             # Connexion SQLite, création et migration des tables, calcul de l'échéance
│   ├── formats_epreuve.py      # Formats d'épreuve (libellés neutres) et reconnaissance longue / mi-distance
│   ├── repositories.py         # Requêtes des coachs : analyses, contexte macro, tableau de bord, suivi « Fait »
│   ├── repo_profils.py         # Profils d'entraînement, profil athlète, montre choisie, guide d'accueil
│   ├── repo_activites.py       # Séances réalisées, musculation, corbeille, récupération
│   ├── utils.py                # Règle de la semaine planifiée, disciplines, lecture tolérante des valeurs
│   ├── secrets_locaux.py       # Secrets saisis sur le site, chiffrés avec le compte Windows
│   ├── securite.py             # Protection contre les autres sites : nom d'hôte, origine, en-têtes
│   └── connexions_ia.py        # IA enregistrées (clé, adresse, modèle), IA utilisée et IA de secours
├── routers/                    # Routes de l'API (voir le tableau ci-dessous)
├── services/
│   ├── coach_unifier.py        # Contexte athlète unifié et cadre du profil pour les deux coachs
│   ├── ia_client.py            # Appels à l'IA choisie, quel que soit le fournisseur : relance, IA de secours, essai
│   ├── progression.py          # Avancement d'une génération (étapes, imprévus, détail), lu par l'interface
│   ├── fournisseurs_ia.py      # Fournisseurs d'IA : adresses, vérification des clés, liste des modèles
│   ├── gemini_client.py        # Appels à Gemini : modèle, cadence, relances, bascule ; schémas de réponse communs
│   ├── garde_fous.py           # Garde-fou commun : validation des séances proposées par l'IA
│   ├── garde_fous_charge.py    # Contrôles de charge : séances dures, volume, enveloppe de la semaine
│   ├── objectifs_intermediaires.py  # Courses pendant la préparation : estimation, jour J, veille et lendemain
│   ├── moments_journee.py      # Matin, midi, soir ou à la suite : jours à plusieurs séances
│   ├── regles_profil.py        # Quotas, jours fixes, règles d'agencement du profil
│   ├── seances_outils.py       # Durées lisibles, mise à l'échelle des étapes de montre
│   ├── prompts.py              # Coach Hebdomadaire : prompt et validation du JSON
│   ├── gemini_macro_planner.py # Coach Macro : génération par blocs de 8 semaines, reprise
│   ├── bibliotheque_seances.py # Séances types par sport et qualité, 4 niveaux chacune
│   ├── profil_performance.py   # Forces et faiblesses lues dans les séances de la montre, avis de l'athlète
│   ├── strategie_blocs.py      # Thème de chaque bloc : choix de l'IA, vérification, séances clés
│   ├── structure_saison.py     # Structure de saison (cycles 3+1, montée, pic, affûtage), sans IA
│   ├── telemetry_aggregator.py # Contexte des 28 derniers jours pour le Coach Macro
│   ├── excel_macro_exporter.py # Export .xlsx du macro-planning IA
│   ├── excel_service.py        # Import d'un classeur et lecture du planning
│   ├── excel_trame.py          # Trame Excel tirée du profil, semaine par semaine jusqu'à la course
│   ├── garmin_service.py       # Garmin Connect : connexion, activités, récupération
│   ├── garmin_seances.py       # Garmin Connect : envoi des séances du plan au calendrier
│   ├── coros_service.py        # COROS : connexion officielle, client MCP, quota des fichiers FIT
│   ├── coros_activites.py      # COROS : activités, fichiers FIT, récupération, diagnostic
│   ├── coros_seances.py        # COROS : envoi des séances du plan au calendrier (création ou mise à jour)
│   ├── fit_decoder.py          # Lecture des fichiers FIT (format standard des montres)
│   ├── activite_fit.py         # Séance de l'application construite depuis un fichier FIT
│   ├── metrics_service.py      # Zones, FC de repos, ACWR, découplage, efficacité aérobie
│   └── mise_a_jour.py          # Programme Windows : recherche et téléchargement d'une nouvelle version
├── static/
│   ├── index.html              # Page unique de l'application
│   ├── js/                     # Modules ES : main.js (point d'entrée), api.js (appels au serveur), ui_*.js (écrans),
│   │                           #   dont ui_dashboard, ui_musculation et ui_detail_seance pour le tableau de bord,
│   │                           #   ui_planning et ui_calendrier pour le plan Excel, ui_aujourdhui pour l'écran du jour
│   │                           #   sur téléphone, ui_seance pour une séance ; formats.js : dates, durées, sports, consignes
│   ├── css/, img/              # Styles et icône
│   └── vendor/                 # Tailwind et Chart.js embarqués (aucun CDN : l'application marche hors ligne)
├── deploiement/
│   ├── Envoyer_vers_Linux.bat  # Installe ou met à jour l'application sur un serveur Linux, par SSH
│   ├── envoyer_vers_linux.ps1  # Lancé par le .bat : envoi du code, copie facultative de la base
│   ├── linux/installer.sh      # Côté serveur : Python 3.13 (uv), dépendances, service systemd
│   ├── Fabriquer_installateur_Windows.bat  # Produit dist\EnduranceAICoach-Setup-<version>.exe
│   └── windows/
│       ├── lanceur.py          # Programme installé : serveur, fenêtre, mise à jour, auto-test
│       ├── endurance_coach.spec    # Recette PyInstaller
│       ├── installateur.iss    # Recette Inno Setup (ne jamais changer son AppId)
│       ├── fabriquer_installateur.ps1  # Étapes de fabrication et contrôles
│       ├── licences_tierces.py # Licences de Python et des bibliothèques jointes au programme
│       └── Notice_installation.md  # Notice à joindre au lien de téléchargement
├── tests/                      # Tests automatiques isolés : python tests/lancer_tests.py (voir « Tester sans risque »)
└── data/                       # Base SQLite et fichiers locaux (ignorés par Git, sauf exemple_planning.xlsx)
```

### Routes de l'API

La documentation interactive de toutes les routes est sur `http://127.0.0.1:7255/docs` (Swagger, généré par FastAPI).

| Domaine | Routes principales |
|---|---|
| Tableau de bord et coach hebdo | `GET /api/dashboard`, `POST /api/generer-training` |
| Coach macro | `POST /api/macro-plan/export-xlsx?weeks=N` (0 = jusqu'à la course) : renvoie le `.xlsx` et l'importe. `GET /api/macro-plan/blocs` : thèmes des blocs |
| Avancement des générations | `GET /api/progression/{id}` : étapes de la génération lancée avec `?suivi={id}` (coach hebdo ou macro) |
| Profils et seuils | `GET/POST /api/profils`, `PUT/DELETE /api/profils/{id}`, `POST /api/profils/{id}/activer`, `GET/PUT /api/profil`, `GET /api/profil/seuils-auto`, `POST /api/profil/recalculer-z2-auto` (recalcule aussi les seuils cochés « Auto »), `GET/PUT /api/forces-faiblesses` |
| Séances et montre | `POST /api/sync-montre`, `POST /api/enrichir-activites`, `POST /api/envoyer-seance-montre`, `GET/DELETE /api/activite/{id}`, `POST /api/activite/{id}/restaurer`, `POST/PUT /api/musculation` |
| Planning Excel | `POST /api/importer-planning-excel`, `GET /api/planning-excel`, `PATCH /api/planning-excel/seance/{id}`, `GET /api/export-planning-excel`, `POST /api/generer-planning-excel-profil` |
| Compte de la montre | `/api/montre` (choix de la marque, connexion Garmin ou COROS, diagnostic) |
| IA du coach | `GET /api/connexions`, `/api/connexions/ia/...` (modèles disponibles, ajout, choix, secours, essai, modification, suppression) |
| Guide de démarrage | `GET /api/accueil`, `POST /api/accueil/terminer` |
| Mise à jour | `GET /api/mise-a-jour` (programme Windows) |

---

## 🚀 Développement : installation et lancement

### 1. Prérequis

* **Python 3.11 ou plus récent** (testé avec Python 3.13)
* Un compte **Garmin Connect** ou **COROS**
* Une IA : clé API d'un fournisseur (celle de **Google Gemini** est gratuite sur Google AI Studio) ou IA locale

### 2. Installation des dépendances

```bash
git clone https://github.com/MoreiraVasco/endurance-ai-coach.git
cd endurance-ai-coach
python -m venv .venv
.venv\Scripts\activate          # sous Linux : source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Lancement

* **Sous Windows :** double-clique sur `Lancer_Endurance_Coach.bat`. Il utilise `.venv` ou `venv` s'il en trouve un, puis ouvre le navigateur.
* **En ligne de commande :**
  ```bash
  uvicorn app:app --host 127.0.0.1 --port 7255 --reload
  ```
  Ouvre ensuite `http://127.0.0.1:7255/` dans ton navigateur.

### 4. Connexions (depuis le site)

Tu n'as aucun fichier à créer. Au premier lancement, la fenêtre ⚙ « Connexions » s'ouvre pour choisir l'[IA du coach](#ia-du-coach), et tu peux en ajouter d'autres ensuite. Le compte de la montre se connecte dans la fenêtre ⌚ :

* Garmin : e-mail, mot de passe et code de validation ;
* COROS : page officielle COROS.

### 5. Réglages avancés (`.env`, facultatif)

Le fichier `.env` à la racine du projet est ignoré par Git. Quand le dossier des données est ailleurs (programme Windows, serveur Linux), un `.env` placé dans ce dossier est lu aussi.

| Variable | Défaut | Rôle |
|---|---|---|
| `GEMINI_MODEL` | `gemini-4-hydrogen` | Modèle d'une connexion Gemini laissée sur « Automatique » |
| `GEMINI_MODEL_MACRO`, `GEMINI_MODEL_HEBDO` | vide | Modèle Gemini dédié à un coach (repli sur `GEMINI_MODEL`) |
| `JOURS_SYNCHRO` | `30` | Nombre de jours d'historique lus à chaque synchro de la montre |
| `ENDURANCE_DATA_DIR` | dossier du projet | Dossier des données : base, jetons des montres, clés |
| `DB_PATH` | `data/endurance.db` | Base SQLite (un chemin relatif part du dossier des données). Une base créée par une première version sous `data/ironman.db` est reprise, puis renommée au démarrage suivant du serveur. |
| `GARMIN_TOKEN_DIR`, `COROS_TOKEN_DIR`, `CONNEXIONS_DIR` | `.garmin_tokens`, `.coros_tokens`, `.connexions` | Jetons des montres et clés des IA |
| `GEMINI_API_KEY`, `GARMIN_EMAIL`, `GARMIN_PASSWORD` | vide | Anciens réglages, lus seulement en secours. Une clé saisie sur le site est prioritaire. |
| `COROS_MCP_GATEWAY` | `https://mcp.coros.com` | Adresse du serveur officiel COROS |
| `ENDURANCE_VERIFIER_MAJ` | `1` dans le programme Windows, `0` sinon | Recherche d'une nouvelle version au lancement |
| `ENDURANCE_HOTES_AUTORISES` | vide | Noms d'hôte acceptés en plus de `127.0.0.1`, `localhost` et `*.ts.net`, séparés par des virgules (voir « Sécurité ») |

### 6. Où sont les données

| Installation | Dossier des données |
|---|---|
| Développement | Dossier du projet : `data/endurance.db`, `.garmin_tokens/`, `.coros_tokens/`, `.connexions/`, `.env` |
| Programme Windows | `%LOCALAPPDATA%\Endurance AI Coach`, avec le journal dans `journal\endurance-coach.log` |
| Serveur Linux | `~/endurance-coach/donnees` |

Pour sauvegarder tes données, copie la base `endurance.db` quand l'application est fermée. Les clés et les sessions des montres ne se transportent pas d'une machine à l'autre : il faut les ressaisir.

---

## 🖥️ Serveur Linux et Tailscale (PC + téléphone)

L'application peut tourner sur une petite machine Linux toujours allumée. Elle est testée sur une Jetson Xavier NX (JetPack 5, Ubuntu 20.04). Le PC et le téléphone l'ouvrent alors dans leur navigateur grâce à **Tailscale**, et toutes les données restent sur ce serveur.

N'utilise qu'une installation à la fois, le serveur ou le PC. Sinon, tu auras deux bases qui divergent.

* **Prérequis :** Linux 64 bits avec systemd, et une connexion SSH par clé depuis le PC, par exemple un alias `xavier` dans `~/.ssh/config`. Le Python du système n'est pas utilisé : `uv` installe Python 3.13 dans le dossier de l'application.
* **Installation et mises à jour, depuis le PC :** double-clique sur `deploiement\Envoyer_vers_Linux.bat` (cible SSH `xavier`), ou lance-le avec `-Cible utilisateur@machine`.
  * Il envoie le code, puis l'installe. Il n'envoie jamais le `.env`, la base, les jetons ni les clés.
  * La version précédente est gardée, et reprise si la nouvelle ne démarre pas.
* **Copier ta base sur le serveur :** `deploiement\Envoyer_vers_Linux.bat -CopierBase`.
  * ⚠️ Cette commande **remplace** la base du serveur par celle du PC. Ne l'utilise que pour une première installation, ou si la base du PC est la plus récente.
  * L'ancienne base du serveur est gardée en `avant-copie.endurance.db`.
  * Les clés des IA et le compte de la montre sont à ressaisir sur le serveur : Windows chiffre ceux du PC, et ils sont illisibles ailleurs.
* **Sur le serveur :**
  * dossiers dans `~/endurance-coach` : `app` (code), `donnees` (base, jetons, clés), `venv` et `outils` (Python) ;
  * le service `endurance-coach` écoute sur `127.0.0.1:7255` ;
  * état : `systemctl --user status endurance-coach` ;
  * journal : `journalctl --user-unit endurance-coach -f`.
* **Une seule fois sur le serveur, avec sudo :**
  ```bash
  sudo loginctl enable-linger $USER                # l'appli démarre avec la machine, même sans session ouverte
  sudo timedatectl set-timezone Europe/Paris       # fuseau de l'athlète, sinon les dates se décalent après minuit
  curl -fsSL https://tailscale.com/install.sh | sh # installe Tailscale
  sudo tailscale up                                # affiche un lien pour relier la machine à ton compte Tailscale
  sudo tailscale serve --bg 7255                   # met l'appli en HTTPS, pour tes appareils seulement
  ```
* **PC et téléphone :** installe l'application Tailscale et connecte-la au même compte. Ouvre ensuite l'adresse `https://…ts.net` affichée par `tailscale serve status`.
* Le serveur Linux n'affiche pas le bandeau de mise à jour : il se met à jour avec `Envoyer_vers_Linux.bat`.

---

## 📦 Installateur Windows et nouvelles versions

* **Fabriquer l'installateur :** double-clique sur `deploiement\Fabriquer_installateur_Windows.bat`. Prérequis, une seule fois : Python 3.13 et Inno Setup 6 (`winget install JRSoftware.InnoSetup`). Le script :
  1. prépare son propre environnement Python dans `construction\`, avec PyInstaller et pywebview ;
  2. crée le programme avec PyInstaller ;
  3. vérifie qu'il n'embarque ni le `.env`, ni la base, ni les jetons ou les clés ;
  4. l'essaie sans fenêtre ni réseau (`EnduranceAICoach.exe --auto-test`) ;
  5. produit `dist\EnduranceAICoach-Setup-<version>.exe`.

  Les dossiers `construction\` et `dist\` sont ignorés par Git : le Setup se partage par une *Release* GitHub, pas dans le code.
* **Publier une nouvelle version :**
  1. Dans un terminal ouvert dans le dossier du projet, lance `deploiement\Fabriquer_installateur_Windows.bat -Nouvelle`. Le script passe `VERSION` de `config.py` à la version suivante (1.4.0 → 1.5.0), puis fabrique le Setup. Pour choisir la version : `-Version 1.4.1`. Sans option, il garde la version actuelle. Commite ensuite `config.py`.
  2. Sur GitHub, crée une *Release* dans `MoreiraVasco/endurance-ai-coach` (`DEPOT_GITHUB` dans `config.py`). Son tag porte la version (`v1.2.0`). Joins-y le Setup et colle la notice dans la description. Les brouillons et les pré-versions (*pre-release*) ne sont pas proposés.
  3. Au lancement, au plus une fois par jour, le programme installé compare sa version à cette dernière *Release*. Si elle est plus récente, il affiche un bandeau « Nouvelle version disponible ».
  4. « Mettre à jour » télécharge l'installateur et vérifie qu'il est complet. L'application se ferme, s'installe sans poser de questions, puis se rouvre. Les données sont gardées.

  La version 1.0.0 n'avait pas ce bandeau : ses utilisateurs installent la 1.1.0 une fois à la main. Le mode développement et le serveur Linux ne vérifient rien.
* **Chez la personne :**
  * L'installation ne demande pas de droits administrateur. Elle va dans `%LOCALAPPDATA%\Programs\Endurance AI Coach`, avec une icône sur le Bureau et dans le menu Démarrer.
  * L'application s'ouvre dans sa propre fenêtre, avec WebView2, le moteur d'Edge présent dans Windows 10 et 11. Sans WebView2, elle s'ouvre dans le navigateur.
  * Elle n'écoute que sur ce PC, sur un port libre à partir de 7256.
  * Ses données sont dans `%LOCALAPPDATA%\Endurance AI Coach`. Une mise à jour ou une désinstallation n'y touche pas.
  * Au premier lancement, la base est vierge, et un guide de démarrage propose les réglages : clé du coach IA, montre, objectif et seuils. Une base existante ne l'affiche pas.
* **Partage :** envoie le lien https://github.com/MoreiraVasco/endurance-ai-coach/releases/latest. Il mène toujours à la dernière version.
* **Ton installation de développement ne change pas :** `Lancer_Endurance_Coach.bat` garde le port 7255 et le dossier du projet. Le programme installé a son propre port et son propre dossier de données.

---

## 📊 Format du fichier Excel à importer (`.xlsx`)

L'importeur (`services/excel_service.py`) accepte un classeur **Excel (`.xlsx`)**, ou un fichier Google Sheets exporté au format `.xlsx`. Un exemple est fourni : `data/exemple_planning.xlsx`. L'importeur :

* détecte les onglets hebdomadaire et quotidien grâce à leurs en-têtes de colonnes ;
* normalise les dates (`AAAA-MM-JJ` ou `JJ/MM–JJ/MM`) et les durées en minutes ;
* enregistre le planning dans la base locale.

### 1. Onglet `Planning_Hebdo_Import` (vue hebdomadaire)

Il définit le volume cible et les directives de chaque semaine d'entraînement :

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

### 2. Onglet `Planning quotidien` (séance par séance)

Il décrit chaque séance de la journée. Le Coach IA s'y compare et explique ses écarts dans `justification_ecart_excel` :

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
| **`Moment`** *(optionnel)* | `Matin`, `Midi`, `Soir`, `Matin (à la suite)` | Moment de la journée ; « à la suite » : enchaînée avec la séance précédente |
| **`RPE réel`** *(optionnel)* | `6` | Ressenti d'effort sur 10 |
| **`Notes`** *(optionnel)* | Texte libre | Observations complémentaires |

> **Note :** le classeur peut contenir d'autres onglets informatifs, comme `À lire` ou `Repères & Nutrition`, sans gêner l'import. La ligne d'en-tête est recherchée parmi les 10 premières lignes. Elle doit contenir au moins 3 libellés courts, dont `Semaine` et `Discipline` pour l'onglet quotidien, ou `Volume total` pour l'onglet hebdomadaire.
>
> À chaque nouvel import, les semaines déjà commencées de l'ancien plan sont archivées (table `planning_macro_archive`). L'alerte « cycle 3:1 » du coach garde ainsi l'historique prévu et réalisé.
>
> Le statut « Fait » est mis automatiquement quand une séance réalisée a le même jour et la même discipline qu'une séance du plan. La séance réalisée vient de la montre ou d'une saisie manuelle.

---

## 🔒 Sécurité et données personnelles

* **Pas de compte ni de mot de passe dans l'application.** Elle agit sur ton compte Garmin ou COROS et enregistre les clés de tes IA. C'est pour cela qu'elle n'écoute que sur ta machine (`127.0.0.1`).
* **Protection contre les autres sites ouverts dans le navigateur** (`core/securite.py`, appliquée à toutes les requêtes) :
  * **Nom d'hôte :** l'application ne répond qu'à `127.0.0.1`, `localhost` et aux adresses Tailscale (`*.ts.net`). Cela bloque le « DNS rebinding », où un site fait pointer son propre nom vers ta machine. Pour l'ouvrir sous un autre nom (`monserveur.lan`, adresse IP du réseau local), ajoute ce nom à `ENDURANCE_HOTES_AUTORISES`.
  * **Modifications :** toute requête qui modifie des données doit venir d'une page de l'application. Un site piégé ne peut donc ni supprimer tes séances, ni changer ton profil, ni consommer le quota de ton IA. Les programmes sans navigateur, comme `curl` ou le lanceur Windows, restent acceptés.
  * **Lecture :** un autre site ne peut pas interroger l'API.
  * **Affichage :** la page ne peut pas être affichée cachée dans un autre site.
* N'utilise `--host 0.0.0.0` que sur un réseau de confiance. Pour un accès à distance, passe par Tailscale (`tailscale serve`), jamais par `tailscale funnel`, qui l'ouvrirait à tout Internet.
* **Ce qui ne quitte pas ta machine :** la base, les séances manuelles, les jetons des montres et les clés. Le mot de passe Garmin n'est jamais enregistré, et l'application ne voit jamais le mot de passe COROS.
* **Ce qui est envoyé au fournisseur de l'IA utilisée** (et à celui de l'IA de secours quand elle prend le relais) **:** le contexte d'entraînement nécessaire aux coachs, c'est-à-dire le profil, les séances et la récupération récentes, le planning et l'état de forme. Avec l'offre gratuite de Gemini, Google peut utiliser ces données pour améliorer ses modèles (voir [MENTIONS_LEGALES.md](MENTIONS_LEGALES.md)). Avec une IA locale, elles ne vont que sur la machine qui la fait tourner.
* **Adresse d'une IA :** hors du réseau privé et de Tailscale, une adresse sans `https` est refusée, pour que la clé et les données ne circulent pas en clair.
* **Ce que Git ignore :** `.env`, `.garmin_tokens/`, `.coros_tokens/`, `.connexions/`, la base et les fichiers Excel (sauf l'exemple). Les recettes de fabrication vérifient aussi qu'aucun de ces fichiers n'entre dans l'installateur.

---

## 🧪 Tester sans risque

### Tests automatiques (`tests/`)

```bash
python tests/lancer_tests.py              # toutes les suites (≈ 2 min)
python tests/lancer_tests.py gemini macro # seulement les suites dont le nom contient « gemini » ou « macro »
python tests/lancer_tests.py -v           # avec le détail de chaque vérification
```

Aucune dépendance en plus de `requirements.txt` (pas de pytest). Chaque suite tourne dans son propre processus et affiche une ligne `BILAN`. Le lanceur renvoie le code 0 si toutes les suites réussissent, 1 sinon.

**Isolation (`tests/banc.py`).** Les suites ne touchent jamais tes vraies données :

* **Dossier jetable :** chaque suite reçoit son propre dossier temporaire, effacé à la fin (`GARDER_ESSAIS=1` le conserve pour l'examiner). La base, les jetons Garmin et COROS, et les secrets y sont dirigés avant le chargement de `config`.
* **Pas de `.env` lu :** ton `.env` et `.connexions/` ne sont jamais lus. Le banc vérifie avant chaque suite que tous les chemins sont dans le dossier jetable.
* **Réseau bloqué :** seules les connexions locales (`127.0.0.1`) passent.
* **Services simulés :**
  * Gemini, par la couche HTTP du vrai SDK google-genai (`faux_gemini.py`) ;
  * les autres IA (OpenAI, Mistral, OpenRouter, Claude, Ollama), par un faux serveur local (`faux_ia.py`) ;
  * COROS, par un faux serveur local qui sert de vrais fichiers FIT (`faux_coros.py`, `fit_minimal.py`) ;
  * Garmin, par un client bloqué ou simulé.
* **Base d'exemple fabriquée (`donnees_exemple.py`) :** athlète, profil triathlon longue distance de 22 semaines et 5 semaines d'historique, avec des dates calculées à partir d'aujourd'hui. Aucune donnée personnelle n'est dans le dépôt.

| Suite | Ce qu'elle vérifie |
|---|---|
| `test_garde_fous_charge` | Séances dures, jours intenses consécutifs, plafond par phase, règles d'agencement, volume de la semaine, natation intense, enveloppe |
| `test_objectifs_intermediaires` | Courses pendant la préparation : jour J, veille et lendemain selon le niveau, estimations, prompt, route |
| `test_moments_journee` | Matin, midi ou soir des jours fixes, jours à plusieurs séances (moments, séances à la suite) : migration, API, garde-fous, prompt, Excel, synchro vers le macro-planning |
| `test_etat_forme` | État de forme déclaré : normalisation, consignes au coach, sports à éviter, route |
| `test_structure_saison` | Cycles 3+1, montée, pic, affûtage, objectifs intermédiaires |
| `test_themes_blocs` | Bibliothèque de séances, forces et faiblesses, thèmes des blocs (choix de l'IA, corrections, équilibre des sports, progression, reprise), coach hebdomadaire, Excel |
| `test_formats_epreuve` | Formats d'épreuve neutres, reconnaissance longue / mi-distance, anciens libellés migrés, base renommée au démarrage du serveur |
| `test_macro_saison`, `test_depart_macro`, `test_allongement`, `test_profil_montee` | Macro-planning : repère de départ, semaines complétées, plafonds, montée du profil |
| `test_reprise_generation`, `test_reprise_macro` | Génération macro interrompue (503, quota du jour, import en échec) puis reprise |
| `test_gemini` | Schémas envoyés, relances, bascule de modèle, génération hebdo et macro complètes |
| `test_progression` | Avancement affiché pendant les générations : étapes, imprévus et compte à rebours, barre des semaines, détail technique, échec, lecture par HTTP pendant l'attente |
| `test_seuils_auto` | Seuil course, FTP et CSS calculés d'après les séances (efforts prouvés durs, tests natation), cases « Auto », routes, ancienne base |
| `test_fc_zones` | FC de repos et FC max, plafond Z2, temps en zones, synchro de récupération, TRIMP, préfixe Garmin |
| `test_coros_bout_en_bout`, `test_envoi_coros` | COROS : connexion, import FIT, envoi des séances du plan (faux serveur) |
| `test_ia_fournisseurs` | Autres IA : adresses, vérification des clés, format envoyé à chaque fournisseur, erreurs, relance, IA de secours, IA locale |
| `test_connexions`, `test_garmin_inchange` | Fenêtres de connexion, IA enregistrées, choix de la montre, Garmin inchangé |
| `test_garmin_natation` | Tours de piscine Garmin : distances au mètre près (allure juste sur 25 m), pauses marquées « Repos » |
| `test_securite` | Nom d'hôte, origine des modifications sur chacune des routes, lecture de l'API depuis un autre site, en-têtes de sécurité |
| `test_mise_a_jour`, `test_accueil` | Recherche de mise à jour (fausse API GitHub), page d'accueil, base neuve ou ancienne base migrée |

**Écrire une suite.** Crée `tests/test_<nom>.py`. Appelle `banc.preparer("<nom>")` avant tout import du projet, puis vérifie avec `banc.verifier` ou `banc.egal`. Termine par `banc.terminer()`. Le lanceur la trouve tout seul.

Ne sont pas automatisés :

* l'interface dans un navigateur ;
* la fenêtre du programme Windows ;
* la fabrication de l'installateur.

L'installateur a son propre contrôle, présenté plus bas.

### Essais manuels

Le dossier du projet contient tes vraies données : la base, les jetons Garmin et COROS, le `.env`. Pour un essai à la main :

* **Base :** travaille sur une copie de la base, en donnant son chemin absolu à `DB_PATH` avant de lancer quoi que ce soit. Le `.env` ne remplace pas une variable déjà définie.
* **Comptes :** pointe `GARMIN_TOKEN_DIR`, `COROS_TOKEN_DIR` et `CONNEXIONS_DIR` vers des dossiers vides.
* **Programme fabriqué :** `EnduranceAICoach.exe --auto-test DOSSIER` le vérifie avec des données d'essai, sans fenêtre ni réseau. Il renvoie le code 0 si tout va bien.
* **Mise à jour :** `ENDURANCE_URL_MISE_A_JOUR` remplace l'adresse de l'API GitHub par celle d'une fausse API locale.
* **Fins de ligne :** les fichiers source, tests compris, sont en fins de ligne Windows (CRLF). Garde-les ainsi.

---

## ⚠️ Limites connues et pistes d'amélioration

### Limites connues

* **Garmin** passe par la bibliothèque non officielle `garminconnect`. Un changement côté Garmin peut casser la connexion jusqu'à une mise à jour de la bibliothèque.
* **COROS :** 50 fichiers FIT par 24 h, envoi limité à la course à pied, au vélo et au trail, et pas de suppression des séances envoyées.
* **Gemini gratuit :** le nombre de requêtes par jour est limité, et Google est parfois saturé (erreurs 503). La reprise du macro-planning, la relance automatique et une [IA de secours](#ia-du-coach) limitent la casse.
* **Autres IA :** elles sont testées avec un faux serveur, pas avec les vrais services. Utilise « Essayer » après avoir ajouté une IA.
* **Installateur non signé :** SmartScreen affiche un avertissement au premier lancement.
* **Une seule base à la fois :** pas de synchronisation entre le PC et le serveur Linux.
* **Pas de compte utilisateur :** une installation sert un seul athlète.

### Pistes d'amélioration (analyse du code, décembre 2026)

Par ordre de priorité :

1. **Lancer les tests sur GitHub à chaque envoi.** Les tests sont dans `tests/` (voir « Tester sans risque »). Il reste à les lancer automatiquement avec GitHub Actions, gratuit pour un dépôt public. Ils n'ont besoin ni de réseau ni de secrets.
2. **Base SQLite plus robuste quand plusieurs appareils l'utilisent :**
   * fermer chaque connexion après usage ;
   * activer le mode WAL et un délai d'attente, pour éviter « database is locked » quand une synchro et un coach écrivent en même temps.
3. **Journal unique :** remplacer les `print` et `traceback.print_exc()` par le module `logging`, pour retrouver les erreurs dans le journal du programme Windows et dans `journalctl`. Montrer à l'interface un message clair plutôt que le texte brut de l'erreur.
4. **`static/index.html` et ses `onclick` :** la page unique (≈ 1 200 lignes) porte encore toutes les fenêtres et appelle les fonctions par `window`. La découper demanderait de charger des morceaux de page à la volée ; à faire si l'interface grossit encore.
5. **Petits nettoyages :**
   * vérifier une empreinte SHA-256 du Setup téléchargé par la mise à jour.

---

## ⚖️ Licence et mentions légales

* **Licence :** le code est sous licence MIT (fichier [LICENSE](LICENSE)). Tu peux l'utiliser, le modifier et le redistribuer, à condition de garder la mention de copyright et le texte de la licence. Il est fourni sans garantie.
* **Composants tiers :** Tailwind CSS et Chart.js (MIT, textes dans [static/vendor/LICENCES.txt](static/vendor/LICENCES.txt)), et les bibliothèques Python de `requirements.txt`, sous licences MIT, BSD, Apache 2.0, PSF ou MPL 2.0. Le programme Windows joint leurs textes dans `LICENCES_TIERCES.txt`, produit à chaque fabrication par `deploiement/windows/licences_tierces.py`.
* **Marques :** Garmin, COROS, Google, Gemini, OpenAI, GPT, Anthropic, Claude, Mistral, OpenRouter et Ollama appartiennent à leurs propriétaires et ne servent qu'à nommer les services auxquels l'application se connecte. Le projet est indépendant et n'est affilié à aucune de ces sociétés, ni à aucun organisateur de courses. Les formats d'épreuve sont décrits par leurs distances.
* **Santé :** l'application ne remplace ni un médecin ni un entraîneur. Ses plans sont générés automatiquement et peuvent être inadaptés.

Le détail est dans [MENTIONS_LEGALES.md](MENTIONS_LEGALES.md) : traduction française de la licence, services tiers et données envoyées, RGPD, avertissement santé.
