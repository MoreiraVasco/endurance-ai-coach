"""
Accès à la base pour les profils : profils d'entraînement (création, modification, activation, suppression),
profil athlète (seuils), marque de montre choisie et guide d'accueil.
"""
import json
import sqlite3
from datetime import datetime

from core.database import (
    MONTEE_REGULIERE,
    _normaliser_jours_fixes,
    _normaliser_liste_jours,
    _normaliser_moments_fixes,
    _normaliser_montee_volume,
    _normaliser_objectifs_intermediaires,
    _normaliser_regles_agencement,
    calculer_echeance_et_phase,
    init_db,
    pace_to_sec,
    sec_to_pace,
)
from core.formats_epreuve import FORMAT_PAR_DEFAUT, libelle_format_actuel
from services.metrics_service import (
    calculer_z2_automatique,
    calculer_zones_physiologiques,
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

    jours_fixes = _normaliser_jours_fixes(row[23])

    return {
        "id": int(row[0]),
        "est_actif": bool(row[1]),
        "nom_profil": row[2] or "",
        "nom_competition": row[3] or "",
        "date_competition": date_comp,
        "format_epreuve": row[5] or FORMAT_PAR_DEFAUT,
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
        "jours_fixes": jours_fixes,
        "moments_fixes": _normaliser_moments_fixes(row[32], jours_fixes),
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

    format_epreuve = libelle_format_actuel(data.get("format_epreuve") or FORMAT_PAR_DEFAUT)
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
    # Absent du formulaire (ancien client) : None = moments existants conservés
    moments_fixes = data.get("moments_fixes")
    if moments_fixes is not None:
        moments_fixes = _normaliser_moments_fixes(moments_fixes, jours_fixes)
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
        "moments_fixes": moments_fixes,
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
    COALESCE(montee_volume, 'reguliere'),
    COALESCE(moments_fixes, '{}')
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
            consignes_specifiques, date_creation, date_maj, objectifs_intermediaires, montee_volume,
            moments_fixes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            json.dumps(clean["moments_fixes"] or {}, ensure_ascii=False),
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
    if clean["moments_fixes"] is None:
        clean["moments_fixes"] = _normaliser_moments_fixes(existant["moments_fixes"], clean["jours_fixes"])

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
            moments_fixes = ?,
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
            json.dumps(clean["moments_fixes"], ensure_ascii=False),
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
               plafond_z2_bpm, date_maj, COALESCE(z2_auto, 0),
               COALESCE(seuil_cap_auto, 0), COALESCE(ftp_auto, 0), COALESCE(css_auto, 0)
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
        seuil_cap_auto = ftp_auto = css_auto = 0
    else:
        poids_kg = float(row[0] or 75.0)
        ftp_w = int(row[1] or 240)
        seuil_sec = int(row[2] or 285)
        css_sec = int(row[3] or 105)
        z2_bpm = int(row[4] or 149)
        date_maj = row[5] or ""
        z2_auto = int(row[6] or 0)
        seuil_cap_auto, ftp_auto, css_auto = (int(v or 0) for v in row[7:10])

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
        "seuil_cap_auto": bool(seuil_cap_auto),
        "ftp_auto": bool(ftp_auto),
        "css_auto": bool(css_auto),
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
            (id, poids_kg, ftp_velo_w, allure_seuil_cap_sec, css_natation_sec, plafond_z2_bpm, z2_auto,
             seuil_cap_auto, ftp_auto, css_auto, date_maj)
        VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            poids_kg = excluded.poids_kg,
            ftp_velo_w = excluded.ftp_velo_w,
            allure_seuil_cap_sec = excluded.allure_seuil_cap_sec,
            css_natation_sec = excluded.css_natation_sec,
            plafond_z2_bpm = excluded.plafond_z2_bpm,
            z2_auto = excluded.z2_auto,
            seuil_cap_auto = excluded.seuil_cap_auto,
            ftp_auto = excluded.ftp_auto,
            css_auto = excluded.css_auto,
            date_maj = excluded.date_maj
        """,
        (poids_kg, ftp_velo_w, allure_seuil_cap_sec, css_natation_sec, plafond_z2_bpm, z2_auto,
         *(1 if data.get(cle) else 0 for cle in ("seuil_cap_auto", "ftp_auto", "css_auto")), maintenant),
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
