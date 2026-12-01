import json
import sqlite3
import statistics
from datetime import date, datetime, timedelta
from config import DB_PATH

JOURS_SEMAINE_ORDRE = [
    "Lundi",
    "Mardi",
    "Mercredi",
    "Jeudi",
    "Vendredi",
    "Samedi",
    "Dimanche",
]


def get_connection() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH)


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


def init_db() -> None:
    """Initialise les tables SQLite et migre les colonnes avancées sans effacer l'historique."""
    with get_connection() as conn:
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
        conn.execute("""
            CREATE TABLE IF NOT EXISTS profils_entrainement (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                est_actif INTEGER NOT NULL DEFAULT 0,
                nom_profil TEXT NOT NULL,
                nom_competition TEXT NOT NULL DEFAULT '',
                date_competition TEXT NOT NULL DEFAULT '',
                format_epreuve TEXT NOT NULL DEFAULT 'Ironman (3,8 / 180 / 42,2 km)',
                objectif_principal TEXT NOT NULL DEFAULT '',
                objectif_chrono TEXT NOT NULL DEFAULT '',
                nb_natation INTEGER NOT NULL DEFAULT 2,
                nb_velo INTEGER NOT NULL DEFAULT 3,
                nb_course INTEGER NOT NULL DEFAULT 3,
                nb_renfo INTEGER NOT NULL DEFAULT 1,
                quotas_ia_auto INTEGER NOT NULL DEFAULT 0,
                volume_hebdo_cible_h REAL NOT NULL DEFAULT 10.5,
                duree_max_sortie_longue_velo INTEGER NOT NULL DEFAULT 240,
                distance_max_sortie_longue_cap REAL NOT NULL DEFAULT 24.0,
                sortie_longue_ia_auto INTEGER NOT NULL DEFAULT 0,
                jours_fixes TEXT NOT NULL DEFAULT '{}',
                jours_repos TEXT NOT NULL DEFAULT '[]',
                regles_agencement TEXT NOT NULL DEFAULT '[]',
                materiel_disponible TEXT NOT NULL DEFAULT '',
                consignes_specifiques TEXT NOT NULL DEFAULT '',
                date_creation TEXT,
                date_maj TEXT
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
                focus_nutrition TEXT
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
        conn.execute(
            """
            INSERT OR IGNORE INTO profil_athlete
                (id, poids_kg, ftp_velo_w, allure_seuil_cap_sec, css_natation_sec, plafond_z2_bpm, date_maj)
            VALUES (1, 75.0, 240, 285, 105, 149, ?)
            """,
            (datetime.now().strftime("%Y-%m-%d %H:%M"),),
        )

        # Initialisation d'un profil d'entraînement actif par défaut si la table est vide
        nb_profils = conn.execute("SELECT COUNT(*) FROM profils_entrainement").fetchone()[0]
        if nb_profils == 0:
            maintenant = datetime.now().strftime("%Y-%m-%d %H:%M")
            conn.execute(
                """
                INSERT INTO profils_entrainement (
                    est_actif, nom_profil, nom_competition, date_competition, format_epreuve,
                    objectif_principal, objectif_chrono, nb_natation, nb_velo, nb_course, nb_renfo,
                    volume_hebdo_cible_h, duree_max_sortie_longue_velo, distance_max_sortie_longue_cap,
                    jours_fixes, jours_repos, regles_agencement, materiel_disponible,
                    consignes_specifiques, date_creation, date_maj
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    1,
                    "Prépa Ironman Mai 2027",
                    "Ironman 2027",
                    "2027-05-08",
                    "Ironman (3,8 / 180 / 42,2 km)",
                    "Finisher solide avec gestion cardiaque Z2 stricte",
                    "Sub 12h00",
                    2,
                    3,
                    3,
                    1,
                    10.5,
                    240,
                    24.0,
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
                    "Piscine 25 m, vélo indoor Body Bike en semaine (capteur puissance/cadence), route uniquement le week-end",
                    "Maintenir l'endurance fondamentale strictement sous le plafond cardiaque Z2. Tester l'apport glucidique (60-80 g/h) et électrolytes sur les sorties longues.",
                    maintenant,
                    maintenant,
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

        cols_macro_seances = {
            row[1] for row in conn.execute("PRAGMA table_info(planning_macro_seances)").fetchall()
        }
        for col, col_type in {"rpe_reel": "TEXT", "notes": "TEXT"}.items():
            if col not in cols_macro_seances:
                conn.execute(f"ALTER TABLE planning_macro_seances ADD COLUMN {col} {col_type}")

        cols_profil = {
            row[1] for row in conn.execute("PRAGMA table_info(profil_athlete)").fetchall()
        }
        if "z2_auto" not in cols_profil:
            conn.execute("ALTER TABLE profil_athlete ADD COLUMN z2_auto INTEGER DEFAULT 0")

        cols_profils_ent = {
            row[1] for row in conn.execute("PRAGMA table_info(profils_entrainement)").fetchall()
        }
        if "quotas_ia_auto" not in cols_profils_ent:
            conn.execute(
                "ALTER TABLE profils_entrainement ADD COLUMN quotas_ia_auto INTEGER NOT NULL DEFAULT 0"
            )
        if "sortie_longue_ia_auto" not in cols_profils_ent:
            conn.execute(
                "ALTER TABLE profils_entrainement ADD COLUMN sortie_longue_ia_auto INTEGER NOT NULL DEFAULT 0"
            )


# ==============================================================================
# GESTION MULTI-PROFILS D'ENTRAÎNEMENT & OBJECTIFS (profils_entrainement)
# ==============================================================================

def _serialiser_profil_entrainement(row: tuple) -> dict:
    """Transforme une ligne SQLite de profils_entrainement en dictionnaire complet."""
    date_comp = row[4] or ""
    echeance = calculer_echeance_et_phase(date_comp)
    return {
        "id": int(row[0]),
        "est_actif": bool(row[1]),
        "nom_profil": row[2] or "",
        "nom_competition": row[3] or "",
        "date_competition": date_comp,
        "format_epreuve": row[5] or "Ironman (3,8 / 180 / 42,2 km)",
        "objectif_principal": row[6] or "",
        "objectif_chrono": row[7] or "",
        "nb_natation": int(row[8] if row[8] is not None else 2),
        "nb_velo": int(row[9] if row[9] is not None else 3),
        "nb_course": int(row[10] if row[10] is not None else 3),
        "nb_renfo": int(row[11] if row[11] is not None else 1),
        "quotas_ia_auto": bool(row[12]) if row[12] is not None else False,
        "volume_hebdo_cible_h": round(float(row[13] if row[13] is not None else 10.5), 1),
        "duree_max_sortie_longue_velo": int(row[14] if row[14] is not None else 240),
        "distance_max_sortie_longue_cap": round(float(row[15] if row[15] is not None else 24.0), 1),
        "sortie_longue_ia_auto": bool(row[16]) if row[16] is not None else False,
        "jours_fixes": _normaliser_jours_fixes(row[17]),
        "jours_repos": _normaliser_liste_jours(row[18]),
        "regles_agencement": _normaliser_regles_agencement(row[19]),
        "materiel_disponible": row[20] or "",
        "consignes_specifiques": row[21] or "",
        "date_creation": row[22] or "",
        "date_maj": row[23] or "",
        "echeance": echeance,
    }


def _normaliser_payload_profil_entrainement(data: dict) -> dict:
    """Valide et normalise les données entrantes d'un profil d'entraînement."""
    nom_profil = str(data.get("nom_profil") or "").strip()
    if not nom_profil:
        raise ValueError("Le nom du profil d'entraînement est obligatoire.")

    nom_competition = str(data.get("nom_competition") or "").strip()
    date_competition = str(data.get("date_competition") or "").strip()[:10]
    if date_competition:
        try:
            datetime.strptime(date_competition, "%Y-%m-%d")
        except ValueError:
            raise ValueError("La date de compétition doit être au format AAAA-MM-JJ.")

    format_epreuve = str(data.get("format_epreuve") or "Ironman (3,8 / 180 / 42,2 km)").strip()
    objectif_principal = str(data.get("objectif_principal") or "").strip()
    objectif_chrono = str(data.get("objectif_chrono") or "").strip()

    nb_natation = int(data.get("nb_natation") if data.get("nb_natation") is not None else 0)
    nb_velo = int(data.get("nb_velo") if data.get("nb_velo") is not None else 0)
    nb_course = int(data.get("nb_course") if data.get("nb_course") is not None else 0)
    nb_renfo = int(data.get("nb_renfo") if data.get("nb_renfo") is not None else 0)
    quotas_ia_auto = 1 if data.get("quotas_ia_auto") else 0

    for lbl, val in (
        ("natation", nb_natation),
        ("vélo", nb_velo),
        ("course à pied", nb_course),
        ("renforcement", nb_renfo),
    ):
        if val < 0 or val > 14:
            raise ValueError(f"Le quota hebdomadaire ({lbl}) doit être compris entre 0 et 14.")

    volume_hebdo_cible_h = round(float(data.get("volume_hebdo_cible_h") or 0.0), 1)
    if volume_hebdo_cible_h < 0.5 or volume_hebdo_cible_h > 45.0:
        raise ValueError("Le volume hebdomadaire cible doit être compris entre 0,5 h et 45,0 h.")

    duree_max_velo = int(data.get("duree_max_sortie_longue_velo") or 0)
    if duree_max_velo < 0 or duree_max_velo > 720:
        raise ValueError("La durée max de sortie longue vélo doit être comprise entre 0 et 720 min.")

    dist_max_cap = round(float(data.get("distance_max_sortie_longue_cap") or 0.0), 1)
    if dist_max_cap < 0.0 or dist_max_cap > 100.0:
        raise ValueError("La distance max de sortie longue CAP doit être comprise entre 0 et 100 km.")

    sortie_longue_ia_auto = 1 if data.get("sortie_longue_ia_auto") else 0

    jours_fixes = _normaliser_jours_fixes(data.get("jours_fixes"))
    jours_repos = _normaliser_liste_jours(data.get("jours_repos"))
    regles_agencement = _normaliser_regles_agencement(data.get("regles_agencement"))
    materiel_disponible = str(data.get("materiel_disponible") or "").strip()
    consignes_specifiques = str(data.get("consignes_specifiques") or "").strip()

    return {
        "nom_profil": nom_profil,
        "nom_competition": nom_competition,
        "date_competition": date_competition,
        "format_epreuve": format_epreuve,
        "objectif_principal": objectif_principal,
        "objectif_chrono": objectif_chrono,
        "nb_natation": nb_natation,
        "nb_velo": nb_velo,
        "nb_course": nb_course,
        "nb_renfo": nb_renfo,
        "quotas_ia_auto": quotas_ia_auto,
        "volume_hebdo_cible_h": volume_hebdo_cible_h,
        "duree_max_sortie_longue_velo": duree_max_velo,
        "distance_max_sortie_longue_cap": dist_max_cap,
        "sortie_longue_ia_auto": sortie_longue_ia_auto,
        "jours_fixes": jours_fixes,
        "jours_repos": jours_repos,
        "regles_agencement": regles_agencement,
        "materiel_disponible": materiel_disponible,
        "consignes_specifiques": consignes_specifiques,
    }


_COLS_PROFIL_ENTRAINEMENT = """
    id, est_actif, nom_profil, nom_competition, date_competition, format_epreuve,
    objectif_principal, objectif_chrono, nb_natation, nb_velo, nb_course, nb_renfo,
    COALESCE(quotas_ia_auto, 0), volume_hebdo_cible_h, duree_max_sortie_longue_velo,
    distance_max_sortie_longue_cap, COALESCE(sortie_longue_ia_auto, 0),
    jours_fixes, jours_repos, regles_agencement, materiel_disponible,
    consignes_specifiques, date_creation, date_maj
"""


def lister_profils_entrainement(conn: sqlite3.Connection) -> list[dict]:
    """Retourne la liste de tous les profils d'entraînement (actif en premier)."""
    rows = conn.execute(
        f"SELECT {_COLS_PROFIL_ENTRAINEMENT} FROM profils_entrainement ORDER BY est_actif DESC, id ASC"
    ).fetchall()
    return [_serialiser_profil_entrainement(r) for r in rows]


def get_profil_entrainement_par_id(conn: sqlite3.Connection, profil_id: int) -> dict | None:
    """Retourne un profil d'entraînement spécifique par son identifiant."""
    row = conn.execute(
        f"SELECT {_COLS_PROFIL_ENTRAINEMENT} FROM profils_entrainement WHERE id = ?",
        (profil_id,),
    ).fetchone()
    return _serialiser_profil_entrainement(row) if row else None


def get_profil_entrainement_actif(conn: sqlite3.Connection) -> dict:
    """Retourne le profil d'entraînement actif (et en active un par défaut si nécessaire)."""
    row = conn.execute(
        f"SELECT {_COLS_PROFIL_ENTRAINEMENT} FROM profils_entrainement WHERE est_actif = 1 ORDER BY id ASC LIMIT 1"
    ).fetchone()
    if row:
        return _serialiser_profil_entrainement(row)

    premier = conn.execute(
        f"SELECT {_COLS_PROFIL_ENTRAINEMENT} FROM profils_entrainement ORDER BY id ASC LIMIT 1"
    ).fetchone()
    if premier:
        conn.execute("UPDATE profils_entrainement SET est_actif = 1 WHERE id = ?", (premier[0],))
        return get_profil_entrainement_par_id(conn, int(premier[0]))  # type: ignore[return-value]

    init_db()
    row_after = conn.execute(
        f"SELECT {_COLS_PROFIL_ENTRAINEMENT} FROM profils_entrainement WHERE est_actif = 1 LIMIT 1"
    ).fetchone()
    return _serialiser_profil_entrainement(row_after)  # type: ignore[arg-type]


def creer_profil_entrainement(
    conn: sqlite3.Connection, data: dict, activer: bool = True
) -> dict:
    """Crée un nouveau profil d'entraînement et l'active optionnellement."""
    clean = _normaliser_payload_profil_entrainement(data)
    maintenant = datetime.now().strftime("%Y-%m-%d %H:%M")

    nb_existants = conn.execute("SELECT COUNT(*) FROM profils_entrainement").fetchone()[0]
    doit_activer = 1 if (activer or nb_existants == 0) else 0
    if doit_activer:
        conn.execute("UPDATE profils_entrainement SET est_actif = 0")

    cur = conn.execute(
        """
        INSERT INTO profils_entrainement (
            est_actif, nom_profil, nom_competition, date_competition, format_epreuve,
            objectif_principal, objectif_chrono, nb_natation, nb_velo, nb_course, nb_renfo,
            quotas_ia_auto, volume_hebdo_cible_h, duree_max_sortie_longue_velo,
            distance_max_sortie_longue_cap, sortie_longue_ia_auto,
            jours_fixes, jours_repos, regles_agencement, materiel_disponible,
            consignes_specifiques, date_creation, date_maj
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            doit_activer,
            clean["nom_profil"],
            clean["nom_competition"],
            clean["date_competition"],
            clean["format_epreuve"],
            clean["objectif_principal"],
            clean["objectif_chrono"],
            clean["nb_natation"],
            clean["nb_velo"],
            clean["nb_course"],
            clean["nb_renfo"],
            clean["quotas_ia_auto"],
            clean["volume_hebdo_cible_h"],
            clean["duree_max_sortie_longue_velo"],
            clean["distance_max_sortie_longue_cap"],
            clean["sortie_longue_ia_auto"],
            json.dumps(clean["jours_fixes"], ensure_ascii=False),
            json.dumps(clean["jours_repos"], ensure_ascii=False),
            json.dumps(clean["regles_agencement"], ensure_ascii=False),
            clean["materiel_disponible"],
            clean["consignes_specifiques"],
            maintenant,
            maintenant,
        ),
    )
    return get_profil_entrainement_par_id(conn, int(cur.lastrowid))  # type: ignore[return-value]


def modifier_profil_entrainement(
    conn: sqlite3.Connection, profil_id: int, data: dict
) -> dict | None:
    """Met à jour un profil d'entraînement existant."""
    existant = get_profil_entrainement_par_id(conn, profil_id)
    if not existant:
        return None

    clean = _normaliser_payload_profil_entrainement(data)
    maintenant = datetime.now().strftime("%Y-%m-%d %H:%M")

    if data.get("est_actif") is True:
        conn.execute("UPDATE profils_entrainement SET est_actif = 0")
        est_actif_val = 1
    else:
        est_actif_val = 1 if existant["est_actif"] else 0

    conn.execute(
        """
        UPDATE profils_entrainement SET
            est_actif = ?,
            nom_profil = ?,
            nom_competition = ?,
            date_competition = ?,
            format_epreuve = ?,
            objectif_principal = ?,
            objectif_chrono = ?,
            nb_natation = ?,
            nb_velo = ?,
            nb_course = ?,
            nb_renfo = ?,
            quotas_ia_auto = ?,
            volume_hebdo_cible_h = ?,
            duree_max_sortie_longue_velo = ?,
            distance_max_sortie_longue_cap = ?,
            sortie_longue_ia_auto = ?,
            jours_fixes = ?,
            jours_repos = ?,
            regles_agencement = ?,
            materiel_disponible = ?,
            consignes_specifiques = ?,
            date_maj = ?
        WHERE id = ?
        """,
        (
            est_actif_val,
            clean["nom_profil"],
            clean["nom_competition"],
            clean["date_competition"],
            clean["format_epreuve"],
            clean["objectif_principal"],
            clean["objectif_chrono"],
            clean["nb_natation"],
            clean["nb_velo"],
            clean["nb_course"],
            clean["nb_renfo"],
            clean["quotas_ia_auto"],
            clean["volume_hebdo_cible_h"],
            clean["duree_max_sortie_longue_velo"],
            clean["distance_max_sortie_longue_cap"],
            clean["sortie_longue_ia_auto"],
            json.dumps(clean["jours_fixes"], ensure_ascii=False),
            json.dumps(clean["jours_repos"], ensure_ascii=False),
            json.dumps(clean["regles_agencement"], ensure_ascii=False),
            clean["materiel_disponible"],
            clean["consignes_specifiques"],
            maintenant,
            profil_id,
        ),
    )
    return get_profil_entrainement_par_id(conn, profil_id)


def activer_profil_entrainement(conn: sqlite3.Connection, profil_id: int) -> dict | None:
    """Active un profil d'entraînement (est_actif = 1) et désactive tous les autres."""
    cible = get_profil_entrainement_par_id(conn, profil_id)
    if not cible:
        return None
    maintenant = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn.execute("UPDATE profils_entrainement SET est_actif = 0")
    conn.execute(
        "UPDATE profils_entrainement SET est_actif = 1, date_maj = ? WHERE id = ?",
        (maintenant, profil_id),
    )
    return get_profil_entrainement_par_id(conn, profil_id)


def supprimer_profil_entrainement(conn: sqlite3.Connection, profil_id: int) -> bool:
    """Supprime un profil d'entraînement en garantissant qu'au moins un profil reste actif."""
    cible = get_profil_entrainement_par_id(conn, profil_id)
    if not cible:
        return False

    nb_total = conn.execute("SELECT COUNT(*) FROM profils_entrainement").fetchone()[0]
    if nb_total <= 1:
        raise ValueError("Impossible de supprimer le dernier profil d'entraînement.")

    etait_actif = cible["est_actif"]
    conn.execute("DELETE FROM profils_entrainement WHERE id = ?", (profil_id,))

    if etait_actif:
        suivant = conn.execute(
            "SELECT id FROM profils_entrainement ORDER BY id ASC LIMIT 1"
        ).fetchone()
        if suivant:
            conn.execute("UPDATE profils_entrainement SET est_actif = 1 WHERE id = ?", (suivant[0],))

    return True


def calculer_zones_physiologiques(
    poids_kg: float,
    ftp_velo_w: int,
    allure_seuil_cap_sec: int,
    css_natation_sec: int,
    plafond_z2_bpm: int,
) -> dict:
    """Calcule de manière déterministe les zones d'entraînement à partir des seuils de l'athlète."""
    w_par_kg = round(ftp_velo_w / poids_kg, 2) if poids_kg > 0 else 0.0

    zones_velo = {
        "Z1_recuperation": f"< {round(ftp_velo_w * 0.55)} W (< 55% FTP)",
        "Z2_endurance": f"{round(ftp_velo_w * 0.56)}–{round(ftp_velo_w * 0.75)} W (56–75% FTP)",
        "Z3_tempo_ironman": f"{round(ftp_velo_w * 0.76)}–{round(ftp_velo_w * 0.90)} W (76–90% FTP)",
        "Z4_seuil": f"{round(ftp_velo_w * 0.91)}–{round(ftp_velo_w * 1.05)} W (91–105% FTP)",
        "Z5_vo2max": f"{round(ftp_velo_w * 1.06)}–{round(ftp_velo_w * 1.20)} W (106–120% FTP)",
    }

    zones_course = {
        "Z1_recuperation": f"> {sec_to_pace(allure_seuil_cap_sec * 1.29)}/km",
        "Z2_endurance_fondamentale": f"{sec_to_pace(allure_seuil_cap_sec * 1.15)}–{sec_to_pace(allure_seuil_cap_sec * 1.28)}/km",
        "Z3_tempo_marathon": f"{sec_to_pace(allure_seuil_cap_sec * 1.06)}–{sec_to_pace(allure_seuil_cap_sec * 1.14)}/km",
        "Z4_seuil_lactique": f"{sec_to_pace(allure_seuil_cap_sec * 0.98)}–{sec_to_pace(allure_seuil_cap_sec * 1.05)}/km",
        "Z5_vma_vo2max": f"{sec_to_pace(allure_seuil_cap_sec * 0.88)}–{sec_to_pace(allure_seuil_cap_sec * 0.97)}/km",
    }

    zones_natation = {
        "Z1_technique_echauffement": f"> {sec_to_pace(css_natation_sec + 12)}/100m",
        "Z2_endurance_aerobie": f"{sec_to_pace(css_natation_sec + 6)}–{sec_to_pace(css_natation_sec + 12)}/100m",
        "Z3_allure_ironman": f"{sec_to_pace(css_natation_sec + 2)}–{sec_to_pace(css_natation_sec + 5)}/100m",
        "Z4_seuil_css": f"{sec_to_pace(max(1, css_natation_sec - 2))}–{sec_to_pace(css_natation_sec + 1)}/100m",
        "Z5_vitesse": f"< {sec_to_pace(max(1, css_natation_sec - 2))}/100m",
    }

    z2_bas = max(90, plafond_z2_bpm - 19)
    zones_cardio = {
        "Z1_recuperation": f"< {z2_bas} BPM",
        "Z2_endurance_strict": f"{z2_bas}–{plafond_z2_bpm} BPM (Plafond strict ≤ {plafond_z2_bpm} BPM)",
        "Z3_tempo": f"{plafond_z2_bpm + 1}–{plafond_z2_bpm + 12} BPM",
        "Z4_seuil_plus": f"> {plafond_z2_bpm + 12} BPM",
    }

    return {
        "w_par_kg": w_par_kg,
        "zones_velo_watts": zones_velo,
        "zones_course_allure": zones_course,
        "zones_natation_css": zones_natation,
        "zones_cardio_bpm": zones_cardio,
    }


def recalculer_temps_z2_activites(conn: sqlite3.Connection, plafond_z2_bpm: int) -> int:
    """Recalcule temps_z2_min et temps_z3_plus_min uniquement dans ironman.db selon le nouveau plafond Z2."""
    rows = conn.execute(
        "SELECT activity_id, duree_min, bpm_moy, courbe_json FROM activites"
    ).fetchall()

    nb_maj = 0
    for act_id, duree_min, bpm_moy, courbe_json in rows:
        duree = float(duree_min or 0.0)
        bpm = int(bpm_moy or 0)
        courbe = json.loads(courbe_json) if courbe_json else []

        temps_z2 = 0.0
        temps_z3_plus = 0.0
        pts_hr = [p for p in courbe if p.get("hr") and int(p["hr"]) > 40]

        if len(pts_hr) >= 5:
            t_prev = None
            for p in pts_hr:
                t_cur = float(p.get("t") or 0.0)
                dt = 0.0 if t_prev is None else max(0.0, min(2.0, t_cur - t_prev))
                t_prev = t_cur
                if int(p["hr"]) <= plafond_z2_bpm:
                    temps_z2 += dt
                else:
                    temps_z3_plus += dt
            temps_z2 = round(temps_z2, 1)
            temps_z3_plus = round(temps_z3_plus, 1)
        elif duree > 0 and bpm > 0:
            if bpm <= plafond_z2_bpm:
                temps_z2 = round(duree, 1)
            else:
                temps_z3_plus = round(duree, 1)

        conn.execute(
            "UPDATE activites SET temps_z2_min = ?, temps_z3_plus_min = ? WHERE activity_id = ?",
            (temps_z2, temps_z3_plus, act_id),
        )
        nb_maj += 1

    return nb_maj


def calculer_z2_automatique(conn: sqlite3.Connection) -> dict:
    """Calcule automatiquement le plafond Z2 (Karvonen 68 % FCR) à partir des données locales du site."""
    rhr_rows = [
        int(r[0])
        for r in conn.execute(
            """
            SELECT fc_repos FROM etat_physiologique
            WHERE fc_repos IS NOT NULL AND fc_repos BETWEEN 35 AND 72
            ORDER BY date_jour DESC LIMIT 14
            """
        ).fetchall()
    ]
    fc_repos = int(round(statistics.median(rhr_rows))) if rhr_rows else 52

    rows_acts = conn.execute(
        """
        SELECT bpm_max, courbe_json
        FROM activites
        WHERE LOWER(sport) LIKE '%run%'
           OR LOWER(sport) LIKE '%course%'
           OR LOWER(sport) LIKE '%cycl%'
           OR LOWER(sport) LIKE '%bik%'
        """
    ).fetchall()

    p98_candidats = []
    for bpm_max, courbe_json in rows_acts:
        pts = json.loads(courbe_json) if courbe_json else []
        hrs = sorted(int(p["hr"]) for p in pts if p.get("hr") and 50 <= int(p["hr"]) <= 215)
        if len(hrs) >= 15:
            idx_p98 = min(len(hrs) - 1, int(len(hrs) * 0.98))
            p98_candidats.append(hrs[idx_p98])
        elif bpm_max and 140 <= int(bpm_max) <= 215:
            p98_candidats.append(int(bpm_max))

    fc_max = max(p98_candidats) if p98_candidats else 195
    plafond_karvonen = int(round(fc_repos + 0.68 * (fc_max - fc_repos)))
    plafond_final = max(125, min(175, plafond_karvonen))

    return {
        "plafond_z2_bpm": plafond_final,
        "fc_repos_bpm": fc_repos,
        "nb_mesures_fc_repos": len(rhr_rows),
        "fc_max_estimee_bpm": fc_max,
        "detail_calcul": (
            f"Karvonen 68 % FCR (FC repos {fc_repos} BPM, FC max P98 {fc_max} BPM) "
            f"→ {plafond_final} BPM (site uniquement)"
        ),
    }


def get_profil_athlete(conn: sqlite3.Connection) -> dict:
    """Retourne les seuils physiologiques stockés de l'athlète et ses zones calculées."""
    row = conn.execute(
        """
        SELECT poids_kg, ftp_velo_w, allure_seuil_cap_sec, css_natation_sec,
               plafond_z2_bpm, date_maj, COALESCE(z2_auto, 0)
        FROM profil_athlete WHERE id = 1
        """
    ).fetchone()

    if not row:
        poids_kg, ftp_w, seuil_sec, css_sec, z2_bpm, date_maj, z2_auto = (
            75.0,
            240,
            285,
            105,
            149,
            datetime.now().strftime("%Y-%m-%d %H:%M"),
            0,
        )
    else:
        poids_kg = float(row[0] or 75.0)
        ftp_w = int(row[1] or 240)
        seuil_sec = int(row[2] or 285)
        css_sec = int(row[3] or 105)
        z2_bpm = int(row[4] or 149)
        date_maj = row[5] or ""
        z2_auto = int(row[6] or 0)

    zones = calculer_zones_physiologiques(poids_kg, ftp_w, seuil_sec, css_sec, z2_bpm)
    estimation_z2 = calculer_z2_automatique(conn)

    return {
        "poids_kg": round(poids_kg, 1),
        "ftp_velo_w": ftp_w,
        "allure_seuil_cap": sec_to_pace(seuil_sec),
        "allure_seuil_cap_sec": seuil_sec,
        "css_natation": sec_to_pace(css_sec),
        "css_natation_sec": css_sec,
        "plafond_z2_bpm": z2_bpm,
        "z2_auto": bool(z2_auto),
        "estimation_z2_auto": estimation_z2,
        "date_maj": date_maj,
        "zones_calculees": zones,
    }


def sauvegarder_profil_athlete(conn: sqlite3.Connection, data: dict) -> dict:
    """Valide et enregistre les paramètres physiologiques uniquement en base locale du site."""
    poids_kg = round(float(data.get("poids_kg") or 0), 1)
    ftp_velo_w = int(data.get("ftp_velo_w") or 0)
    z2_auto = 1 if data.get("z2_auto") else 0

    if z2_auto:
        plafond_z2_bpm = calculer_z2_automatique(conn)["plafond_z2_bpm"]
    else:
        plafond_z2_bpm = int(data.get("plafond_z2_bpm") or 0)

    if poids_kg < 35 or poids_kg > 200:
        raise ValueError("Le poids doit être compris entre 35 et 200 kg.")
    if ftp_velo_w < 50 or ftp_velo_w > 600:
        raise ValueError("La FTP vélo doit être comprise entre 50 et 600 W.")
    if plafond_z2_bpm < 100 or plafond_z2_bpm > 200:
        raise ValueError("Le plafond cardiaque Z2 doit être compris entre 100 et 200 BPM.")

    allure_seuil_cap_sec = pace_to_sec(str(data.get("allure_seuil_cap") or ""))
    css_natation_sec = pace_to_sec(str(data.get("css_natation") or ""))
    maintenant = datetime.now().strftime("%Y-%m-%d %H:%M")

    conn.execute(
        """
        INSERT INTO profil_athlete
            (id, poids_kg, ftp_velo_w, allure_seuil_cap_sec, css_natation_sec, plafond_z2_bpm, z2_auto, date_maj)
        VALUES (1, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            poids_kg = excluded.poids_kg,
            ftp_velo_w = excluded.ftp_velo_w,
            allure_seuil_cap_sec = excluded.allure_seuil_cap_sec,
            css_natation_sec = excluded.css_natation_sec,
            plafond_z2_bpm = excluded.plafond_z2_bpm,
            z2_auto = excluded.z2_auto,
            date_maj = excluded.date_maj
        """,
        (poids_kg, ftp_velo_w, allure_seuil_cap_sec, css_natation_sec, plafond_z2_bpm, z2_auto, maintenant),
    )
    recalculer_temps_z2_activites(conn, plafond_z2_bpm)
    return get_profil_athlete(conn)


def activite_existe(conn: sqlite3.Connection, act_id: str) -> bool:
    row = conn.execute("SELECT 1 FROM activites WHERE activity_id = ?", (act_id,)).fetchone()
    if row is not None:
        return True
    ignored = conn.execute("SELECT 1 FROM activites_ignorees WHERE activity_id = ?", (act_id,)).fetchone()
    return ignored is not None


def supprimer_activite(conn: sqlite3.Connection, activity_id: str) -> bool:
    """Supprime une séance de la base locale (et la met en corbeille Garmin si applicable)."""
    infos = conn.execute(
        "SELECT date_act, sport, distance_km, duree_min FROM activites WHERE activity_id = ?",
        (activity_id,),
    ).fetchone()
    cur = conn.execute("DELETE FROM activites WHERE activity_id = ?", (activity_id,))
    if not activity_id.startswith("manual_"):
        date_act, sport, dist_km, duree_min = infos if infos else (None, None, None, None)
        conn.execute(
            """
            INSERT OR REPLACE INTO activites_ignorees
                (activity_id, date_suppression, date_act, sport, distance_km, duree_min)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (activity_id, datetime.now().strftime("%Y-%m-%d %H:%M"), date_act, sport, dist_km, duree_min),
        )
    return cur.rowcount > 0


def get_activites_ignorees(conn: sqlite3.Connection) -> list[dict]:
    """Retourne la liste des séances Garmin supprimées disponibles pour restauration."""
    rows = conn.execute(
        """
        SELECT activity_id, date_suppression, date_act, sport, distance_km, duree_min
        FROM activites_ignorees ORDER BY date_suppression DESC
        """
    ).fetchall()
    return [
        {
            "activity_id": r[0],
            "date_suppression": r[1],
            "date_act": r[2],
            "sport": r[3],
            "distance_km": r[4],
            "duree_min": r[5],
        }
        for r in rows
    ]


def restaurer_activite(conn: sqlite3.Connection, activity_id: str) -> tuple[str | None, str | None]:
    """Retire la séance de la liste ignorée et retourne sa date et son sport enregistrés."""
    row = conn.execute(
        "SELECT date_act, sport FROM activites_ignorees WHERE activity_id = ?",
        (activity_id,),
    ).fetchone()
    conn.execute("DELETE FROM activites_ignorees WHERE activity_id = ?", (activity_id,))
    return (row[0], row[1]) if row else (None, None)


def sauvegarder_activite(conn: sqlite3.Connection, act_id: str, d: dict) -> None:
    """Insère ou met à jour une séance complète dans SQLite."""
    conn.execute(
        """
        INSERT INTO activites (
            activity_id, date_act, sport, distance_km, duree_min, bpm_moy, bpm_max,
            temps_z2_min, temps_z3_plus_min, decouplage_pct, puissance_moy, cadence_moy,
            te_aerobie, details_json, nom_seance, te_anaerobie, training_load, tss,
            np_watts, variability_index, denivele_pos, swolf, dynamiques_json,
            laps_json, zones_fc_json, courbe_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(activity_id) DO UPDATE SET
            date_act = excluded.date_act,
            sport = excluded.sport,
            nom_seance = excluded.nom_seance,
            distance_km = excluded.distance_km,
            duree_min = excluded.duree_min,
            bpm_moy = excluded.bpm_moy,
            bpm_max = excluded.bpm_max,
            temps_z2_min = excluded.temps_z2_min,
            temps_z3_plus_min = excluded.temps_z3_plus_min,
            decouplage_pct = excluded.decouplage_pct,
            puissance_moy = excluded.puissance_moy,
            cadence_moy = excluded.cadence_moy,
            te_aerobie = excluded.te_aerobie,
            details_json = excluded.details_json,
            te_anaerobie = excluded.te_anaerobie,
            training_load = excluded.training_load,
            tss = excluded.tss,
            np_watts = excluded.np_watts,
            variability_index = excluded.variability_index,
            denivele_pos = excluded.denivele_pos,
            swolf = excluded.swolf,
            dynamiques_json = excluded.dynamiques_json,
            laps_json = excluded.laps_json,
            zones_fc_json = excluded.zones_fc_json,
            courbe_json = excluded.courbe_json
        """,
        (
            act_id,
            d["date_act"],
            d["sport"],
            d["distance_km"],
            d["duree_min"],
            d["bpm_moy"],
            d["bpm_max"],
            d["temps_z2_min"],
            d["temps_z3_plus_min"],
            d["decouplage_pct"],
            d["puissance_moy"],
            d["cadence_moy"],
            d["te_aerobie"],
            json.dumps(d["dynamiques"], ensure_ascii=False),
            d["nom_seance"],
            d["te_anaerobie"],
            d["training_load"],
            d["tss"],
            d["np_watts"],
            d["variability_index"],
            d["denivele_pos"],
            d["swolf"],
            json.dumps(d["dynamiques"], ensure_ascii=False),
            json.dumps(d["laps"], ensure_ascii=False),
            json.dumps(d["zones_fc"], ensure_ascii=False),
            json.dumps(d["courbe"], ensure_ascii=False),
        ),
    )


def _construire_dict_musculation(data: dict, plafond_z2_bpm: int = 149) -> dict:
    """Construit le dictionnaire normalisé d'une séance de musculation structurée."""
    duree = float(data.get("duree_min") or 45)
    bpm_moy = int(data.get("bpm_moy") or 0)
    bpm_max = int(data.get("bpm_max") or 0)
    rpe = data.get("rpe")
    groupe = (data.get("groupe_musculaire") or "Full Body / Gainage Triathlon").strip()
    nom_seance = f"Musculation – {groupe}"

    exercices_bruts = data.get("exercices") or []
    exercices_propres = []
    total_series = 0
    total_reps = 0
    tonnage_kg = 0.0
    resume_parts = []

    for exo in exercices_bruts:
        nom_exo = (exo.get("nom") or "").strip()
        series_raw = exo.get("series") or []
        if not nom_exo or not series_raw:
            continue

        series_propres = []
        series_txt = []
        for s in series_raw:
            reps = int(s.get("reps") or 0)
            poids = round(float(s.get("poids") or 0), 1)
            if reps <= 0:
                continue
            series_propres.append({"reps": reps, "poids_kg": poids})
            total_series += 1
            total_reps += reps
            tonnage_kg += reps * poids
            poids_str = f"{int(poids) if poids.is_integer() else poids}kg" if poids > 0 else "PDC"
            series_txt.append(f"{reps}×{poids_str}")

        if series_propres:
            exercices_propres.append({"nom": nom_exo, "series": series_propres})
            resume_parts.append(f"{nom_exo} ({', '.join(series_txt)})")

    if bpm_moy > 0:
        temps_z2 = duree if bpm_moy <= plafond_z2_bpm else 0.0
        temps_z3 = 0.0 if bpm_moy <= plafond_z2_bpm else duree
    else:
        temps_z2 = 0.0
        temps_z3 = 0.0

    training_load = round(duree * float(rpe) * 0.15, 1) if rpe else 0.0

    dynamiques = {
        "source": "Saisie manuelle locale (hors Garmin)",
        "groupe_musculaire": groupe,
        "total_series": total_series,
        "total_repetitions": total_reps,
        "tonnage_total_kg": round(tonnage_kg, 1),
        "exercices_liste": exercices_propres,
    }
    if rpe:
        dynamiques["rpe_effort"] = f"{rpe}/10"
    if resume_parts:
        dynamiques["exercices_resume"] = " | ".join(resume_parts)

    return {
        "date_act": data.get("date_act") or datetime.now().strftime("%Y-%m-%d"),
        "sport": "strength_training",
        "nom_seance": nom_seance,
        "distance_km": 0.0,
        "duree_min": duree,
        "bpm_moy": bpm_moy,
        "bpm_max": bpm_max,
        "temps_z2_min": temps_z2,
        "temps_z3_plus_min": temps_z3,
        "decouplage_pct": 0.0,
        "puissance_moy": 0,
        "cadence_moy": 0,
        "te_aerobie": 0.0,
        "te_anaerobie": 0.0,
        "training_load": training_load,
        "tss": 0.0,
        "np_watts": 0,
        "variability_index": 0.0,
        "denivele_pos": 0,
        "swolf": 0,
        "dynamiques": dynamiques,
        "laps": [],
        "zones_fc": [],
        "courbe": [],
    }


def ajouter_seance_musculation(conn: sqlite3.Connection, data: dict) -> str:
    """Enregistre une nouvelle séance de musculation structurée uniquement en local."""
    profil = get_profil_athlete(conn)
    act_id = f"manual_muscu_{int(datetime.now().timestamp() * 1000)}"
    seance_dict = _construire_dict_musculation(data, profil["plafond_z2_bpm"])
    sauvegarder_activite(conn, act_id, seance_dict)
    return act_id


def modifier_seance_musculation(conn: sqlite3.Connection, activity_id: str, data: dict) -> bool:
    """Met à jour une séance de musculation existante dans ironman.db."""
    row = conn.execute(
        "SELECT 1 FROM activites WHERE activity_id = ?",
        (activity_id,),
    ).fetchone()
    if not row:
        return False
    profil = get_profil_athlete(conn)
    seance_dict = _construire_dict_musculation(data, profil["plafond_z2_bpm"])
    sauvegarder_activite(conn, act_id=activity_id, d=seance_dict)
    return True


def sauvegarder_etat_physiologique(
    conn: sqlite3.Connection,
    jour: str,
    hrv_val: int | None,
    rhr_val: int | None,
    sleep_val: int | None,
    readiness_val: int | None,
    bb_val: int | None,
) -> None:
    conn.execute(
        """
        INSERT INTO etat_physiologique (date_jour, hrv_nuit, fc_repos, score_sommeil, training_readiness, body_battery)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(date_jour) DO UPDATE SET
            hrv_nuit = COALESCE(excluded.hrv_nuit, etat_physiologique.hrv_nuit),
            fc_repos = COALESCE(excluded.fc_repos, etat_physiologique.fc_repos),
            score_sommeil = COALESCE(excluded.score_sommeil, etat_physiologique.score_sommeil),
            training_readiness = COALESCE(excluded.training_readiness, etat_physiologique.training_readiness),
            body_battery = COALESCE(excluded.body_battery, etat_physiologique.body_battery)
        """,
        (jour, hrv_val, rhr_val, sleep_val, readiness_val, bb_val),
    )


def get_activites_a_enrichir(conn: sqlite3.Connection, limit: int = 20) -> list[tuple]:
    return conn.execute(
        "SELECT activity_id, date_act, sport FROM activites ORDER BY date_act DESC LIMIT ?",
        (limit,),
    ).fetchall()


def calculer_decouplage_isole(courbe: list[dict], sport: str, plafond_z2_bpm: int = 149) -> dict:
    """
    Calcule de façon déterministe le découplage aérobie (Pw:HR ou Pa:HR) sur le corps
    de séance en excluant les 10 premières minutes d'échauffement (t >= 10 min).
    """
    sport_low = (sport or "").lower()
    est_velo = any(k in sport_low for k in ("cycl", "bik", "ride", "vel"))
    est_course = any(k in sport_low for k in ("run", "course"))

    if not est_velo and not est_course:
        return {
            "disponible": False,
            "raison": "Non applicable à cette discipline",
        }

    if not courbe or len(courbe) < 10:
        return {
            "disponible": False,
            "raison": "Courbe télémétrique absente ou insuffisante",
        }

    points_corps = []
    for p in courbe:
        t_val = p.get("t")
        hr_val = p.get("hr")
        if t_val is None or hr_val is None:
            continue
        try:
            t_min = float(t_val)
            hr = float(hr_val)
        except (TypeError, ValueError):
            continue

        if t_min < 10.0 or hr <= 40:
            continue

        points_corps.append({
            "t": t_min,
            "hr": hr,
            "pwr": float(p.get("pwr") or 0),
            "vit_kmh": float(p.get("vit_kmh") or 0),
        })

    if len(points_corps) < 10:
        return {
            "disponible": False,
            "raison": "Séance trop courte (< 10 min utiles après l'échauffement)",
        }

    t_debut = points_corps[0]["t"]
    t_fin = points_corps[-1]["t"]
    duree_utile = t_fin - t_debut
    if duree_utile < 20.0:
        return {
            "disponible": False,
            "raison": f"Corps de séance de {round(duree_utile, 1)} min (< 20 min requis après les 10' d'échauffement)",
        }

    if est_velo:
        pts_pwr = [p for p in points_corps if p["pwr"] > 0]
        if len(pts_pwr) >= len(points_corps) * 0.5:
            mode_metrique = "Puissance / FC (Pw:HR)"
            unite = "W/bpm"
            extraire_output = lambda p: p["pwr"]
            points_valides = pts_pwr
        else:
            pts_vit = [p for p in points_corps if p["vit_kmh"] > 0]
            if len(pts_vit) < 10:
                return {"disponible": False, "raison": "Données de puissance et vitesse absentes"}
            mode_metrique = "Vitesse / FC (Pa:HR)"
            unite = "(m/min)/bpm"
            extraire_output = lambda p: (p["vit_kmh"] * 1000.0) / 60.0
            points_valides = pts_vit
    else:
        pts_vit = [p for p in points_corps if p["vit_kmh"] > 0]
        if len(pts_vit) < 10:
            return {"disponible": False, "raison": "Données de vitesse absentes"}
        mode_metrique = "Vitesse / FC (Pa:HR)"
        unite = "(m/min)/bpm"
        extraire_output = lambda p: (p["vit_kmh"] * 1000.0) / 60.0
        points_valides = pts_vit

    t_milieu = (points_valides[0]["t"] + points_valides[-1]["t"]) / 2.0
    moitie_1 = [p for p in points_valides if p["t"] <= t_milieu]
    moitie_2 = [p for p in points_valides if p["t"] > t_milieu]

    if len(moitie_1) < 4 or len(moitie_2) < 4:
        return {"disponible": False, "raison": "Échantillonnage insuffisant sur l'une des moitiés"}

    out_m1 = sum(extraire_output(p) for p in moitie_1) / len(moitie_1)
    hr_m1 = sum(p["hr"] for p in moitie_1) / len(moitie_1)

    out_m2 = sum(extraire_output(p) for p in moitie_2) / len(moitie_2)
    hr_m2 = sum(p["hr"] for p in moitie_2) / len(moitie_2)

    if hr_m1 <= 0 or hr_m2 <= 0 or out_m1 <= 0:
        return {"disponible": False, "raison": "Valeurs moyennes nulles"}

    ef_1 = out_m1 / hr_m1
    ef_2 = out_m2 / hr_m2
    decouplage_pct = round(((ef_1 - ef_2) / ef_1) * 100.0, 2)
    derive_bpm = round(hr_m2 - hr_m1, 1)

    if decouplage_pct < 5.0:
        diagnostic = "Excellent (< 5% – Stabilité aérobie confirmée)"
    elif decouplage_pct <= 8.0:
        diagnostic = "Modéré (5–8% – Légère dérive cardiaque)"
    else:
        diagnostic = "Élevé (> 8% – Dérive aérobie marquée)"

    return {
        "disponible": True,
        "metrique": mode_metrique,
        "unite_ef": unite,
        "fenetre_analysee_min": f"{round(t_debut, 1)} à {round(t_fin, 1)} min ({round(duree_utile, 1)} min utiles)",
        "decouplage_isole_pct": decouplage_pct,
        "ef_moitie_1": round(ef_1, 3),
        "ef_moitie_2": round(ef_2, 3),
        "bpm_moy_moitie_1": round(hr_m1, 1),
        "bpm_moy_moitie_2": round(hr_m2, 1),
        "derive_bpm": derive_bpm,
        "plafond_z2_reference_bpm": plafond_z2_bpm,
        "franchissement_plafond_z2": bool(hr_m2 > float(plafond_z2_bpm) and hr_m1 <= float(plafond_z2_bpm)),
        "diagnostic": diagnostic,
    }


def calculer_ef_segments_z2(
    courbe: list[dict],
    sport: str,
    plafond_z2_bpm: int = 149,
    duree_totale_min: float = 0.0,
    dist_totale_km: float = 0.0,
    bpm_moy_global: int = 0,
    pwr_ref_global: int = 0,
) -> dict | None:
    """
    Calcule le Facteur d'Efficacité (EF) sur segments aérobies Z2 stables :
    - Exclut les 10 premières minutes d'échauffement (t < 10 min)
    - Isole les échantillons où 115 <= hr <= plafond_z2_bpm
    - Exige au moins 15 minutes cumulées en Zone 2
    """
    sport_low = (sport or "").lower()
    est_velo = any(k in sport_low for k in ("cycl", "bik", "ride", "vel"))
    est_course = any(k in sport_low for k in ("run", "course"))

    if not est_velo and not est_course:
        return None

    z2_min_bpm = 115
    z2_max_bpm = int(plafond_z2_bpm)

    if courbe and len(courbe) >= 10:
        somme_dt = 0.0
        somme_out_dt = 0.0
        somme_hr_dt = 0.0
        somme_vit_kmh_dt = 0.0

        t_precedent = None
        for p in courbe:
            t_val = p.get("t")
            hr_val = p.get("hr")
            if t_val is None or hr_val is None:
                continue
            try:
                t_min = float(t_val)
                hr = float(hr_val)
            except (TypeError, ValueError):
                continue

            if t_precedent is None:
                dt = 0.0
            else:
                dt = max(0.0, min(2.0, t_min - t_precedent))
            t_precedent = t_min

            if t_min < 10.0 or dt <= 0.0:
                continue
            if hr < z2_min_bpm or hr > z2_max_bpm:
                continue

            if est_velo:
                pwr = float(p.get("pwr") or 0.0)
                if pwr <= 0.0:
                    continue
                somme_dt += dt
                somme_out_dt += pwr * dt
                somme_hr_dt += hr * dt
            else:
                vit_kmh = float(p.get("vit_kmh") or 0.0)
                if vit_kmh <= 3.0 or vit_kmh > 22.0:
                    continue
                vitesse_m_min = (vit_kmh * 1000.0) / 60.0
                somme_dt += dt
                somme_out_dt += vitesse_m_min * dt
                somme_hr_dt += hr * dt
                somme_vit_kmh_dt += vit_kmh * dt

        if somme_dt < 15.0 or somme_hr_dt <= 0.0:
            return None

        out_moy = somme_out_dt / somme_dt
        hr_moy_z2 = somme_hr_dt / somme_dt
        ef_val = round(out_moy / hr_moy_z2, 3)

        resultat = {
            "ef": ef_val,
            "methode": "segments_z2_courbe",
            "duree_z2_retenue_min": round(somme_dt, 1),
            "bpm_moy_z2": round(hr_moy_z2, 1),
            "bpm_moy_global": int(bpm_moy_global or 0),
            "plage_z2_bpm": f"{z2_min_bpm}-{z2_max_bpm}",
        }
        if est_velo:
            resultat["np_w"] = round(out_moy, 1)
            resultat["duree_min"] = round(float(duree_totale_min or somme_dt), 1)
        else:
            resultat["vitesse_kmh"] = round(somme_vit_kmh_dt / somme_dt, 2)
            resultat["distance_km"] = round(float(dist_totale_km or 0.0), 2)
        return resultat

    if z2_min_bpm <= int(bpm_moy_global or 0) <= z2_max_bpm and float(duree_totale_min or 0.0) >= 15.0:
        if est_velo and int(pwr_ref_global or 0) > 0:
            return {
                "ef": round(float(pwr_ref_global) / float(bpm_moy_global), 3),
                "methode": "moyenne_globale_fallback",
                "duree_z2_retenue_min": round(float(duree_totale_min), 1),
                "bpm_moy_z2": float(bpm_moy_global),
                "bpm_moy_global": int(bpm_moy_global),
                "plage_z2_bpm": f"{z2_min_bpm}-{z2_max_bpm}",
                "np_w": int(pwr_ref_global),
                "duree_min": round(float(duree_totale_min), 1),
            }
        if est_course and float(dist_totale_km or 0.0) > 0.0:
            vitesse_m_min = (float(dist_totale_km) * 1000.0) / float(duree_totale_min)
            vitesse_kmh = round(float(dist_totale_km) / (float(duree_totale_min) / 60.0), 2)
            return {
                "ef": round(vitesse_m_min / float(bpm_moy_global), 3),
                "methode": "moyenne_globale_fallback",
                "duree_z2_retenue_min": round(float(duree_totale_min), 1),
                "bpm_moy_z2": float(bpm_moy_global),
                "bpm_moy_global": int(bpm_moy_global),
                "plage_z2_bpm": f"{z2_min_bpm}-{z2_max_bpm}",
                "vitesse_kmh": vitesse_kmh,
                "distance_km": round(float(dist_totale_km), 2),
            }

    return None


def calculer_acwr(conn: sqlite3.Connection) -> dict:
    """Calcule le Ratio Charge Aiguë (7j) / Charge Chronique (moyenne hebdo sur 28j)."""
    aujourd_hui = datetime.now().date()
    debut_28j = aujourd_hui - timedelta(days=27)

    rows = conn.execute(
        """
        SELECT date_act, training_load
        FROM activites
        WHERE date_act >= ?
        """,
        (debut_28j.strftime("%Y-%m-%d"),),
    ).fetchall()

    charge_aigue_7j = 0.0
    charge_totale_28j = 0.0
    blocs_7j = [0.0, 0.0, 0.0, 0.0]

    for date_str, load_val in rows:
        try:
            d_act = datetime.strptime((date_str or "")[:10], "%Y-%m-%d").date()
        except ValueError:
            continue

        if d_act < debut_28j or d_act > aujourd_hui:
            continue

        load = float(load_val or 0.0)
        charge_totale_28j += load

        delta_jours = (aujourd_hui - d_act).days
        if delta_jours <= 6:
            charge_aigue_7j += load
            blocs_7j[3] += load
        elif delta_jours <= 13:
            blocs_7j[2] += load
        elif delta_jours <= 20:
            blocs_7j[1] += load
        else:
            blocs_7j[0] += load

    charge_aigue_7j = round(charge_aigue_7j, 1)
    charge_totale_28j = round(charge_totale_28j, 1)
    charge_chronique_hebdo = round(charge_totale_28j / 4.0, 1)

    if charge_chronique_hebdo <= 0:
        return {
            "disponible": False,
            "acwr": None,
            "charge_aigue_7j": charge_aigue_7j,
            "charge_chronique_hebdo_28j": 0.0,
            "charge_totale_28j": charge_totale_28j,
            "statut": "Données insuffisantes sur 28 jours",
            "niveau_alerte": "neutre",
        }

    acwr = round(charge_aigue_7j / charge_chronique_hebdo, 2)
    if acwr < 0.8:
        statut = "Sous-charge (< 0.80) – Assimilation ou baisse de volume"
        niveau = "info"
    elif acwr <= 1.3:
        statut = "Zone optimale (0.80–1.30) – Progression aérobie maîtrisée"
        niveau = "optimal"
    elif acwr <= 1.5:
        statut = "Vigilance (1.31–1.50) – Charge aiguë élevée"
        niveau = "vigilance"
    else:
        statut = "Alerte surcharge (> 1.50) – Risque élevé de fatigue/blessure"
        niveau = "danger"

    return {
        "disponible": True,
        "acwr": acwr,
        "charge_aigue_7j": charge_aigue_7j,
        "charge_chronique_hebdo_28j": charge_chronique_hebdo,
        "charge_totale_28j": charge_totale_28j,
        "progression_4_blocs_7j": [round(x, 1) for x in blocs_7j],
        "statut": statut,
        "niveau_alerte": niveau,
    }


def get_analyses_macro_8_semaines(conn: sqlite3.Connection) -> dict:
    """Calcule les volumes/charges hebdomadaires sur 8 semaines, l'ACWR (7j/28j) et l'EF sur segments Z2 purs."""
    profil = get_profil_athlete(conn)
    plafond_z2 = profil["plafond_z2_bpm"]

    aujourd_hui = datetime.now().date()
    lundi_courant = aujourd_hui - timedelta(days=aujourd_hui.weekday())
    lundi_debut = lundi_courant - timedelta(days=49)

    semaines_map: dict[str, dict] = {}
    for i in range(8):
        lundi_sem = lundi_debut + timedelta(days=7 * i)
        cle = lundi_sem.strftime("%Y-%m-%d")
        num_sem = lundi_sem.isocalendar()[1]
        semaines_map[cle] = {
            "semaine_debut": cle,
            "label": f"S{num_sem} ({lundi_sem.strftime('%d/%m')})",
            "natation_km": 0.0,
            "velo_km": 0.0,
            "velo_heures": 0.0,
            "course_km": 0.0,
            "muscu_min": 0.0,
            "duree_totale_heures": 0.0,
            "charge_totale": 0.0,
            "nb_seances": 0,
        }

    rows = conn.execute(
        """
        SELECT date_act, nom_seance, sport, distance_km, duree_min,
               bpm_moy, puissance_moy, np_watts, training_load, courbe_json
        FROM activites
        WHERE date_act >= ?
        ORDER BY date_act ASC
        """,
        (lundi_debut.strftime("%Y-%m-%d"),),
    ).fetchall()

    ef_course = []
    ef_velo = []

    for r in rows:
        date_str = (r[0] or "")[:10]
        try:
            d_act = datetime.strptime(date_str, "%Y-%m-%d").date()
        except Exception:
            continue

        lundi_act = d_act - timedelta(days=d_act.weekday())
        cle_sem = lundi_act.strftime("%Y-%m-%d")
        if cle_sem not in semaines_map:
            continue

        nom_seance = r[1] or r[2] or ""
        sport = (r[2] or "").lower()
        dist_km = float(r[3] or 0.0)
        duree_min = float(r[4] or 0.0)
        bpm_moy = int(r[5] or 0)
        pwr_moy = int(r[6] or 0)
        np_w = int(r[7] or 0)
        load = float(r[8] or 0.0)
        courbe_pts = json.loads(r[9]) if r[9] else []

        bucket = semaines_map[cle_sem]
        bucket["nb_seances"] += 1
        bucket["duree_totale_heures"] = round(bucket["duree_totale_heures"] + duree_min / 60.0, 2)
        bucket["charge_totale"] = round(bucket["charge_totale"] + load, 1)

        if "swim" in sport or "nat" in sport:
            bucket["natation_km"] = round(bucket["natation_km"] + dist_km, 2)
        elif "cycl" in sport or "bik" in sport or "ride" in sport or "vel" in sport:
            bucket["velo_km"] = round(bucket["velo_km"] + dist_km, 2)
            bucket["velo_heures"] = round(bucket["velo_heures"] + duree_min / 60.0, 2)
            pwr_ref = np_w if np_w > 0 else pwr_moy
            ef_res = calculer_ef_segments_z2(
                courbe_pts, r[2], plafond_z2, duree_min, dist_km, bpm_moy, pwr_ref
            )
            if ef_res:
                ef_velo.append({
                    "date": date_str,
                    "titre": nom_seance,
                    **ef_res,
                })
        elif "run" in sport or "course" in sport:
            bucket["course_km"] = round(bucket["course_km"] + dist_km, 2)
            ef_res = calculer_ef_segments_z2(
                courbe_pts, r[2], plafond_z2, duree_min, dist_km, bpm_moy, 0
            )
            if ef_res:
                ef_course.append({
                    "date": date_str,
                    "titre": nom_seance,
                    **ef_res,
                })
        elif "strength" in sport or "musc" in sport:
            bucket["muscu_min"] = round(bucket["muscu_min"] + duree_min, 1)

    semaines_liste = list(semaines_map.values())

    def _evolution_pct(serie: list[dict]) -> float | None:
        if len(serie) < 2 or serie[0]["ef"] <= 0:
            return None
        return round(((serie[-1]["ef"] - serie[0]["ef"]) / serie[0]["ef"]) * 100.0, 1)

    return {
        "plafond_z2_bpm": plafond_z2,
        "acwr": calculer_acwr(conn),
        "semaines": semaines_liste,
        "ef_course_z2": ef_course,
        "ef_velo_z2": ef_velo,
        "ef_course_evolution_pct": _evolution_pct(ef_course),
        "ef_velo_evolution_pct": _evolution_pct(ef_velo),
    }


def get_contexte_macro_planning(conn: sqlite3.Connection, reference_date: str | None = None) -> dict:
    """
    Croise l'enveloppe macroscopique Excel avec le réalisé Garmin et l'ACWR.
    Transmet le squelette chiffré (jour, discipline, durée, distance, intensité) pour comparaison
    tout en masquant le détail des exercices afin d'éviter le recopiage brut.
    """
    if not reference_date:
        reference_date = datetime.now().strftime("%Y-%m-%d")

    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()

        nb_semaines = cur.execute("SELECT COUNT(*) AS c FROM planning_macro_hebdo").fetchone()["c"]
        if nb_semaines == 0:
            return {"actif": False}

        meta_row = cur.execute(
            "SELECT fichier, date_import FROM planning_macro_meta WHERE id = 1"
        ).fetchone()
        fichier_source = meta_row["fichier"] if meta_row and meta_row["fichier"] else "Base SQLite (ironman.db)"
        date_import = meta_row["date_import"] if meta_row and meta_row["date_import"] else ""

        semaine_courante = cur.execute(
            """
            SELECT * FROM planning_macro_hebdo
            WHERE date_debut <= ? AND date_fin >= ?
            LIMIT 1
            """,
            (reference_date, reference_date),
        ).fetchone()

        semaines_suivantes = cur.execute(
            """
            SELECT * FROM planning_macro_hebdo
            WHERE date_debut > ?
            ORDER BY date_debut ASC
            LIMIT 3
            """,
            (reference_date,),
        ).fetchall()

        historique_4s = cur.execute(
            """
            SELECT * FROM planning_macro_hebdo
            WHERE date_debut <= ?
            ORDER BY date_debut DESC
            LIMIT 4
            """,
            (reference_date,),
        ).fetchall()

        comparatif_4s = []
        semaines_charge_consecutives = 0
        for s in historique_4s:
            realise = cur.execute(
                """
                SELECT COALESCE(SUM(duree_min), 0) AS min_tot,
                       COUNT(*) AS nb_act
                FROM activites
                WHERE date_act >= ? AND date_act <= ?
                """,
                (s["date_debut"], s["date_fin"]),
            ).fetchone()

            prevu_min = s["volume_total_min"] or 0
            realise_min = int(round(realise["min_tot"] or 0))
            taux = round((realise_min / prevu_min) * 100, 1) if prevu_min > 0 else 100.0

            comparatif_4s.append({
                "semaine": s["semaine_code"],
                "dates": f"{s['date_debut']} au {s['date_fin']}",
                "phase": s["phase"],
                "prevu_min": prevu_min,
                "realise_min": realise_min,
                "taux_realisation_pct": taux,
            })

        for item in comparatif_4s:
            if "assimilation" not in item["phase"].lower() and item["taux_realisation_pct"] >= 75:
                semaines_charge_consecutives += 1
            else:
                break

        jour_semaine = datetime.strptime(reference_date, "%Y-%m-%d").weekday()
        if jour_semaine == 6 and semaines_suivantes:
            semaine_cible = dict(semaines_suivantes[0])
        elif semaine_courante:
            semaine_cible = dict(semaine_courante)
        elif semaines_suivantes:
            semaine_cible = dict(semaines_suivantes[0])
        else:
            derniere = cur.execute(
                "SELECT * FROM planning_macro_hebdo ORDER BY date_debut DESC LIMIT 1"
            ).fetchone()
            semaine_cible = dict(derniere) if derniere else None

        themes_intensite = []
        brick_prevu = False
        seances_reference_excel = []
        if semaine_cible:
            rows = cur.execute(
                """
                SELECT date_seance, jour, discipline, duree_min, distance_cible, intensite, contenu, statut_excel
                FROM planning_macro_seances
                WHERE semaine_code = ?
                ORDER BY date_seance ASC, id ASC
                """,
                (semaine_cible["semaine_code"],),
            ).fetchall()
            for r in rows:
                intens = (r["intensite"] or "").strip()
                if intens and intens not in themes_intensite:
                    themes_intensite.append(intens)
                texte_bloc = f"{r['discipline']} {r['contenu']}".lower()
                if "brick" in texte_bloc or "enchaînement" in texte_bloc or "enchainement" in texte_bloc:
                    brick_prevu = True

                seances_reference_excel.append({
                    "date": r["date_seance"],
                    "jour": r["jour"],
                    "discipline": r["discipline"],
                    "duree_prevue_min": r["duree_min"],
                    "distance_prevue": r["distance_cible"],
                    "intensite_prevue": r["intensite"],
                    "statut": r["statut_excel"] or "À faire",
                })

        directives = []
        if semaine_cible:
            min_muscu = semaine_cible.get("min_muscu") or 0
            muscu_txt = f", Muscu ~{min_muscu} min" if min_muscu > 0 else ""
            if semaine_cible["est_assimilation"]:
                directives.append(
                    f"SEMAINE D'ASSIMILATION PROGRAMMÉE ({semaine_cible['semaine_code']} - {semaine_cible['phase']}) : "
                    f"plafonner le volume autour de {semaine_cible['volume_total_min']} min, "
                    "privilégier l'endurance Z1/Z2 et la technique sans bloc lactique dur."
                )
            elif semaines_charge_consecutives >= 3:
                directives.append(
                    f"ALERTE CYCLE 3:1 : {semaines_charge_consecutives} semaines de charge consécutives réalisées à ≥75 %. "
                    "Réduire le volume cible de 20 à 30 % par rapport à l'enveloppe Excel."
                )
            else:
                directives.append(
                    f"Cibler l'enveloppe de {semaine_cible['semaine_code']} ({semaine_cible['phase']}) : "
                    f"Natation ~{semaine_cible['min_natation']} min, Vélo ~{semaine_cible['min_velo']} min, "
                    f"CAP ~{semaine_cible['min_cap']} min{muscu_txt}. Construire des séances originales et justifier chaque maintien ou écart par rapport à seances_reference_excel."
                )

        return {
            "actif": True,
            "fichier_source": fichier_source,
            "date_import": date_import,
            "semaine_courante": dict(semaine_courante) if semaine_courante else None,
            "semaine_a_planifier": semaine_cible,
            "seances_reference_excel": seances_reference_excel,
            "themes_semaine_excel": themes_intensite,
            "brick_samedi_prevu": brick_prevu,
            "prochaines_semaines": [dict(r) for r in semaines_suivantes],
            "comparatif_4_semaines": list(reversed(comparatif_4s)),
            "semaines_charge_consecutives": semaines_charge_consecutives,
            "directives_arbitrage": directives,
        }
    finally:
        conn.row_factory = None


def get_donnees_semaine_coach(conn: sqlite3.Connection) -> tuple[list[dict], list[dict]]:
    profil = get_profil_athlete(conn)
    plafond_z2 = profil["plafond_z2_bpm"]

    date_limite = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    rows = conn.execute(
        """
        SELECT date_act, nom_seance, sport, distance_km, duree_min, bpm_moy, bpm_max,
               temps_z2_min, temps_z3_plus_min, decouplage_pct, puissance_moy, np_watts,
               variability_index, cadence_moy, te_aerobie, te_anaerobie, training_load,
               tss, denivele_pos, swolf, dynamiques_json, laps_json, zones_fc_json, courbe_json
        FROM activites WHERE date_act >= ? ORDER BY date_act ASC
        """,
        (date_limite,),
    ).fetchall()

    if not rows:
        rows = conn.execute(
            """
            SELECT date_act, nom_seance, sport, distance_km, duree_min, bpm_moy, bpm_max,
                   temps_z2_min, temps_z3_plus_min, decouplage_pct, puissance_moy, np_watts,
                   variability_index, cadence_moy, te_aerobie, te_anaerobie, training_load,
                   tss, denivele_pos, swolf, dynamiques_json, laps_json, zones_fc_json, courbe_json
            FROM activites ORDER BY date_act DESC LIMIT 7
            """
        ).fetchall()
        rows.reverse()

    physio_rows = conn.execute(
        """
        SELECT date_jour, hrv_nuit, fc_repos, score_sommeil, training_readiness, body_battery
        FROM etat_physiologique ORDER BY date_jour DESC LIMIT 7
        """
    ).fetchall()

    donnees_semaine = []
    for r in rows:
        courbe_pts = json.loads(r[23]) if r[23] else []
        decouplage_isole = calculer_decouplage_isole(courbe_pts, r[2], plafond_z2)
        pwr_ref = int(r[11] or 0) if int(r[11] or 0) > 0 else int(r[10] or 0)
        ef_z2 = calculer_ef_segments_z2(
            courbe_pts, r[2], plafond_z2, float(r[4] or 0.0), float(r[3] or 0.0), int(r[5] or 0), pwr_ref
        )
        donnees_semaine.append({
            "date": r[0],
            "titre": r[1],
            "sport": r[2],
            "distance_km": r[3],
            "duree_min": r[4],
            "bpm_moy": r[5],
            "bpm_max": r[6],
            "min_en_zone_2": r[7],
            "min_au_dessus_z2": r[8],
            "decouplage_cardiaque_pct": r[9],
            "decouplage_isole_hors_10min_echauffement": decouplage_isole,
            "ef_segments_z2": ef_z2,
            "puissance_moy_w": r[10],
            "normalized_power_w": r[11],
            "variability_index": r[12],
            "cadence_moy": r[13],
            "te_aerobie": r[14],
            "te_anaerobie": r[15],
            "training_load": r[16],
            "tss": r[17],
            "denivele_pos_m": r[18],
            "swolf": r[19],
            "dynamiques_biomecaniques": json.loads(r[20]) if r[20] else {},
            "tours_splits": json.loads(r[21]) if r[21] else [],
            "zones_fc_garmin": json.loads(r[22]) if r[22] else [],
        })

    recuperation_semaine = [
        {
            "date": p[0],
            "hrv_nuit_ms": p[1],
            "fc_repos_bpm": p[2],
            "score_sommeil": p[3],
            "training_readiness": p[4],
            "body_battery": p[5],
        }
        for p in physio_rows
    ]

    return donnees_semaine, recuperation_semaine


def _resoudre_date_plan(date_gen_str: str, jour_fr: str) -> str:
    """Associe chaque jour d'un plan enregistré à sa date ISO exacte."""
    try:
        date_ref = datetime.strptime(date_gen_str[:10], "%Y-%m-%d").date()
    except Exception:
        date_ref = datetime.now().date()

    lundi = (
        date_ref + timedelta(days=(7 - date_ref.weekday()))
        if date_ref.weekday() >= 5
        else date_ref - timedelta(days=date_ref.weekday())
    )
    jours_map = {
        "lundi": 0,
        "mardi": 1,
        "mercredi": 2,
        "jeudi": 3,
        "vendredi": 4,
        "samedi": 5,
        "dimanche": 6,
    }
    cle = (jour_fr or "").strip().lower()
    for nom, idx in jours_map.items():
        if nom in cle:
            return (lundi + timedelta(days=idx)).strftime("%Y-%m-%d")
    return lundi.strftime("%Y-%m-%d")


def get_historique_plans_coach(conn: sqlite3.Connection, limit: int = 3) -> list[dict]:
    """Récupère les derniers plans proposés pour comparaison et périodisation."""
    rows = conn.execute(
        "SELECT date_generation, contenu_json FROM coach_rapports ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    rows.reverse()

    historique = []
    for date_gen, contenu_str in rows:
        try:
            plan = json.loads(contenu_str)
        except Exception:
            continue

        seances_epurees = []
        for s in plan.get("programme_semaine_suivante", []):
            seances_epurees.append({
                "date_prevue": _resoudre_date_plan(date_gen, s.get("jour", "")),
                "jour": s.get("jour"),
                "discipline": s.get("discipline"),
                "volume": s.get("volume"),
                "intensite": s.get("intensite"),
                "cible_cardio_allure": s.get("cible_cardio_allure"),
                "consignes": s.get("consignes"),
            })

        historique.append({
            "genere_le": date_gen,
            "bilan_precedent": plan.get("bilan_semaine", ""),
            "ajustements_precedents": plan.get("ajustements_cles", []),
            "seances_prevues": seances_epurees,
        })

    return historique


def sauvegarder_rapport_coach(conn: sqlite3.Connection, json_valide: str) -> None:
    conn.execute(
        "INSERT INTO coach_rapports (date_generation, contenu_json) VALUES (?, ?)",
        (datetime.now().strftime("%Y-%m-%d %H:%M"), json_valide),
    )


def get_activite_par_id(conn: sqlite3.Connection, activity_id: str) -> dict | None:
    profil = get_profil_athlete(conn)
    row = conn.execute(
        """
        SELECT activity_id, date_act, nom_seance, sport, distance_km, duree_min,
               bpm_moy, bpm_max, temps_z2_min, temps_z3_plus_min, decouplage_pct,
               puissance_moy, np_watts, variability_index, cadence_moy, te_aerobie,
               te_anaerobie, training_load, tss, denivele_pos, swolf,
               dynamiques_json, laps_json, zones_fc_json, courbe_json
        FROM activites WHERE activity_id = ?
        """,
        (activity_id,),
    ).fetchone()

    if not row:
        return None

    courbe_pts = json.loads(row[24]) if row[24] else []
    decouplage_isole = calculer_decouplage_isole(courbe_pts, row[3], profil["plafond_z2_bpm"])
    pwr_ref = int(row[12] or 0) if int(row[12] or 0) > 0 else int(row[11] or 0)
    ef_z2 = calculer_ef_segments_z2(
        courbe_pts, row[3], profil["plafond_z2_bpm"], float(row[5] or 0.0), float(row[4] or 0.0), int(row[6] or 0), pwr_ref
    )

    return {
        "activity_id": row[0],
        "date": row[1],
        "nom_seance": row[2] or row[3],
        "sport": row[3],
        "distance_km": row[4],
        "duree_min": row[5],
        "bpm_moy": row[6],
        "bpm_max": row[7],
        "temps_z2_min": row[8],
        "temps_z3_plus_min": row[9],
        "decouplage_pct": row[10],
        "decouplage_isole": decouplage_isole,
        "ef_segments_z2": ef_z2,
        "puissance_moy": row[11],
        "np_watts": row[12],
        "variability_index": row[13],
        "cadence_moy": row[14],
        "te_aerobie": row[15],
        "te_anaerobie": row[16],
        "training_load": row[17],
        "tss": row[18],
        "denivele_pos": row[19],
        "swolf": row[20],
        "dynamiques": json.loads(row[21]) if row[21] else {},
        "laps": json.loads(row[22]) if row[22] else [],
        "zones_fc": json.loads(row[23]) if row[23] else [],
        "courbe": courbe_pts,
    }


def get_donnees_dashboard(conn: sqlite3.Connection) -> tuple[list, tuple | None, dict | None]:
    acts = conn.execute(
        """
        SELECT date_act, sport, distance_km, duree_min, bpm_moy, bpm_max,
               temps_z2_min, temps_z3_plus_min, decouplage_pct, puissance_moy,
               cadence_moy, te_aerobie, activity_id, training_load, np_watts, denivele_pos
        FROM activites ORDER BY date_act DESC LIMIT 15
        """
    ).fetchall()

    rapport = conn.execute(
        "SELECT date_generation, contenu_json FROM coach_rapports ORDER BY id DESC LIMIT 1"
    ).fetchone()

    physio_rows = conn.execute(
        """
        SELECT date_jour, hrv_nuit, fc_repos, score_sommeil, training_readiness, body_battery
        FROM etat_physiologique ORDER BY date_jour DESC LIMIT 7
        """
    ).fetchall()

    physio = None
    if physio_rows:
        def dernier_valide(idx: int):
            for r in physio_rows:
                if r[idx] is not None:
                    return r[idx]
            return None

        physio = {
            "date": physio_rows[0][0],
            "hrv_nuit": dernier_valide(1),
            "fc_repos": dernier_valide(2),
            "score_sommeil": dernier_valide(3),
            "training_readiness": dernier_valide(4),
            "body_battery": dernier_valide(5),
        }

    return acts, rapport, physio


def maj_seance_excel(
    conn: sqlite3.Connection,
    seance_id: int,
    statut_excel: str | None = None,
    rpe_reel: str | None = None,
    notes: str | None = None,
) -> bool:
    """Met à jour le statut, le RPE réel ou les notes d'une séance du planning Excel."""
    row = conn.execute(
        "SELECT statut_excel, rpe_reel, notes FROM planning_macro_seances WHERE id = ?",
        (seance_id,),
    ).fetchone()
    if not row:
        return False

    nouveau_statut = statut_excel.strip() if statut_excel is not None else (row[0] or "À faire")
    nouveau_rpe = rpe_reel.strip() if rpe_reel is not None else row[1]
    nouvelles_notes = notes.strip() if notes is not None else row[2]

    conn.execute(
        """
        UPDATE planning_macro_seances
        SET statut_excel = ?, rpe_reel = ?, notes = ?
        WHERE id = ?
        """,
        (nouveau_statut, nouveau_rpe, nouvelles_notes, seance_id),
    )
    return True