"""
Conversion d'un fichier FIT décodé (services.fit_decoder) en séance de l'application.

La séance a exactement les champs d'une séance Garmin (services.garmin_service.collecter_telemetrie_activite) :
la base, les graphiques et les coachs la traitent de la même façon, quelle que soit la montre (COROS aujourd'hui).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from core.database import sec_to_pace
from core.utils import canoniser_discipline
from services.fit_decoder import FitInvalide, fit_vers_datetime
from services.metrics_service import (
    FC_MAX_PAR_DEFAUT,
    calculer_decouplage_aerobie,
    estimer_charge_si_absente,
    repartir_temps_zones,
)

MAX_POINTS_COURBE = 150
# Zones cardiaques par défaut (en % de la FC max, comme les zones par défaut des montres) si le fichier n'a pas les siennes
PCT_ZONES_FC_DEFAUT = (0.50, 0.60, 0.70, 0.80, 0.90)
# Écart maximal compté entre deux points pour le temps par zone : au-delà, la montre était en pause
ECART_MAX_POINTS_S = 10
_INTENSITES_TOUR = {0: "ACTIVE", 1: "REST", 2: "WARMUP", 3: "COOLDOWN", 4: "RECOVERY", 5: "INTERVAL", 6: "OTHER"}
LIBELLES_DISCIPLINE = {
    "course": "Course à pied",
    "velo": "Vélo",
    "natation": "Natation",
    "renfo": "Renforcement",
    "brick": "Enchaînement",
    "competition": "Compétition",
}


def type_sport_fit(sport: int | None, sous_sport: int | None) -> str:
    """Sport FIT -> type d'activité au format Garmin (« running », « lap_swimming »...), compris par toute l'application."""
    if sport == 1:
        return {1: "treadmill_running", 3: "trail_running", 4: "track_running"}.get(sous_sport, "running")
    if sport == 2:
        return {
            5: "indoor_cycling", 6: "indoor_cycling", 7: "road_biking", 8: "mountain_biking", 11: "cyclocross",
            58: "virtual_ride",
        }.get(sous_sport, "cycling")
    if sport == 5:
        return "open_water_swimming" if sous_sport == 18 else "lap_swimming"
    if sport in (4, 10):  # appareil de fitness / entraînement
        return {
            20: "strength_training", 5: "indoor_cycling", 6: "indoor_cycling", 1: "treadmill_running",
            14: "indoor_rowing",
        }.get(sous_sport, "indoor_cardio")
    return {3: "transition", 11: "walking", 15: "rowing", 17: "hiking", 18: "multi_sport"}.get(sport, "other")


def _premier(*valeurs: Any) -> Any:
    return next((v for v in valeurs if v is not None), None)


def _date_locale(session: dict, activite: dict, records: list[dict]) -> datetime:
    """Heure locale de départ : décalage du message « activity » s'il existe, sinon fuseau de cet ordinateur."""
    debut = _premier(session.get("start_time"), records[0].get("timestamp") if records else None,
                     session.get("timestamp"))
    if debut is None:
        raise FitInvalide("Fichier FIT sans heure de départ.")
    debut_utc = fit_vers_datetime(debut)
    ts, ts_local = activite.get("timestamp"), activite.get("local_timestamp")
    if ts is not None and ts_local is not None and abs(ts_local - ts) <= 14 * 3600:
        return debut_utc.replace(tzinfo=None) + timedelta(seconds=ts_local - ts)
    return debut_utc.astimezone().replace(tzinfo=None)


def _cadence(cadence: float | None, fraction: float | None, canon: str) -> int:
    """Cadence moyenne ; en course, le FIT compte les foulées d'une jambe : la montre affiche le double (pas/min)."""
    if not cadence:
        return 0
    valeur = float(cadence) + float(fraction or 0.0)
    if canon == "course" and valeur < 120:
        valeur *= 2
    return int(round(valeur))


def _puissance_normalisee(records: list[dict]) -> int:
    """Puissance normalisée (moyenne glissante 30 s, puissance 4) quand le fichier ne la donne pas."""
    puissances = [float(r.get("power") or 0) for r in records if r.get("timestamp") is not None]
    if len(puissances) < 300 or sum(1 for p in puissances if p > 0) < 150:
        return 0
    glissantes = []
    cumul = sum(puissances[:30])
    glissantes.append(cumul / 30.0)
    for i in range(30, len(puissances)):
        cumul += puissances[i] - puissances[i - 30]
        glissantes.append(cumul / 30.0)
    return int(round((sum(p ** 4 for p in glissantes) / len(glissantes)) ** 0.25))


def _courbe(records: list[dict], max_points: int = MAX_POINTS_COURBE) -> list[dict]:
    """Courbe échantillonnée au format de l'application : t (min), hr, pwr, vit_kmh, ele."""
    points = [r for r in records if r.get("timestamp") is not None]
    if not points:
        return []
    t0 = points[0]["timestamp"]
    pas = max(1, len(points) // max_points)
    courbe = []
    for r in points[::pas]:
        vitesse = _premier(r.get("enhanced_speed"), r.get("speed"))
        altitude = _premier(r.get("enhanced_altitude"), r.get("altitude"))
        courbe.append({
            "t": round((r["timestamp"] - t0) / 60.0, 2),
            "hr": int(round(r["heart_rate"])) if r.get("heart_rate") else None,
            "pwr": int(round(r["power"])) if r.get("power") else 0,
            "vit_kmh": round(float(vitesse) * 3.6, 2) if vitesse else 0.0,
            "ele": round(float(altitude), 1) if altitude is not None else None,
        })
    return courbe


def _zones_fc(fit: dict, records: list[dict], fc_max_ref: float) -> list[dict]:
    """Temps par zone cardiaque : zones enregistrées par la montre, sinon calculées sur la FC max de l'athlète."""
    for tiz in fit.get("time_in_zone") or []:
        temps = tiz.get("time_in_hr_zone")
        bornes = tiz.get("hr_zone_high_boundary")
        if tiz.get("reference_mesg") != 18 or not isinstance(temps, list) or not isinstance(bornes, list):
            continue
        if len(temps) != len(bornes) or len(temps) < 2:
            continue
        # La zone 0 (sous la zone 1) n'est pas affichée, comme sur les montres
        return [
            {"zone": f"Z{i}", "seuil_bas": int(bornes[i - 1] or 0) + 1, "minutes": round(float(temps[i] or 0) / 60.0, 1)}
            for i in range(1, len(temps))
        ]

    seuils = [int(round(p * fc_max_ref)) for p in PCT_ZONES_FC_DEFAUT]
    secondes = [0.0] * len(seuils)
    points = [r for r in records if r.get("timestamp") is not None and r.get("heart_rate")]
    if len(points) < 2:
        return []
    for courant, suivant in zip(points, points[1:]):
        ecart = min(max(0.0, float(suivant["timestamp"] - courant["timestamp"])), ECART_MAX_POINTS_S)
        zone = next((i for i in range(len(seuils) - 1, -1, -1) if courant["heart_rate"] >= seuils[i]), None)
        if zone is not None:
            secondes[zone] += ecart
    return [
        {"zone": f"Z{i + 1}", "seuil_bas": seuils[i], "minutes": round(secondes[i] / 60.0, 1)}
        for i in range(len(seuils))
    ]


def _tours(laps: list[dict], canon: str) -> tuple[list[dict], list[float]]:
    tours, contacts = [], []
    for idx, lap in enumerate(laps, start=1):
        dist_km = round(float(lap.get("total_distance") or 0.0) / 1000.0, 3)  # au mètre près (longueurs de 25 m)
        duree_s = float(_premier(lap.get("total_timer_time"), lap.get("total_elapsed_time")) or 0.0)
        contact = round(float(lap.get("avg_stance_time") or 0.0), 1)
        if contact > 0:
            contacts.append(contact)
        allure = "-"
        if dist_km > 0 and duree_s > 0:
            allure = (
                f"{sec_to_pace(duree_s / (dist_km * 10.0))}/100m" if canon == "natation"
                else f"{sec_to_pace(duree_s / dist_km)}/km"
            )
        tours.append({
            "tour": idx,
            "type": _INTENSITES_TOUR.get(lap.get("intensity"), "ACTIVE"),
            "distance_km": dist_km,
            "duree_min": round(duree_s / 60.0, 2),
            "allure": allure,
            "bpm_moy": int(round(lap.get("avg_heart_rate") or 0)),
            "bpm_max": int(round(lap.get("max_heart_rate") or 0)),
            "puissance_w": int(round(lap.get("avg_power") or 0)),
            "cadence": _cadence(lap.get("avg_cadence"), lap.get("avg_fractional_cadence"), canon),
            "gct_ms": contact if contact > 0 else None,
        })
    return tours, contacts


def _swolf(longueurs: list[dict]) -> int:
    """SWOLF moyen (temps + mouvements par longueur) des longueurs nagées."""
    valeurs = [
        float(l["total_timer_time"]) + float(l["total_strokes"])
        for l in longueurs
        if l.get("length_type") in (None, 1) and l.get("total_timer_time") and l.get("total_strokes") is not None
    ]
    return int(round(sum(valeurs) / len(valeurs))) if valeurs else 0


def _somme(sessions: list[dict], cle: str) -> float:
    return sum(float(s.get(cle) or 0.0) for s in sessions)


def _moyenne_ponderee(sessions: list[dict], cle: str) -> float:
    """Moyenne des séances (multisport) pondérée par leur durée, sur celles qui ont la mesure."""
    paires = [(float(s[cle]), float(s.get("total_timer_time") or 0.0)) for s in sessions if s.get(cle)]
    poids = sum(p for _, p in paires)
    if not paires:
        return 0.0
    return sum(v * p for v, p in paires) / poids if poids > 0 else paires[0][0]


def activite_depuis_fit(fit: dict, profil: dict | None = None, nom_seance: str | None = None) -> dict:
    """Séance de l'application tirée d'un fichier FIT décodé (mêmes clés que la collecte Garmin)."""
    sessions = fit.get("sessions") or []
    if not sessions:
        raise FitInvalide("Le fichier FIT ne contient aucune séance.")
    profil = profil or {}
    plafond_z2 = int(profil.get("plafond_z2_bpm") or 149)
    ftp_velo = int(profil.get("ftp_velo_w") or 220)
    estimation_fc = profil.get("estimation_z2_auto") or {}
    fc_repos_ref = float(estimation_fc.get("fc_repos_bpm") or 52.0)
    fc_max_ref = float(estimation_fc.get("fc_max_estimee_bpm") or FC_MAX_PAR_DEFAUT)

    records = fit.get("records") or []
    s0 = sessions[0]
    sports = {type_sport_fit(s.get("sport"), s.get("sub_sport")) for s in sessions if s.get("sport") != 3}
    sport = sports.pop() if len(sports) == 1 else ("multi_sport" if len(sessions) > 1 else
                                                    type_sport_fit(s0.get("sport"), s0.get("sub_sport")))
    canon = canoniser_discipline(sport)
    depart = _date_locale(s0, fit.get("activity") or {}, records)

    duree_s = sum(float(_premier(s.get("total_timer_time"), s.get("total_elapsed_time")) or 0.0) for s in sessions)
    duree_min = round(duree_s / 60.0, 2)
    distance_km = round(_somme(sessions, "total_distance") / 1000.0, 2)
    bpm_moy = int(round(_moyenne_ponderee(sessions, "avg_heart_rate")))
    bpm_max = int(round(max((float(s.get("max_heart_rate") or 0) for s in sessions), default=0.0)))
    if not bpm_moy:
        fcs = [float(r["heart_rate"]) for r in records if r.get("heart_rate")]
        bpm_moy = int(round(sum(fcs) / len(fcs))) if fcs else 0
        bpm_max = bpm_max or (int(max(fcs)) if fcs else 0)

    puissance_moy = int(round(_moyenne_ponderee(sessions, "avg_power")))
    np_watts = int(round(_moyenne_ponderee(sessions, "normalized_power")))
    if not np_watts and puissance_moy and canon == "velo":
        np_watts = _puissance_normalisee(records)
    variability_index = round(np_watts / puissance_moy, 2) if (puissance_moy > 0 and np_watts > 0) else 0.0

    cadence_moy = _cadence(s0.get("avg_cadence"), s0.get("avg_fractional_cadence"), canon)
    if not cadence_moy:
        # Cadence absente du résumé de la séance : moyenne des points enregistrés (hors arrêts, cadence nulle)
        cadences = [float(r["cadence"]) for r in records if r.get("cadence")]
        cadence_moy = _cadence(sum(cadences) / len(cadences), None, canon) if cadences else 0

    tss = round(_somme(sessions, "training_stress_score"), 1)
    training_load = tss if tss > 0 else (
        estimer_charge_si_absente(duree_min, bpm_moy, puissance_moy, ftp_velo, sport, fc_repos_ref, fc_max_ref)
        if duree_min > 0 else 0.0
    )

    courbe = _courbe(records)
    temps_z2_min, temps_z3_plus_min = repartir_temps_zones(courbe, duree_min, bpm_moy, plafond_z2)
    tours, contacts = _tours(fit.get("laps") or [], canon)

    dynamiques: dict[str, float] = {}
    if s0.get("avg_stance_time"):
        dynamiques["temps_contact_sol_ms"] = round(float(s0["avg_stance_time"]), 1)
    if len(contacts) >= 4:
        milieu = len(contacts) // 2
        dynamiques["derive_contact_sol_ms"] = round(
            sum(contacts[milieu:]) / len(contacts[milieu:]) - sum(contacts[:milieu]) / milieu, 1
        )
    if s0.get("avg_vertical_oscillation"):
        dynamiques["oscillation_verticale_cm"] = round(float(s0["avg_vertical_oscillation"]) / 10.0, 1)
    if s0.get("avg_step_length"):
        dynamiques["longueur_foulee_m"] = round(float(s0["avg_step_length"]) / 1000.0, 2)
    respiration = _premier(s0.get("enhanced_avg_respiration_rate"), s0.get("avg_respiration_rate"))
    if respiration:
        dynamiques["respiration_rpm"] = round(float(respiration), 1)

    return {
        "date_act": depart.date().isoformat(),
        "sport": sport,
        "nom_seance": (nom_seance or "").strip() or LIBELLES_DISCIPLINE.get(canon, "Séance"),
        "distance_km": distance_km,
        "duree_min": duree_min,
        "bpm_moy": bpm_moy,
        "bpm_max": bpm_max,
        "temps_z2_min": temps_z2_min,
        "temps_z3_plus_min": temps_z3_plus_min,
        "decouplage_pct": calculer_decouplage_aerobie(courbe, sport),
        "puissance_moy": puissance_moy,
        "np_watts": np_watts,
        "variability_index": variability_index,
        "cadence_moy": cadence_moy,
        "te_aerobie": round(float(s0.get("total_training_effect") or 0.0), 1),
        "te_anaerobie": round(float(s0.get("total_anaerobic_training_effect") or 0.0), 1),
        "training_load": round(float(training_load), 1),
        "tss": tss,
        "denivele_pos": int(round(_somme(sessions, "total_ascent"))),
        "swolf": _swolf(fit.get("lengths") or []),
        "dynamiques": dynamiques,
        "laps": tours,
        "zones_fc": _zones_fc(fit, records, fc_max_ref),
        "courbe": courbe,
        "source_donnees": "fit",
    }
