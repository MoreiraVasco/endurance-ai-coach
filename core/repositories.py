import json
import sqlite3
from datetime import datetime, timedelta
from core.database import (
    MONTEE_REGULIERE,
    _normaliser_jours_fixes,
    _normaliser_liste_jours,
    _normaliser_montee_volume,
    _normaliser_objectifs_intermediaires,
    _normaliser_regles_agencement,
    calculer_echeance_et_phase,
    init_db,
    pace_to_sec,
    sec_to_pace,
)
from core.utils import canoniser_discipline, date_du_jour_semaine, lundi_semaine_cible, sans_accents
from services.metrics_service import (
    calculer_acwr,
    calculer_decouplage_isole,
    calculer_ef_segments_z2,
    calculer_z2_automatique,
    calculer_zones_physiologiques,
    estimer_fc_repos_reference,
    recalculer_temps_z2_activites,
)


def _serialiser_profil_entrainement(row: tuple) -> dict:
    """Transforme une ligne SQLite de profils_entrainement en dictionnaire complet."""
    date_comp = row[4] or ""
    echeance = calculer_echeance_et_phase(date_comp)

    q_legacy = bool(row[12]) if row[12] is not None else False
    q_nat = bool(row[13]) if row[13] is not None else False
    q_velo = bool(row[14]) if row[14] is not None else False
    q_cap = bool(row[15]) if row[15] is not None else False
    q_renfo = bool(row[16]) if row[16] is not None else False
    if q_legacy and not (q_nat or q_velo or q_cap or q_renfo):
        q_nat = q_velo = q_cap = q_renfo = True

    sl_legacy = bool(row[20]) if row[20] is not None else False
    sl_velo = bool(row[21]) if row[21] is not None else False
    sl_cap = bool(row[22]) if row[22] is not None else False
    if sl_legacy and not (sl_velo or sl_cap):
        sl_velo = sl_cap = True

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
        "quotas_ia_auto": bool(q_nat and q_velo and q_cap and q_renfo),
        "quotas_ia_auto_natation": q_nat,
        "quotas_ia_auto_velo": q_velo,
        "quotas_ia_auto_course": q_cap,
        "quotas_ia_auto_renfo": q_renfo,
        "volume_hebdo_cible_h": round(float(row[17] if row[17] is not None else 10.5), 1),
        "duree_max_sortie_longue_velo": int(row[18] if row[18] is not None else 240),
        "distance_max_sortie_longue_cap": round(float(row[19] if row[19] is not None else 24.0), 1),
        "sortie_longue_ia_auto": bool(sl_velo and sl_cap),
        "sortie_longue_ia_auto_velo": sl_velo,
        "sortie_longue_ia_auto_course": sl_cap,
        "jours_fixes": _normaliser_jours_fixes(row[23]),
        "jours_repos": _normaliser_liste_jours(row[24]),
        "regles_agencement": _normaliser_regles_agencement(row[25]),
        "materiel_disponible": row[26] or "",
        "consignes_specifiques": row[27] or "",
        "date_creation": row[28] or "",
        "date_maj": row[29] or "",
        "objectifs_intermediaires": _normaliser_objectifs_intermediaires(row[30]),
        "montee_volume": _normaliser_montee_volume(row[31]),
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

    has_per_disc_quotas = any(
        k in data and data.get(k) is not None
        for k in (
            "quotas_ia_auto_natation",
            "quotas_ia_auto_velo",
            "quotas_ia_auto_course",
            "quotas_ia_auto_renfo",
        )
    )
    if has_per_disc_quotas:
        q_nat = 1 if data.get("quotas_ia_auto_natation") else 0
        q_velo = 1 if data.get("quotas_ia_auto_velo") else 0
        q_cap = 1 if data.get("quotas_ia_auto_course") else 0
        q_renfo = 1 if data.get("quotas_ia_auto_renfo") else 0
    else:
        legacy_q = 1 if data.get("quotas_ia_auto") else 0
        q_nat = q_velo = q_cap = q_renfo = legacy_q
    quotas_ia_auto = 1 if (q_nat and q_velo and q_cap and q_renfo) else 0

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

    has_per_disc_sl = any(
        k in data and data.get(k) is not None
        for k in ("sortie_longue_ia_auto_velo", "sortie_longue_ia_auto_course")
    )
    if has_per_disc_sl:
        sl_velo = 1 if data.get("sortie_longue_ia_auto_velo") else 0
        sl_cap = 1 if data.get("sortie_longue_ia_auto_course") else 0
    else:
        legacy_sl = 1 if data.get("sortie_longue_ia_auto") else 0
        sl_velo = sl_cap = legacy_sl
    sortie_longue_ia_auto = 1 if (sl_velo and sl_cap) else 0

    jours_fixes = _normaliser_jours_fixes(data.get("jours_fixes"))
    jours_repos = _normaliser_liste_jours(data.get("jours_repos"))
    regles_agencement = _normaliser_regles_agencement(data.get("regles_agencement"))
    materiel_disponible = str(data.get("materiel_disponible") or "").strip()
    consignes_specifiques = str(data.get("consignes_specifiques") or "").strip()

    # Absent du formulaire (ancien client) : None = objectifs intermédiaires existants conservés
    objectifs_intermediaires = None
    if data.get("objectifs_intermediaires") is not None:
        objectifs_intermediaires = _normaliser_objectifs_intermediaires(
            data.get("objectifs_intermediaires"), strict=True
        )
        for obj in objectifs_intermediaires:
            if date_competition and obj["date"] == date_competition:
                raise ValueError(
                    f"L'objectif intermédiaire « {obj['nom']} » tombe le jour de la compétition principale."
                )

    # Absent du formulaire (ancien client) : None = réglage existant conservé
    montee_volume = data.get("montee_volume")
    if montee_volume is not None:
        montee_volume = str(montee_volume).strip().lower()
        if montee_volume != _normaliser_montee_volume(montee_volume):
            raise ValueError("La montée du volume doit être « reguliere » ou « rapide ».")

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
        "quotas_ia_auto_natation": q_nat,
        "quotas_ia_auto_velo": q_velo,
        "quotas_ia_auto_course": q_cap,
        "quotas_ia_auto_renfo": q_renfo,
        "volume_hebdo_cible_h": volume_hebdo_cible_h,
        "duree_max_sortie_longue_velo": duree_max_velo,
        "distance_max_sortie_longue_cap": dist_max_cap,
        "sortie_longue_ia_auto": sortie_longue_ia_auto,
        "sortie_longue_ia_auto_velo": sl_velo,
        "sortie_longue_ia_auto_course": sl_cap,
        "jours_fixes": jours_fixes,
        "jours_repos": jours_repos,
        "regles_agencement": regles_agencement,
        "materiel_disponible": materiel_disponible,
        "consignes_specifiques": consignes_specifiques,
        "objectifs_intermediaires": objectifs_intermediaires,
        "montee_volume": montee_volume,
    }


_COLS_PROFIL_ENTRAINEMENT = """
    id, est_actif, nom_profil, nom_competition, date_competition, format_epreuve,
    objectif_principal, objectif_chrono, nb_natation, nb_velo, nb_course, nb_renfo,
    COALESCE(quotas_ia_auto, 0),
    COALESCE(quotas_ia_auto_natation, 0),
    COALESCE(quotas_ia_auto_velo, 0),
    COALESCE(quotas_ia_auto_course, 0),
    COALESCE(quotas_ia_auto_renfo, 0),
    volume_hebdo_cible_h, duree_max_sortie_longue_velo,
    distance_max_sortie_longue_cap,
    COALESCE(sortie_longue_ia_auto, 0),
    COALESCE(sortie_longue_ia_auto_velo, 0),
    COALESCE(sortie_longue_ia_auto_course, 0),
    jours_fixes, jours_repos, regles_agencement, materiel_disponible,
    consignes_specifiques, date_creation, date_maj,
    COALESCE(objectifs_intermediaires, '[]'),
    COALESCE(montee_volume, 'reguliere')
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
            quotas_ia_auto, quotas_ia_auto_natation, quotas_ia_auto_velo,
            quotas_ia_auto_course, quotas_ia_auto_renfo,
            volume_hebdo_cible_h, duree_max_sortie_longue_velo,
            distance_max_sortie_longue_cap, sortie_longue_ia_auto,
            sortie_longue_ia_auto_velo, sortie_longue_ia_auto_course,
            jours_fixes, jours_repos, regles_agencement, materiel_disponible,
            consignes_specifiques, date_creation, date_maj, objectifs_intermediaires, montee_volume
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            clean["quotas_ia_auto_natation"],
            clean["quotas_ia_auto_velo"],
            clean["quotas_ia_auto_course"],
            clean["quotas_ia_auto_renfo"],
            clean["volume_hebdo_cible_h"],
            clean["duree_max_sortie_longue_velo"],
            clean["distance_max_sortie_longue_cap"],
            clean["sortie_longue_ia_auto"],
            clean["sortie_longue_ia_auto_velo"],
            clean["sortie_longue_ia_auto_course"],
            json.dumps(clean["jours_fixes"], ensure_ascii=False),
            json.dumps(clean["jours_repos"], ensure_ascii=False),
            json.dumps(clean["regles_agencement"], ensure_ascii=False),
            clean["materiel_disponible"],
            clean["consignes_specifiques"],
            maintenant,
            maintenant,
            json.dumps(clean["objectifs_intermediaires"] or [], ensure_ascii=False),
            clean["montee_volume"] or MONTEE_REGULIERE,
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
    if clean["objectifs_intermediaires"] is None:
        clean["objectifs_intermediaires"] = existant["objectifs_intermediaires"]
    if clean["montee_volume"] is None:
        clean["montee_volume"] = existant["montee_volume"]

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
            quotas_ia_auto_natation = ?,
            quotas_ia_auto_velo = ?,
            quotas_ia_auto_course = ?,
            quotas_ia_auto_renfo = ?,
            volume_hebdo_cible_h = ?,
            duree_max_sortie_longue_velo = ?,
            distance_max_sortie_longue_cap = ?,
            sortie_longue_ia_auto = ?,
            sortie_longue_ia_auto_velo = ?,
            sortie_longue_ia_auto_course = ?,
            jours_fixes = ?,
            jours_repos = ?,
            regles_agencement = ?,
            materiel_disponible = ?,
            consignes_specifiques = ?,
            objectifs_intermediaires = ?,
            montee_volume = ?,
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
            clean["quotas_ia_auto_natation"],
            clean["quotas_ia_auto_velo"],
            clean["quotas_ia_auto_course"],
            clean["quotas_ia_auto_renfo"],
            clean["volume_hebdo_cible_h"],
            clean["duree_max_sortie_longue_velo"],
            clean["distance_max_sortie_longue_cap"],
            clean["sortie_longue_ia_auto"],
            clean["sortie_longue_ia_auto_velo"],
            clean["sortie_longue_ia_auto_course"],
            json.dumps(clean["jours_fixes"], ensure_ascii=False),
            json.dumps(clean["jours_repos"], ensure_ascii=False),
            json.dumps(clean["regles_agencement"], ensure_ascii=False),
            clean["materiel_disponible"],
            clean["consignes_specifiques"],
            json.dumps(clean["objectifs_intermediaires"], ensure_ascii=False),
            clean["montee_volume"],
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


MARQUES_MONTRE = {"garmin": "Garmin", "coros": "COROS"}


def get_marque_montre(conn: sqlite3.Connection) -> str:
    """Marque de la montre synchronisée (« garmin » par défaut)."""
    row = conn.execute("SELECT marque_montre FROM profil_athlete WHERE id = 1").fetchone()
    marque = str(row[0] or "").strip().lower() if row else ""
    return marque if marque in MARQUES_MONTRE else "garmin"


def set_marque_montre(conn: sqlite3.Connection, marque: str) -> str:
    """Enregistre la marque de montre à synchroniser ; lève ValueError pour une marque inconnue."""
    marque = str(marque or "").strip().lower()
    if marque not in MARQUES_MONTRE:
        raise ValueError(f"Marque de montre inconnue : {marque or '(vide)'} (attendu : garmin ou coros).")
    conn.execute(
        """
        INSERT INTO profil_athlete (id, marque_montre) VALUES (1, ?)
        ON CONFLICT(id) DO UPDATE SET marque_montre = excluded.marque_montre
        """,
        (marque,),
    )
    return marque


def get_accueil_termine(conn: sqlite3.Connection) -> bool:
    """Guide de démarrage terminé sur cette installation (toujours vrai pour une base antérieure au guide)."""
    row = conn.execute("SELECT accueil_termine FROM profil_athlete WHERE id = 1").fetchone()
    return row is None or row[0] is None or bool(row[0])


def terminer_accueil(conn: sqlite3.Connection) -> None:
    """Le guide de démarrage ne s'ouvrira plus tout seul (il reste accessible depuis la fenêtre ⚙ Connexions)."""
    conn.execute("UPDATE profil_athlete SET accueil_termine = 1 WHERE id = 1")


def etapes_profil_renseignees(conn: sqlite3.Connection) -> dict:
    """Objectif (profil d'entraînement actif) et seuils déjà enregistrés au moins une fois par l'athlète."""
    objectif = conn.execute(
        "SELECT date_maj FROM profils_entrainement WHERE est_actif = 1 ORDER BY id LIMIT 1"
    ).fetchone()
    seuils = conn.execute("SELECT date_maj FROM profil_athlete WHERE id = 1").fetchone()
    return {"objectif": bool(objectif and objectif[0]), "seuils": bool(seuils and seuils[0])}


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

        lundi_cible = lundi_semaine_cible(reference_date)
        lundi_iso = lundi_cible.isoformat()
        dimanche_iso = (lundi_cible + timedelta(days=6)).isoformat()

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
            (lundi_iso,),
        ).fetchall()

        # Historique du cycle 3:1 : uniquement des semaines TERMINÉES avant la semaine cible,
        # issues du plan actif ou des plans précédents archivés lors d'un nouvel import.
        historique_4s = cur.execute(
            """
            SELECT semaine_code, date_debut, date_fin, phase, est_assimilation, volume_total_min
            FROM planning_macro_hebdo WHERE date_fin < ?
            UNION ALL
            SELECT semaine_code, date_debut, date_fin, phase, est_assimilation, volume_total_min
            FROM planning_macro_archive
            WHERE date_fin < ? AND date_debut NOT IN (SELECT date_debut FROM planning_macro_hebdo)
            ORDER BY date_debut DESC
            LIMIT 4
            """,
            (lundi_iso, lundi_iso),
        ).fetchall()

        comparatif_4s = []
        for s in historique_4s:
            realise = cur.execute(
                """
                SELECT COALESCE(SUM(duree_min), 0) AS min_tot,
                       COUNT(*) AS nb_act
                FROM activites
                WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) <= ?
                """,
                (s["date_debut"], s["date_fin"]),
            ).fetchone()

            prevu_min = s["volume_total_min"] or 0
            realise_min = int(round(realise["min_tot"] or 0))
            taux = round((realise_min / prevu_min) * 100, 1) if prevu_min > 0 else 0.0

            comparatif_4s.append({
                "semaine": s["semaine_code"],
                "dates": f"{s['date_debut']} au {s['date_fin']}",
                "date_debut": s["date_debut"],
                "date_fin": s["date_fin"],
                "phase": s["phase"],
                "est_assimilation": bool(s["est_assimilation"]),
                "prevu_min": prevu_min,
                "realise_min": realise_min,
                "taux_realisation_pct": taux,
            })

        # Semaines de charge consécutives (de la plus récente à la plus ancienne, sans trou dans le calendrier)
        semaines_charge_consecutives = 0
        debut_suivant = lundi_cible
        for item in comparatif_4s:
            try:
                fin_sem = datetime.strptime(item["date_fin"][:10], "%Y-%m-%d").date()
                debut_sem = datetime.strptime(item["date_debut"][:10], "%Y-%m-%d").date()
            except ValueError:
                break
            if (debut_suivant - fin_sem).days > 1:
                break
            phase_txt = sans_accents(item["phase"])
            est_allegee = item["est_assimilation"] or any(
                k in phase_txt for k in ("assim", "recup", "allege", "affut", "taper", "decharge")
            )
            if est_allegee or item["prevu_min"] <= 0 or item["taux_realisation_pct"] < 75:
                break
            semaines_charge_consecutives += 1
            debut_suivant = debut_sem

        semaine_cible_row = (
            cur.execute(
                "SELECT * FROM planning_macro_hebdo WHERE date_debut <= ? AND date_fin >= ? ORDER BY date_debut ASC LIMIT 1",
                (lundi_iso, lundi_iso),
            ).fetchone()
            or cur.execute(
                "SELECT * FROM planning_macro_hebdo WHERE date_debut <= ? AND date_fin >= ? ORDER BY date_debut ASC LIMIT 1",
                (dimanche_iso, lundi_iso),
            ).fetchone()
            or cur.execute(
                "SELECT * FROM planning_macro_hebdo WHERE date_debut > ? ORDER BY date_debut ASC LIMIT 1",
                (lundi_iso,),
            ).fetchone()
            or cur.execute(
                "SELECT * FROM planning_macro_hebdo ORDER BY date_debut DESC LIMIT 1"
            ).fetchone()
        )
        semaine_cible = dict(semaine_cible_row) if semaine_cible_row else None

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


def get_donnees_semaine_coach(
    conn: sqlite3.Connection, reference_date: str | None = None
) -> tuple[list[dict], list[dict]]:
    """
    Séances et récupération des 7 derniers jours (fenêtre stricte : aucune séance plus ancienne
    n'est présentée comme récente ; l'inactivité est signalée via `derniere_seance` du contexte).
    """
    profil = get_profil_athlete(conn)
    plafond_z2 = profil["plafond_z2_bpm"]

    ref = datetime.strptime(reference_date[:10], "%Y-%m-%d") if reference_date else datetime.now()
    ref_iso = ref.strftime("%Y-%m-%d")
    date_limite = (ref - timedelta(days=7)).strftime("%Y-%m-%d")
    rows = conn.execute(
        """
        SELECT date_act, nom_seance, sport, distance_km, duree_min, bpm_moy, bpm_max,
               temps_z2_min, temps_z3_plus_min, decouplage_pct, puissance_moy, np_watts,
               variability_index, cadence_moy, te_aerobie, te_anaerobie, training_load,
               tss, denivele_pos, swolf, dynamiques_json, laps_json, zones_fc_json, courbe_json
        FROM activites
        WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) <= ?
        ORDER BY date_act ASC
        """,
        (date_limite, ref_iso),
    ).fetchall()

    physio_rows = conn.execute(
        """
        SELECT date_jour, hrv_nuit, fc_repos, score_sommeil, training_readiness, body_battery
        FROM etat_physiologique
        WHERE date_jour >= ? AND date_jour <= ?
        ORDER BY date_jour DESC LIMIT 7
        """,
        (date_limite, ref_iso),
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
            # Nuit mesurée (HRV ou sommeil ce jour-là) : sinon la FC de repos vient d'un relevé de journée
            "mesure_de_nuit": p[1] is not None or p[3] is not None,
            "score_sommeil": p[3],
            "training_readiness": p[4],
            "body_battery": p[5],
        }
        for p in physio_rows
    ]

    return donnees_semaine, recuperation_semaine


def _resoudre_date_plan(date_gen_str: str, jour_fr: str) -> str:
    """Associe chaque jour d'un plan enregistré à sa date ISO exacte (même règle que la génération)."""
    try:
        date_ref = datetime.strptime(date_gen_str[:10], "%Y-%m-%d").date()
    except Exception:
        date_ref = datetime.now().date()
    return date_du_jour_semaine(lundi_semaine_cible(date_ref), jour_fr)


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
                "date_prevue": s.get("date_iso") or _resoudre_date_plan(date_gen, s.get("jour", "")),
                "jour": s.get("jour"),
                "discipline": s.get("discipline"),
                "volume": s.get("volume"),
                "intensite": s.get("intensite"),
                "cible_cardio_allure": s.get("cible_cardio_allure"),
                "consignes": s.get("consignes"),
            })

        entree = {
            "genere_le": date_gen,
            "bilan_precedent": plan.get("bilan_semaine", ""),
            "ajustements_precedents": plan.get("ajustements_cles", []),
            "seances_prevues": seances_epurees,
        }
        if plan.get("etat_forme_declare"):
            # État de forme déclaré par l'athlète pour ce plan (ex. blessure en cours) : suivi d'une semaine à l'autre
            entree["etat_forme_declare"] = plan["etat_forme_declare"]
        historique.append(entree)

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


def get_donnees_dashboard(conn: sqlite3.Connection) -> tuple[list, tuple | None, dict | None]:
    acts = conn.execute(
        """
        SELECT date_act, sport, distance_km, duree_min, bpm_moy, bpm_max,
               temps_z2_min, temps_z3_plus_min, decouplage_pct, puissance_moy,
               cadence_moy, te_aerobie, activity_id, training_load, np_watts, denivele_pos,
               source_donnees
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

        ligne_fc = next((r for r in physio_rows if r[2] is not None), None)
        reference = estimer_fc_repos_reference(conn)
        physio = {
            "date": physio_rows[0][0],
            "hrv_nuit": dernier_valide(1),
            "fc_repos": dernier_valide(2),
            "fc_repos_date": ligne_fc[0] if ligne_fc else None,
            "fc_repos_de_nuit": bool(ligne_fc and (ligne_fc[1] is not None or ligne_fc[3] is not None)),
            "fc_repos_reference": reference["fc_repos_bpm"] if reference["nb_releves"] else None,
            "fc_repos_reference_methode": reference["methode"],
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


# ==============================================================================
# SUIVI AUTOMATIQUE DU RÉALISÉ & ARCHIVE DES SEMAINES PLANIFIÉES
# ==============================================================================

_COMPATIBILITES_REALISE = {
    "brick": {"velo", "course"},
    "competition": {"natation", "velo", "course"},
}


def _est_statut_a_faire(statut: str | None) -> bool:
    return sans_accents(statut or "") in ("", "a faire")


def marquer_seances_realisees(
    conn: sqlite3.Connection, date_ref: str | None = None, jours_recul: int = 21
) -> int:
    """
    Passe à 'Fait' les séances du planning macro encore « À faire » pour lesquelles une activité
    (Garmin ou saisie manuelle) de la même discipline existe le même jour, et mémorise l'activité liée.
    Une activité ne valide qu'une seule séance et une séance déjà liée n'est jamais revalidée :
    la fonction est idempotente et respecte un statut modifié à la main.
    """
    fin = datetime.strptime(date_ref[:10], "%Y-%m-%d").date() if date_ref else datetime.now().date()
    debut = fin - timedelta(days=max(0, int(jours_recul)))

    seances = [
        r
        for r in conn.execute(
            """
            SELECT id, date_seance, discipline, statut_excel
            FROM planning_macro_seances
            WHERE date_seance >= ? AND date_seance <= ? AND activity_id_lie IS NULL
            ORDER BY date_seance ASC, id ASC
            """,
            (debut.isoformat(), fin.isoformat()),
        ).fetchall()
        if _est_statut_a_faire(r[3])
    ]
    if not seances:
        return 0

    deja_liees = {
        r[0]
        for r in conn.execute(
            "SELECT activity_id_lie FROM planning_macro_seances WHERE activity_id_lie IS NOT NULL"
        ).fetchall()
    }
    disponibles: dict[str, list[tuple[str, str]]] = {}
    for act_id, jour_act, sport in conn.execute(
        """
        SELECT activity_id, substr(date_act, 1, 10), sport
        FROM activites
        WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) <= ?
        ORDER BY date_act ASC
        """,
        (debut.isoformat(), fin.isoformat()),
    ).fetchall():
        if act_id not in deja_liees:
            disponibles.setdefault(jour_act, []).append((act_id, canoniser_discipline(sport)))

    nb_validees = 0
    for seance_id, date_seance, discipline, _ in seances:
        dc = canoniser_discipline(discipline)
        if dc in ("repos", "autre"):
            continue
        compatibles = _COMPATIBILITES_REALISE.get(dc, {dc})
        candidates = disponibles.get(date_seance, [])
        activite = next((a for a in candidates if a[1] in compatibles), None)
        if not activite:
            continue
        candidates.remove(activite)
        conn.execute(
            "UPDATE planning_macro_seances SET statut_excel = 'Fait', activity_id_lie = ? WHERE id = ?",
            (activite[0], seance_id),
        )
        nb_validees += 1
    return nb_validees


def delier_seances_activite(conn: sqlite3.Connection, activity_id: str) -> int:
    """Quand une activité est supprimée, les séances qu'elle avait validées repassent « À faire »."""
    cur = conn.execute(
        """
        UPDATE planning_macro_seances
        SET statut_excel = CASE WHEN statut_excel = 'Fait' THEN 'À faire' ELSE statut_excel END,
            activity_id_lie = NULL
        WHERE activity_id_lie = ?
        """,
        (activity_id,),
    )
    return cur.rowcount


def archiver_semaines_macro(conn: sqlite3.Connection, date_ref: str | None = None) -> int:
    """
    Copie dans planning_macro_archive les semaines du plan actuel déjà commencées, avant qu'un nouvel
    import ne les remplace : l'historique prévu/réalisé (alerte cycle 3:1) survit au changement de plan.
    """
    limite = (date_ref or datetime.now().strftime("%Y-%m-%d"))[:10]
    meta = conn.execute("SELECT fichier FROM planning_macro_meta WHERE id = 1").fetchone()
    fichier = meta[0] if meta and meta[0] else ""
    cur = conn.execute(
        """
        INSERT OR REPLACE INTO planning_macro_archive (
            date_debut, semaine_code, date_fin, phase, est_assimilation, volume_total_min,
            min_natation, min_velo, min_cap, min_muscu, nb_seances, fichier_source, date_archivage
        )
        SELECT date_debut, semaine_code, date_fin, phase, est_assimilation, volume_total_min,
               min_natation, min_velo, min_cap, min_muscu, nb_seances, ?, ?
        FROM planning_macro_hebdo
        WHERE date_debut <= ?
        """,
        (fichier, datetime.now().strftime("%Y-%m-%d %H:%M"), limite),
    )
    return cur.rowcount
