"""
Accès à la base pour les séances réalisées : enregistrement (montre ou saisie), séances de musculation,
suppression et restauration, détail d'une séance, séances COROS à enrichir, état physiologique (récupération).
"""
import json
import sqlite3
from datetime import datetime

from core.repo_profils import get_profil_athlete
from core.repositories import delier_seances_activite
from services.metrics_service import calculer_decouplage_isole, calculer_ef_segments_z2


def activite_existe(conn: sqlite3.Connection, act_id: str) -> bool:
    row = conn.execute("SELECT 1 FROM activites WHERE activity_id = ?", (act_id,)).fetchone()
    if row is not None:
        return True
    ignored = conn.execute("SELECT 1 FROM activites_ignorees WHERE activity_id = ?", (act_id,)).fetchone()
    return ignored is not None


def supprimer_activite(conn: sqlite3.Connection, activity_id: str) -> bool:
    """Supprime une séance de la base locale (et la met dans la corbeille de la montre si applicable)."""
    infos = conn.execute(
        "SELECT date_act, sport, distance_km, duree_min FROM activites WHERE activity_id = ?",
        (activity_id,),
    ).fetchone()
    cur = conn.execute("DELETE FROM activites WHERE activity_id = ?", (activity_id,))
    delier_seances_activite(conn, activity_id)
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


# Écart de durée toléré entre une séance et sa version réimportée (3 s)
TOLERANCE_DUREE_REMPLACEMENT_MIN = 0.05


def reconcilier_activites_remplacees(
    conn: sqlite3.Connection, ids_montre: set[str], date_debut: str
) -> list[tuple[str, str]]:
    """
    Retire les séances Garmin réimportées sous un nouveau numéro et renvoie les paires (ancien, nouveau).

    Cas visé : une activité est enrichie hors de l'application (ex. puissance et cadence d'un vélo BODY BIKE
    ajoutées au fichier FIT), puis réimportée dans Garmin Connect : l'originale y est supprimée et la nouvelle
    version reçoit un autre numéro. La synchro importe alors la nouvelle sans retirer l'ancienne : séance en
    double, charge comptée deux fois.

    Une séance en base depuis date_debut est remplacée si son numéro n'est plus dans ids_montre (les activités
    que Garmin Connect renvoie pour la période) et qu'une autre séance en base, dont le numéro y est, a la même
    date, le même sport et la même durée (à 3 s près). Les séances du planning qu'elle validait passent à la
    nouvelle version ; elle est retirée sans aller dans la corbeille (son numéro n'existe plus).
    Rien ne change si ids_montre est vide (liste Garmin non reçue) ni pour les séances manuelles ou COROS.
    """
    if not ids_montre:
        return []
    rows = conn.execute(
        """
        SELECT activity_id, substr(date_act, 1, 10), sport, duree_min
        FROM activites
        WHERE substr(date_act, 1, 10) >= ?
        ORDER BY date_act ASC, activity_id ASC
        """,
        (date_debut[:10],),
    ).fetchall()
    garmin = [r for r in rows if not str(r[0]).startswith(("manual_", "coros_")) and r[3] is not None]
    presentes = [r for r in garmin if str(r[0]) in ids_montre]
    disparues = [r for r in garmin if str(r[0]) not in ids_montre]

    remplacements: list[tuple[str, str]] = []
    deja_prises: set[str] = set()
    for ancien_id, jour, sport, duree in disparues:
        nouvelle = next(
            (
                p for p in presentes
                if p[0] not in deja_prises and p[1] == jour and p[2] == sport
                and abs(float(p[3]) - float(duree)) <= TOLERANCE_DUREE_REMPLACEMENT_MIN
            ),
            None,
        )
        if nouvelle is None:
            continue
        nouvel_id = str(nouvelle[0])
        deja_prises.add(nouvel_id)
        lie_au_planning = conn.execute(
            "SELECT 1 FROM planning_macro_seances WHERE activity_id_lie = ?", (ancien_id,)
        ).fetchone()
        if lie_au_planning:
            # La copie a pu valider à tort une autre séance du jour : elle reprend celle de l'originale
            delier_seances_activite(conn, nouvel_id)
            conn.execute(
                "UPDATE planning_macro_seances SET activity_id_lie = ? WHERE activity_id_lie = ?",
                (nouvel_id, ancien_id),
            )
        conn.execute("DELETE FROM activites WHERE activity_id = ?", (ancien_id,))
        remplacements.append((str(ancien_id), nouvel_id))
    return remplacements


def get_activites_ignorees(conn: sqlite3.Connection) -> list[dict]:
    """Retourne la liste des séances de la montre supprimées, disponibles pour restauration."""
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
            laps_json, zones_fc_json, courbe_json, source_donnees
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            courbe_json = excluded.courbe_json,
            source_donnees = COALESCE(excluded.source_donnees, activites.source_donnees)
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
            d.get("source_donnees"),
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
    """Met à jour une séance de musculation existante dans la base."""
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


def get_activites_coros_a_enrichir(conn: sqlite3.Connection, limit: int = 10) -> list[tuple]:
    """Séances COROS arrivées en résumé (sans fichier FIT), les plus récentes d'abord."""
    return conn.execute(
        """
        SELECT activity_id, date_act, sport, nom_seance, distance_km, duree_min
        FROM activites WHERE source_donnees = 'coros_resume'
        ORDER BY date_act DESC LIMIT ?
        """,
        (limit,),
    ).fetchall()


def compter_activites_coros_a_enrichir(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) FROM activites WHERE source_donnees = 'coros_resume'").fetchone()
    return int(row[0] or 0) if row else 0


def get_activites_a_enrichir(conn: sqlite3.Connection, limit: int = 20) -> list[tuple]:
    return conn.execute(
        "SELECT activity_id, date_act, sport FROM activites ORDER BY date_act DESC LIMIT ?",
        (limit,),
    ).fetchall()


def get_activite_par_id(conn: sqlite3.Connection, activity_id: str) -> dict | None:
    profil = get_profil_athlete(conn)
    row = conn.execute(
        """
        SELECT activity_id, date_act, nom_seance, sport, distance_km, duree_min,
               bpm_moy, bpm_max, temps_z2_min, temps_z3_plus_min, decouplage_pct,
               puissance_moy, np_watts, variability_index, cadence_moy, te_aerobie,
               te_anaerobie, training_load, tss, denivele_pos, swolf,
               dynamiques_json, laps_json, zones_fc_json, courbe_json, source_donnees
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
        "source_donnees": row[25],
    }
