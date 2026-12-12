import json
import math
import sqlite3
import statistics
from datetime import date, datetime, timedelta
from core.database import sec_to_pace

# FC de repos Garmin physiologiquement plausible : hors de cette plage, c'est une erreur de capteur.
# Une valeur haute mais plausible (journée sans port nocturne, maladie, fatigue) est conservée en base.
FC_REPOS_MIN_PLAUSIBLE = 30
FC_REPOS_MAX_PLAUSIBLE = 120
FC_REPOS_PAR_DEFAUT = 52
FC_MAX_PAR_DEFAUT = 195
# Plafond Z2 = FC repos + 68 % de la FC de réserve (méthode de Karvonen)
PART_FCR_PLAFOND_Z2 = 0.68
# Sports retenus pour estimer la FC max (course et vélo : efforts où la FC monte le plus haut)
_SPORTS_FC_MAX = ("run", "course", "trail", "cycl", "bik", "ride", "velo", "vélo")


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
        "Z3_tempo_longue_distance": f"{round(ftp_velo_w * 0.76)}–{round(ftp_velo_w * 0.90)} W (76–90% FTP)",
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
        "Z3_allure_longue_distance": f"{sec_to_pace(css_natation_sec + 2)}–{sec_to_pace(css_natation_sec + 5)}/100m",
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


def calculer_decouplage_aerobie(courbe: list[dict], sport: str) -> float:
    """Calcule le découplage aérobie global (Pw:HR ou Pa:HR) entre la 1re et la 2e moitié."""
    if len(courbe) < 10:
        return 0.0

    sport_low = (sport or "").lower()
    est_velo = any(k in sport_low for k in ("cycl", "bik", "ride", "vel"))
    est_course = any(k in sport_low for k in ("run", "course"))
    if not est_velo and not est_course:
        return 0.0

    pts_valides = [p for p in courbe if p.get("hr") and p["hr"] > 40]
    if len(pts_valides) < 10:
        return 0.0

    if est_velo and sum(1 for p in pts_valides if (p.get("pwr") or 0) > 0) >= len(pts_valides) * 0.5:
        pts_valides = [p for p in pts_valides if (p.get("pwr") or 0) > 0]
        extraire = lambda p: float(p["pwr"])
    else:
        pts_valides = [p for p in pts_valides if (p.get("vit_kmh") or 0) > 0]
        extraire = lambda p: (float(p["vit_kmh"]) * 1000.0) / 60.0

    if len(pts_valides) < 10:
        return 0.0

    milieu = len(pts_valides) // 2
    m1 = pts_valides[:milieu]
    m2 = pts_valides[milieu:]

    hr1 = sum(p["hr"] for p in m1) / len(m1)
    hr2 = sum(p["hr"] for p in m2) / len(m2)
    out1 = sum(extraire(p) for p in m1) / len(m1)
    out2 = sum(extraire(p) for p in m2) / len(m2)

    if hr1 <= 0 or hr2 <= 0 or out1 <= 0:
        return 0.0

    ef1 = out1 / hr1
    ef2 = out2 / hr2
    return round(((ef1 - ef2) / ef1) * 100.0, 2)


def estimer_charge_si_absente(
    duree_min: float,
    bpm_moy: int,
    puissance_moy: int,
    ftp_velo: int,
    sport: str,
    fc_repos: float = 52.0,
    fc_max: float = 200.0,
) -> float:
    """
    Calcule une charge physiologique (Banister TRIMP ou TSS puissance) lorsque la montre n'en fournit
    pas (Garmin sans activityTrainingLoad, ex. BODY BIKE ou piscine sans ceinture ; COROS, dont les
    fichiers FIT ne contiennent pas sa charge).
    Le TRIMP utilise la FC de repos de référence et la FC max estimées de l'athlète (valeurs
    génériques 52 / 200 BPM seulement si elles ne sont pas encore connues).
    """
    if duree_min <= 0:
        return 0.0

    sport_low = (sport or "").lower()
    if puissance_moy > 0 and ftp_velo > 0 and any(k in sport_low for k in ("cycl", "bik", "ride", "vel")):
        intensity_factor = puissance_moy / float(ftp_velo)
        tss_est = ((duree_min * 60.0) * puissance_moy * intensity_factor) / (ftp_velo * 36.0)
        return round(max(1.0, tss_est), 1)

    if bpm_moy > 55:
        if not (30.0 <= fc_repos < fc_max - 40.0):
            fc_repos, fc_max = 52.0, 200.0
        hrr = max(0.25, min(1.0, (bpm_moy - fc_repos) / (fc_max - fc_repos)))
        trimp = duree_min * hrr * 0.64 * math.exp(1.92 * hrr)
        return round(max(1.0, trimp), 1)

    # Repli minimal si ni FC ni puissance (ex: natation en piscine sans capteur)
    facteur = 0.85 if "swim" in sport_low or "nat" in sport_low else 0.7
    return round(duree_min * facteur, 1)


def repartir_temps_zones(
    courbe: list[dict] | None, duree_min: float, bpm_moy: int, plafond_z2_bpm: int
) -> tuple[float, float]:
    """
    Répartit la durée de la séance entre « Z2 et en dessous » et « au-dessus de Z2 » (minutes).

    Chaque point de la courbe FC pèse l'écart de temps avec le point précédent. Un écart très
    supérieur au pas d'échantillonnage (pause de la montre) est plafonné à 3 pas (2 min minimum),
    puis les proportions sont appliquées à la durée de la séance : les deux temps totalisent toujours
    la durée, quelle que soit la longueur de la sortie (l'ancien plafond fixe de 2 min par écart
    sous-comptait les sorties de plus de 5 h, échantillonnées à ~150 points).
    Sans courbe exploitable : toute la durée est classée selon la FC moyenne.
    """
    duree = float(duree_min or 0.0)
    points: list[tuple[float, float]] = []
    for p in courbe or []:
        try:
            hr = float(p.get("hr") or 0)
            t = float(p.get("t"))
        except (TypeError, ValueError):
            continue
        if hr > 40:
            points.append((t, hr))

    if len(points) >= 5:
        ecarts = [max(0.0, points[i][0] - points[i - 1][0]) for i in range(1, len(points))]
        positifs = [e for e in ecarts if e > 0]
        pas_typique = statistics.median(positifs) if positifs else 0.0
        ecart_max = max(2.0, 3.0 * pas_typique)
        poids = [pas_typique] + [min(e, ecart_max) for e in ecarts]
        total = sum(poids)
        if total > 0:
            poids_z2 = sum(w for w, (_, hr) in zip(poids, points) if hr <= plafond_z2_bpm)
            base = duree if duree > 0 else total
            temps_z2 = round(base * poids_z2 / total, 1)
            return temps_z2, round(max(0.0, base - temps_z2), 1)

    if duree > 0 and int(bpm_moy or 0) > 0:
        if int(bpm_moy) <= plafond_z2_bpm:
            return round(duree, 1), 0.0
        return 0.0, round(duree, 1)
    return 0.0, 0.0


def recalculer_temps_z2_activites(conn: sqlite3.Connection, plafond_z2_bpm: int) -> int:
    """Recalcule temps_z2_min et temps_z3_plus_min des activités de la base selon le nouveau plafond Z2."""
    rows = conn.execute(
        "SELECT activity_id, duree_min, bpm_moy, courbe_json FROM activites"
    ).fetchall()

    nb_maj = 0
    for act_id, duree_min, bpm_moy, courbe_json in rows:
        courbe = json.loads(courbe_json) if courbe_json else []
        temps_z2, temps_z3_plus = repartir_temps_zones(courbe, duree_min, bpm_moy, plafond_z2_bpm)

        conn.execute(
            "UPDATE activites SET temps_z2_min = ?, temps_z3_plus_min = ? WHERE activity_id = ?",
            (temps_z2, temps_z3_plus, act_id),
        )
        nb_maj += 1

    return nb_maj


def _bornes_periode(date_ref: str | None, jours: int) -> tuple[str, str]:
    fin = date.fromisoformat((date_ref or date.today().isoformat())[:10])
    return (fin - timedelta(days=jours - 1)).isoformat(), fin.isoformat()


def estimer_fc_repos_reference(
    conn: sqlite3.Connection, date_ref: str | None = None, jours: int = 30
) -> dict:
    """
    FC de repos de référence (Karvonen, TRIMP, coach), sur les `jours` derniers jours.

    Garmin prend comme FC de repos la plus basse moyenne sur 30 min de la journée. Si la montre
    n'est pas portée la nuit, cette valeur est mesurée en journée et surestimée (souvent de 10 à 25 BPM).
    - Une nuit est « mesurée » quand le même jour a une HRV ou un score de sommeil : les nuits priment.
    - Sans nuit mesurée : quartile bas des relevés (un relevé de journée ne peut que surestimer).
    - Sans relevé : valeur par défaut.
    """
    debut, fin = _bornes_periode(date_ref, jours)
    rows = conn.execute(
        """
        SELECT fc_repos, hrv_nuit, score_sommeil FROM etat_physiologique
        WHERE fc_repos BETWEEN ? AND ? AND date_jour BETWEEN ? AND ?
        """,
        (FC_REPOS_MIN_PLAUSIBLE, FC_REPOS_MAX_PLAUSIBLE, debut, fin),
    ).fetchall()
    releves = [int(r[0]) for r in rows]
    nuits = [int(r[0]) for r in rows if r[1] is not None or r[2] is not None]

    if nuits:
        valeur = statistics.median(nuits)
        methode = f"médiane de {len(nuits)} nuit(s) mesurée(s) sur {jours} j"
    elif len(releves) >= 3:
        valeur = statistics.quantiles(releves, n=4, method="inclusive")[0]
        methode = f"quartile bas de {len(releves)} relevés de journée sur {jours} j, aucune nuit mesurée"
    elif releves:
        valeur = min(releves)
        methode = f"plus bas de {len(releves)} relevé(s) de journée sur {jours} j"
    else:
        valeur = FC_REPOS_PAR_DEFAUT
        methode = f"valeur par défaut, aucun relevé sur {jours} j"

    return {
        "fc_repos_bpm": int(round(valeur)),
        "methode": methode,
        "nb_releves": len(releves),
        "nb_nuits": len(nuits),
    }


def estimer_fc_max(conn: sqlite3.Connection, date_ref: str | None = None, jours: int = 365) -> dict:
    """
    FC max estimée à partir des séances de course et de vélo des `jours` derniers jours.

    - FC max de chaque séance (mesure Garmin à pleine résolution), retenue si la courbe la confirme
      (au plus 8 BPM au-dessus de son 98e centile) ; sinon pic isolé (artefact) : le 98e centile la remplace.
    - La FC max retenue est la 2e plus haute des séances : une seule valeur aberrante ne suffit pas.
    """
    debut, fin = _bornes_periode(date_ref, jours)
    rows = conn.execute(
        "SELECT date_act, sport, bpm_max, courbe_json FROM activites WHERE substr(date_act, 1, 10) BETWEEN ? AND ?",
        (debut, fin),
    ).fetchall()

    candidats: list[tuple[int, str, str]] = []
    for date_act, sport, bpm_max, courbe_json in rows:
        sport_low = (sport or "").lower()
        if not any(k in sport_low for k in _SPORTS_FC_MAX):
            continue
        try:
            pts = json.loads(courbe_json) if courbe_json else []
        except (TypeError, ValueError):
            pts = []
        hrs = sorted(int(p["hr"]) for p in pts if p.get("hr") and 50 <= int(p["hr"]) <= 225)
        fc_max_seance = int(bpm_max or 0)
        if len(hrs) >= 15:
            p98 = hrs[min(len(hrs) - 1, int(len(hrs) * 0.98))]
            valeur = fc_max_seance if 0 < fc_max_seance <= min(225, p98 + 8) else p98
        elif 140 <= fc_max_seance <= 220:
            valeur = fc_max_seance
        else:
            continue
        candidats.append((valeur, str(date_act or "")[:10], sport or ""))

    candidats.sort(reverse=True)
    if len(candidats) >= 2:
        valeur, date_seance, sport_seance = candidats[1]
        methode = f"2e plus haute FC max de {len(candidats)} séances course/vélo sur 12 mois"
    elif candidats:
        valeur, date_seance, sport_seance = candidats[0]
        methode = "FC max de l'unique séance course/vélo disponible"
    else:
        valeur, date_seance, sport_seance = FC_MAX_PAR_DEFAUT, "", ""
        methode = "valeur par défaut, aucune séance course/vélo exploitable"

    return {
        "fc_max_bpm": int(valeur),
        "methode": methode,
        "nb_seances": len(candidats),
        "seance_reference": {"date": date_seance, "sport": sport_seance} if date_seance else None,
    }


def calculer_z2_automatique(conn: sqlite3.Connection, date_ref: str | None = None) -> dict:
    """Calcule automatiquement le plafond Z2 (Karvonen 68 % FCR) à partir des données locales du site."""
    repos = estimer_fc_repos_reference(conn, date_ref)
    fc_max_info = estimer_fc_max(conn, date_ref)
    fc_repos = repos["fc_repos_bpm"]
    fc_max = fc_max_info["fc_max_bpm"]

    plafond_karvonen = int(round(fc_repos + PART_FCR_PLAFOND_Z2 * (fc_max - fc_repos)))
    plafond_final = max(125, min(175, plafond_karvonen))

    return {
        "plafond_z2_bpm": plafond_final,
        "fc_repos_bpm": fc_repos,
        "nb_mesures_fc_repos": repos["nb_releves"],
        "nb_nuits_fc_repos": repos["nb_nuits"],
        "methode_fc_repos": repos["methode"],
        "fc_max_estimee_bpm": fc_max,
        "methode_fc_max": fc_max_info["methode"],
        "seance_fc_max": fc_max_info["seance_reference"],
        "detail_calcul": (
            f"Karvonen 68 % FCR : FC repos {fc_repos} BPM ({repos['methode']}), "
            f"FC max {fc_max} BPM ({fc_max_info['methode']}) → {plafond_final} BPM (site uniquement)"
        ),
    }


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