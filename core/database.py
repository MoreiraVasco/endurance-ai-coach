import json
import os
import sqlite3
from datetime import date, datetime
import config
from config import DB_PATH
from core.formats_epreuve import ANCIENS_LIBELLES, FORMAT_PAR_DEFAUT, FORMAT_TRI_MI_DISTANCE


def get_connection() -> sqlite3.Connection:
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    return sqlite3.connect(DB_PATH)


def adopter_nom_actuel_base() -> None:
    """
    Au démarrage du serveur seulement : renomme la base créée sous l'ancien nom par les premières versions en
    data/endurance.db. Jamais à l'import d'un module : le contrôle d'installation du serveur Linux, ou un script,
    charge le code pendant que l'ancienne version de l'application tourne encore sur ce fichier. Rien n'est renommé si
    un journal SQLite est à côté (base mal fermée) : l'ancien nom sert encore jusqu'au démarrage suivant.
    """
    global DB_PATH
    ancienne, nouvelle = config.ANCIENNE_BASE_PAR_DEFAUT, config.BASE_PAR_DEFAUT
    if DB_PATH != ancienne or os.path.exists(nouvelle):
        return
    if any(os.path.exists(ancienne + suffixe) for suffixe in ("-wal", "-shm", "-journal")):
        print("[Base] Journal SQLite présent : la base garde son ancien nom jusqu'au prochain démarrage.", flush=True)
        return
    try:
        os.rename(ancienne, nouvelle)
    except OSError as exc:
        print(f"[Base] Renommage de la base impossible ({exc}) : elle garde son ancien nom.", flush=True)
        return
    DB_PATH = config.DB_PATH = nouvelle
    print(f"[Base] Base renommée : {nouvelle}", flush=True)


JOURS_SEMAINE_ORDRE = [
    "Lundi",
    "Mardi",
    "Mercredi",
    "Jeudi",
    "Vendredi",
    "Samedi",
    "Dimanche",
]
MOMENTS_JOURNEE = ("matin", "midi", "soir")


def sec_to_pace(total_sec: int | float | None) -> str:
    """Convertit une durée en secondes en format 'm:ss'."""
    if total_sec is None or total_sec <= 0:
        return "0:00"
    sec_int = int(round(total_sec))
    minutes = sec_int // 60
    secondes = sec_int % 60
    return f"{minutes}:{secondes:02d}"


def pace_to_sec(pace_str: str) -> int:
    """Convertit une allure 'm:ss' ou 'mm:ss' en secondes entières."""
    texte = (pace_str or "").strip()
    if ":" not in texte:
        raise ValueError(f"Format d'allure invalide '{pace_str}' (attendu mm:ss, ex: 4:45).")
    parts = texte.split(":")
    if len(parts) != 2:
        raise ValueError(f"Format d'allure invalide '{pace_str}' (attendu mm:ss).")
    minutes = int(parts[0])
    secondes = int(parts[1])
    if minutes < 0 or secondes < 0 or secondes >= 60:
        raise ValueError(f"Valeurs d'allure hors limites dans '{pace_str}'.")
    total = minutes * 60 + secondes
    if total <= 0:
        raise ValueError("L'allure doit être supérieure à 0:00.")
    return total


def calculer_echeance_et_phase(
    date_competition: str | None, reference_date: date | None = None
) -> dict:
    """
    Calcule dynamiquement le compte à rebours (jours/semaines) et la phase de périodisation
    à partir de la date de compétition cible.
    """
    ref = reference_date or datetime.now().date()
    date_str = (date_competition or "").strip()[:10]
    if not date_str:
        return {
            "valide": False,
            "date_competition": "",
            "jours_restants": None,
            "semaines_restantes": None,
            "semaines_entieres": None,
            "phase_periodisation": "Entretien / Développement général",
            "est_passee": False,
        }

    try:
        d_comp = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return {
            "valide": False,
            "date_competition": date_str,
            "jours_restants": None,
            "semaines_restantes": None,
            "semaines_entieres": None,
            "phase_periodisation": "Entretien / Développement général",
            "est_passee": False,
        }

    jours_restants = (d_comp - ref).days
    semaines_restantes = round(jours_restants / 7.0, 1)
    semaines_entieres = max(0, (jours_restants + 6) // 7)

    if jours_restants < 0:
        phase = "Transition / Récupération post-objectif"
    elif semaines_restantes <= 3.0:
        phase = "Affûtage (Taper)"
    elif semaines_restantes <= 10.0:
        phase = "Spécifique Compétition"
    elif semaines_restantes <= 20.0:
        phase = "Développement (Build)"
    else:
        phase = "Base Aérobie"

    return {
        "valide": True,
        "date_competition": date_str,
        "jours_restants": jours_restants,
        "semaines_restantes": semaines_restantes,
        "semaines_entieres": semaines_entieres,
        "phase_periodisation": phase,
        "est_passee": jours_restants < 0,
    }


def _normaliser_liste_jours(jours_raw) -> list[str]:
    """Normalise une liste de jours français dans l'ordre Lundi -> Dimanche."""
    if isinstance(jours_raw, str):
        try:
            jours_raw = json.loads(jours_raw)
        except Exception:
            jours_raw = [j.strip() for j in jours_raw.split(",") if j.strip()]
    if not isinstance(jours_raw, list):
        return []

    mapping = {j.lower()[:3]: j for j in JOURS_SEMAINE_ORDRE}
    trouves = set()
    for item in jours_raw:
        cle = str(item or "").strip().lower()[:3]
        if cle in mapping:
            trouves.add(mapping[cle])
    return [j for j in JOURS_SEMAINE_ORDRE if j in trouves]


def _normaliser_jours_fixes(jours_fixes_raw) -> dict[str, list[str]]:
    """Normalise le dictionnaire JSON discipline -> liste de jours imposés."""
    if isinstance(jours_fixes_raw, str):
        try:
            jours_fixes_raw = json.loads(jours_fixes_raw)
        except Exception:
            jours_fixes_raw = {}
    if not isinstance(jours_fixes_raw, dict):
        return {}

    resultat: dict[str, list[str]] = {}
    for disc, jours in jours_fixes_raw.items():
        cle_disc = str(disc or "").strip().lower()
        if not cle_disc:
            continue
        liste_jours = _normaliser_liste_jours(jours)
        if liste_jours:
            resultat[cle_disc] = liste_jours
    return resultat


def normaliser_moment(valeur) -> str:
    """Moment de la journée d'une séance : « matin », « midi », « soir », ou vide (non précisé)."""
    texte = str(valeur or "").strip().lower()
    return texte if texte in MOMENTS_JOURNEE else ""


def _normaliser_moments_fixes(moments_raw, jours_fixes: dict[str, list[str]]) -> dict[str, dict[str, str]]:
    """
    Normalise le dictionnaire JSON discipline -> {jour: moment}, ex. {"natation": {"Lundi": "matin"}}. Seuls les jours
    fixes de la discipline (`jours_fixes`, déjà normalisés) gardent un moment ; un jour absent n'a pas de préférence.
    """
    if isinstance(moments_raw, str):
        try:
            moments_raw = json.loads(moments_raw)
        except Exception:
            moments_raw = {}
    if not isinstance(moments_raw, dict):
        return {}

    resultat: dict[str, dict[str, str]] = {}
    for disc, moments in moments_raw.items():
        cle_disc = str(disc or "").strip().lower()
        if not isinstance(moments, dict):
            continue
        par_jour: dict[str, str] = {}
        for jour_raw, moment_raw in moments.items():
            moment = normaliser_moment(moment_raw)
            for jour in _normaliser_liste_jours([jour_raw]):
                if moment and jour in jours_fixes.get(cle_disc, []):
                    par_jour[jour] = moment
        if par_jour:
            resultat[cle_disc] = {j: par_jour[j] for j in JOURS_SEMAINE_ORDRE if j in par_jour}
    return resultat


def _normaliser_regles_agencement(regles_raw) -> list[str]:
    """Normalise la liste JSON des règles d'agencement."""
    if isinstance(regles_raw, str):
        try:
            regles_raw = json.loads(regles_raw)
        except Exception:
            regles_raw = [r.strip() for r in regles_raw.split("\n") if r.strip()]
    if not isinstance(regles_raw, list):
        return []
    propres: list[str] = []
    for r in regles_raw:
        txt = str(r or "").strip()
        if txt and txt not in propres:
            propres.append(txt)
    return propres


# Montée du volume jusqu'au pic (structure de saison calculée par l'app) : hausse constante pour atteindre le volume
# cible au début du pic, ou +8 % à chaque semaine de charge jusqu'au volume cible
MONTEE_REGULIERE = "reguliere"
MONTEE_RAPIDE = "rapide"
MODES_MONTEE_VOLUME = (MONTEE_REGULIERE, MONTEE_RAPIDE)


def _normaliser_montee_volume(valeur) -> str:
    """Mode de montée du volume enregistré (« reguliere » par défaut)."""
    texte = str(valeur or "").strip().lower()
    return texte if texte in MODES_MONTEE_VOLUME else MONTEE_REGULIERE


# Objectifs intermédiaires d'un profil (courses pendant la préparation de la compétition principale)
NIVEAUX_OBJECTIF = {1: "Pour le plaisir", 2: "Bien performer", 3: "Performance maximale"}
SPORTS_OBJECTIF = {
    "course": "Course à pied",
    "velo": "Vélo",
    "natation": "Natation",
    "triathlon": "Triathlon / multisport",
}
NB_MAX_OBJECTIFS_INTERMEDIAIRES = 20


def _normaliser_objectifs_intermediaires(objectifs_raw, strict: bool = False) -> list[dict]:
    """
    Normalise la liste JSON des objectifs intermédiaires, triée par date :
    {"nom", "date" (AAAA-MM-JJ), "sport", "distance", "niveau" (1 à 3), "objectif"}.
    En mode strict (enregistrement), une date invalide lève une ValueError ; sinon l'entrée est ignorée.
    """
    if isinstance(objectifs_raw, str):
        try:
            objectifs_raw = json.loads(objectifs_raw or "[]")
        except Exception:
            objectifs_raw = []
    if not isinstance(objectifs_raw, list):
        return []
    if strict and len(objectifs_raw) > NB_MAX_OBJECTIFS_INTERMEDIAIRES:
        raise ValueError(f"{NB_MAX_OBJECTIFS_INTERMEDIAIRES} objectifs intermédiaires au maximum par profil.")

    propres: list[dict] = []
    for brut in objectifs_raw[:NB_MAX_OBJECTIFS_INTERMEDIAIRES]:
        if not isinstance(brut, dict):
            continue
        sport = str(brut.get("sport") or "course").strip().lower()
        if sport not in SPORTS_OBJECTIF:
            sport = "course"
        nom = " ".join(str(brut.get("nom") or "").split())[:120] or f"Course ({SPORTS_OBJECTIF[sport].lower()})"
        date_txt = str(brut.get("date") or "").strip()[:10]
        try:
            datetime.strptime(date_txt, "%Y-%m-%d")
        except ValueError:
            if strict:
                raise ValueError(f"Date manquante ou invalide pour l'objectif intermédiaire « {nom} ».")
            continue
        try:
            niveau = int(brut.get("niveau") or 2)
        except (TypeError, ValueError):
            niveau = 2
        propres.append({
            "nom": nom,
            "date": date_txt,
            "sport": sport,
            "distance": " ".join(str(brut.get("distance") or "").split())[:60],
            "niveau": min(3, max(1, niveau)),
            "objectif": " ".join(str(brut.get("objectif") or "").split())[:160],
        })
    return sorted(propres, key=lambda o: o["date"])


def init_db() -> None:
    """Initialise les tables SQLite et migre les colonnes avancées sans effacer l'historique."""
    with get_connection() as conn:
        # Base neuve (premier lancement d'une installation) : profil de départ neutre et guide de démarrage
        base_neuve = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'profil_athlete'"
        ).fetchone() is None
        conn.execute("""
            CREATE TABLE IF NOT EXISTS activites (
                activity_id TEXT PRIMARY KEY,
                date_act TEXT,
                sport TEXT,
                distance_km REAL,
                duree_min REAL,
                bpm_moy INTEGER,
                bpm_max INTEGER,
                temps_z2_min REAL,
                temps_z3_plus_min REAL,
                decouplage_pct REAL,
                puissance_moy INTEGER,
                cadence_moy INTEGER,
                te_aerobie REAL,
                details_json TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS coach_rapports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date_generation TEXT,
                contenu_json TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS etat_physiologique (
                date_jour TEXT PRIMARY KEY,
                hrv_nuit INTEGER,
                fc_repos INTEGER,
                score_sommeil INTEGER,
                training_readiness INTEGER,
                body_battery INTEGER
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS activites_ignorees (
                activity_id TEXT PRIMARY KEY,
                date_suppression TEXT,
                date_act TEXT,
                sport TEXT,
                distance_km REAL,
                duree_min REAL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS profil_athlete (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                poids_kg REAL DEFAULT 75.0,
                ftp_velo_w INTEGER DEFAULT 240,
                allure_seuil_cap_sec INTEGER DEFAULT 285,
                css_natation_sec INTEGER DEFAULT 105,
                plafond_z2_bpm INTEGER DEFAULT 149,
                date_maj TEXT
            )
        """)
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS profils_entrainement (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                est_actif INTEGER NOT NULL DEFAULT 0,
                nom_profil TEXT NOT NULL,
                nom_competition TEXT NOT NULL DEFAULT '',
                date_competition TEXT NOT NULL DEFAULT '',
                format_epreuve TEXT NOT NULL DEFAULT '{FORMAT_PAR_DEFAUT}',
                objectif_principal TEXT NOT NULL DEFAULT '',
                objectif_chrono TEXT NOT NULL DEFAULT '',
                nb_natation INTEGER NOT NULL DEFAULT 2,
                nb_velo INTEGER NOT NULL DEFAULT 3,
                nb_course INTEGER NOT NULL DEFAULT 3,
                nb_renfo INTEGER NOT NULL DEFAULT 1,
                quotas_ia_auto INTEGER NOT NULL DEFAULT 0,
                quotas_ia_auto_natation INTEGER NOT NULL DEFAULT 0,
                quotas_ia_auto_velo INTEGER NOT NULL DEFAULT 0,
                quotas_ia_auto_course INTEGER NOT NULL DEFAULT 0,
                quotas_ia_auto_renfo INTEGER NOT NULL DEFAULT 0,
                volume_hebdo_cible_h REAL NOT NULL DEFAULT 10.5,
                duree_max_sortie_longue_velo INTEGER NOT NULL DEFAULT 240,
                distance_max_sortie_longue_cap REAL NOT NULL DEFAULT 24.0,
                sortie_longue_ia_auto INTEGER NOT NULL DEFAULT 0,
                sortie_longue_ia_auto_velo INTEGER NOT NULL DEFAULT 0,
                sortie_longue_ia_auto_course INTEGER NOT NULL DEFAULT 0,
                jours_fixes TEXT NOT NULL DEFAULT '{{}}',
                jours_repos TEXT NOT NULL DEFAULT '[]',
                regles_agencement TEXT NOT NULL DEFAULT '[]',
                materiel_disponible TEXT NOT NULL DEFAULT '',
                consignes_specifiques TEXT NOT NULL DEFAULT '',
                date_creation TEXT,
                date_maj TEXT,
                objectifs_intermediaires TEXT NOT NULL DEFAULT '[]',
                montee_volume TEXT NOT NULL DEFAULT 'reguliere',
                moments_fixes TEXT NOT NULL DEFAULT '{{}}'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS planning_macro_hebdo (
                semaine_code TEXT PRIMARY KEY,
                date_debut TEXT NOT NULL,
                date_fin TEXT NOT NULL,
                phase TEXT NOT NULL,
                est_assimilation INTEGER DEFAULT 0,
                volume_total_min INTEGER DEFAULT 0,
                min_natation INTEGER DEFAULT 0,
                min_velo INTEGER DEFAULT 0,
                min_cap INTEGER DEFAULT 0,
                min_muscu INTEGER DEFAULT 0,
                nb_seances INTEGER DEFAULT 0,
                focus_nutrition TEXT,
                volume_endurance_initial_min INTEGER DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS planning_macro_seances (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                semaine_code TEXT NOT NULL,
                date_seance TEXT NOT NULL,
                jour TEXT NOT NULL,
                discipline TEXT NOT NULL,
                duree_min INTEGER DEFAULT 0,
                distance_cible TEXT,
                intensite TEXT,
                contenu TEXT,
                nutrition_consigne TEXT,
                statut_excel TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS planning_macro_meta (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                fichier TEXT,
                date_import TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS planning_macro_feuilles (
                ordre INTEGER PRIMARY KEY,
                nom_feuille TEXT NOT NULL,
                lignes_json TEXT NOT NULL
            )
        """)
        # Génération du macro-planning IA interrompue (service saturé, quota...) : semaines déjà obtenues de l'IA,
        # reprises à la relance du même plan au lieu d'être redemandées
        conn.execute("""
            CREATE TABLE IF NOT EXISTS macro_generation_en_cours (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                signature TEXT NOT NULL,
                date_maj TEXT,
                titre TEXT,
                strategie TEXT,
                semaines_json TEXT NOT NULL,
                reference_depart_json TEXT
            )
        """)
        # Repères de départ d'un athlète amateur (70 kg, FTP 200 W, seuil 5'30/km, CSS 2'00/100 m, Z2 145 bpm), à
        # ajuster dans « Seuils & Zones ». date_maj vide : jamais enregistrés par l'athlète (étape du guide de démarrage).
        conn.execute(
            """
            INSERT OR IGNORE INTO profil_athlete
                (id, poids_kg, ftp_velo_w, allure_seuil_cap_sec, css_natation_sec, plafond_z2_bpm, date_maj)
            VALUES (1, 70.0, 200, 330, 120, 145, NULL)
            """
        )

        # Profil d'entraînement actif de départ si la table est vide : sans course visée, avec les valeurs d'un
        # « Nouveau profil » de la fenêtre Objectifs. date_maj vide tant que l'athlète ne l'a pas enregistré.
        nb_profils = conn.execute("SELECT COUNT(*) FROM profils_entrainement").fetchone()[0]
        if nb_profils == 0:
            conn.execute(
                """
                INSERT INTO profils_entrainement (
                    est_actif, nom_profil, nom_competition, date_competition, format_epreuve,
                    objectif_principal, objectif_chrono, nb_natation, nb_velo, nb_course, nb_renfo,
                    volume_hebdo_cible_h, duree_max_sortie_longue_velo, distance_max_sortie_longue_cap,
                    jours_fixes, jours_repos, regles_agencement, materiel_disponible,
                    consignes_specifiques, date_creation, date_maj
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    1,
                    "Mon profil",
                    "",
                    "",
                    FORMAT_TRI_MI_DISTANCE,
                    "",
                    "",
                    2,
                    2,
                    3,
                    1,
                    8.5,
                    180,
                    18.0,
                    json.dumps({"natation": ["Lundi", "Jeudi"]}, ensure_ascii=False),
                    json.dumps(["Vendredi"], ensure_ascii=False),
                    json.dumps(
                        [
                            "separer_sorties_longues_weekend",
                            "pas_intense_veille_sortie_longue",
                            "cap_en_kilometres",
                            "z2_strict_endurance",
                        ],
                        ensure_ascii=False,
                    ),
                    "Piscine 25 m, home-trainer / vélo route",
                    "",
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                ),
            )

        colonnes_existantes = {
            row[1] for row in conn.execute("PRAGMA table_info(activites)").fetchall()
        }
        nouvelles_colonnes = {
            "nom_seance": "TEXT",
            "te_anaerobie": "REAL",
            "training_load": "REAL",
            "tss": "REAL",
            "np_watts": "INTEGER",
            "variability_index": "REAL",
            "denivele_pos": "INTEGER",
            "swolf": "INTEGER",
            "dynamiques_json": "TEXT",
            "laps_json": "TEXT",
            "zones_fc_json": "TEXT",
            "courbe_json": "TEXT",
            # Origine des données : NULL (Garmin, saisie), coros_fit (fichier FIT complet), coros_resume (à enrichir)
            "source_donnees": "TEXT",
        }
        for col, col_type in nouvelles_colonnes.items():
            if col not in colonnes_existantes:
                conn.execute(f"ALTER TABLE activites ADD COLUMN {col} {col_type}")

        cols_ign = {
            row[1] for row in conn.execute("PRAGMA table_info(activites_ignorees)").fetchall()
        }
        for col, col_type in {
            "date_act": "TEXT",
            "sport": "TEXT",
            "distance_km": "REAL",
            "duree_min": "REAL",
        }.items():
            if col not in cols_ign:
                conn.execute(f"ALTER TABLE activites_ignorees ADD COLUMN {col} {col_type}")

        cols_macro = {
            row[1] for row in conn.execute("PRAGMA table_info(planning_macro_hebdo)").fetchall()
        }
        if "min_muscu" not in cols_macro:
            conn.execute("ALTER TABLE planning_macro_hebdo ADD COLUMN min_muscu INTEGER DEFAULT 0")
        if "volume_endurance_initial_min" not in cols_macro:
            # Volume d'endurance (natation + vélo + course) du plan importé, figé : le coach hebdo réécrit
            # volume_total_min à chaque génération, ce volume d'origine sert d'enveloppe au garde-fou
            conn.execute("ALTER TABLE planning_macro_hebdo ADD COLUMN volume_endurance_initial_min INTEGER DEFAULT 0")
            conn.execute(
                "UPDATE planning_macro_hebdo SET volume_endurance_initial_min = "
                "MAX(0, COALESCE(volume_total_min, 0) - COALESCE(min_muscu, 0))"
            )

        cols_macro_seances = {
            row[1] for row in conn.execute("PRAGMA table_info(planning_macro_seances)").fetchall()
        }
        for col, col_type in {
            "rpe_reel": "TEXT", "notes": "TEXT", "activity_id_lie": "TEXT", "moment": "TEXT",
        }.items():
            if col not in cols_macro_seances:
                conn.execute(f"ALTER TABLE planning_macro_seances ADD COLUMN {col} {col_type}")

        cols_generation = {
            row[1] for row in conn.execute("PRAGMA table_info(macro_generation_en_cours)").fetchall()
        }
        if "reference_depart_json" not in cols_generation:
            # Repère de départ avec lequel S01 a été demandée, réutilisé tel quel par une reprise
            conn.execute("ALTER TABLE macro_generation_en_cours ADD COLUMN reference_depart_json TEXT")
        if "strategie_blocs_json" not in cols_generation:
            # Thèmes des blocs choisis pour cette génération, gardés tels quels par une reprise
            conn.execute("ALTER TABLE macro_generation_en_cours ADD COLUMN strategie_blocs_json TEXT")

        # Thème de chaque bloc du macro-planning importé (services/strategie_blocs.py) ; vide pour un Excel importé
        conn.execute("""
            CREATE TABLE IF NOT EXISTS strategie_blocs (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                date_maj TEXT,
                contenu_json TEXT NOT NULL
            )
        """)

        # Historique des semaines planifiées remplacées par un nouvel import (suivi du cycle 3:1)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS planning_macro_archive (
                date_debut TEXT PRIMARY KEY,
                semaine_code TEXT NOT NULL,
                date_fin TEXT NOT NULL,
                phase TEXT,
                est_assimilation INTEGER DEFAULT 0,
                volume_total_min INTEGER DEFAULT 0,
                min_natation INTEGER DEFAULT 0,
                min_velo INTEGER DEFAULT 0,
                min_cap INTEGER DEFAULT 0,
                min_muscu INTEGER DEFAULT 0,
                nb_seances INTEGER DEFAULT 0,
                fichier_source TEXT,
                date_archivage TEXT
            )
        """)

        cols_profil = {
            row[1] for row in conn.execute("PRAGMA table_info(profil_athlete)").fetchall()
        }
        if "z2_auto" not in cols_profil:
            conn.execute("ALTER TABLE profil_athlete ADD COLUMN z2_auto INTEGER DEFAULT 0")
        # Seuils calculés d'après les séances de la montre (services/seuils_auto.py), cochés un par un par l'athlète
        for colonne in ("seuil_cap_auto", "ftp_auto", "css_auto"):
            if colonne not in cols_profil:
                conn.execute(f"ALTER TABLE profil_athlete ADD COLUMN {colonne} INTEGER DEFAULT 0")
        # Marque de la montre synchronisée (garmin ou coros)
        if "marque_montre" not in cols_profil:
            conn.execute("ALTER TABLE profil_athlete ADD COLUMN marque_montre TEXT DEFAULT 'garmin'")
        # Guide de démarrage (IA du coach, montre, objectif, seuils) : une base existante le reçoit terminé (athlète
        # déjà installé) ; seule une base neuve l'affiche, au premier lancement
        if "accueil_termine" not in cols_profil:
            conn.execute("ALTER TABLE profil_athlete ADD COLUMN accueil_termine INTEGER DEFAULT 1")
        # Avis de l'athlète sur ses forces et faiblesses : {"course.vma": "fort"} (services/profil_performance.py)
        if "forces_faiblesses" not in cols_profil:
            conn.execute("ALTER TABLE profil_athlete ADD COLUMN forces_faiblesses TEXT NOT NULL DEFAULT '{}'")
        if base_neuve:
            conn.execute("UPDATE profil_athlete SET accueil_termine = 0 WHERE id = 1")

        cols_profils_ent = {
            row[1] for row in conn.execute("PRAGMA table_info(profils_entrainement)").fetchall()
        }
        nouvelles_cols_profils = {
            "quotas_ia_auto": "INTEGER NOT NULL DEFAULT 0",
            "quotas_ia_auto_natation": "INTEGER NOT NULL DEFAULT 0",
            "quotas_ia_auto_velo": "INTEGER NOT NULL DEFAULT 0",
            "quotas_ia_auto_course": "INTEGER NOT NULL DEFAULT 0",
            "quotas_ia_auto_renfo": "INTEGER NOT NULL DEFAULT 0",
            "sortie_longue_ia_auto": "INTEGER NOT NULL DEFAULT 0",
            "sortie_longue_ia_auto_velo": "INTEGER NOT NULL DEFAULT 0",
            "sortie_longue_ia_auto_course": "INTEGER NOT NULL DEFAULT 0",
            "objectifs_intermediaires": "TEXT NOT NULL DEFAULT '[]'",
            "montee_volume": "TEXT NOT NULL DEFAULT 'reguliere'",
            # Moment de la journée (matin, midi, soir) des jours fixes : {"natation": {"Lundi": "matin"}}
            "moments_fixes": "TEXT NOT NULL DEFAULT '{}'",
        }
        for col, col_def in nouvelles_cols_profils.items():
            if col not in cols_profils_ent:
                conn.execute(f"ALTER TABLE profils_entrainement ADD COLUMN {col} {col_def}")

        # Anciens libellés des formats standard (nom de marque) remplacés par les libellés neutres
        conn.executemany(
            "UPDATE profils_entrainement SET format_epreuve = ? WHERE format_epreuve = ?",
            [(nouveau, ancien) for ancien, nouveau in ANCIENS_LIBELLES.items()],
        )

        # Migration douce des anciens réglages globaux vers les réglages par discipline
        conn.execute(
            """
            UPDATE profils_entrainement
            SET quotas_ia_auto_natation = 1,
                quotas_ia_auto_velo = 1,
                quotas_ia_auto_course = 1,
                quotas_ia_auto_renfo = 1
            WHERE COALESCE(quotas_ia_auto, 0) = 1
              AND COALESCE(quotas_ia_auto_natation, 0) = 0
              AND COALESCE(quotas_ia_auto_velo, 0) = 0
              AND COALESCE(quotas_ia_auto_course, 0) = 0
              AND COALESCE(quotas_ia_auto_renfo, 0) = 0
            """
        )
        conn.execute(
            """
            UPDATE profils_entrainement
            SET sortie_longue_ia_auto_velo = 1,
                sortie_longue_ia_auto_course = 1
            WHERE COALESCE(sortie_longue_ia_auto, 0) = 1
              AND COALESCE(sortie_longue_ia_auto_velo, 0) = 0
              AND COALESCE(sortie_longue_ia_auto_course, 0) = 0
            """
        )