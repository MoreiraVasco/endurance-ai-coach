import math
import os
import re
from datetime import date, datetime, timedelta
from garminconnect import Garmin
import config
from database import (
    get_connection,
    get_profil_athlete,
    sauvegarder_etat_physiologique,
    sec_to_pace,
)

from typing import Any, Dict, List, Optional

TOKEN_DIR = (
    getattr(config, "TOKENSTORE", None)
    or getattr(config, "GARMIN_TOKEN_DIR", None)
    or ".garmin_tokens"
)


def connecter_garmin() -> Garmin:
    """Authentifie et retourne un client Garmin Connect (avec réutilisation du jeton local)."""
    if os.path.isdir(TOKEN_DIR):
        try:
            garmin = Garmin()
            garmin.login(TOKEN_DIR)
            return garmin
        except Exception:
            pass

    email = getattr(config, "GARMIN_EMAIL", "")
    password = getattr(config, "GARMIN_PASSWORD", "")
    if not email or not password:
        raise ValueError("GARMIN_EMAIL ou GARMIN_PASSWORD manquant dans config.py.")

    garmin = Garmin(email, password)
    garmin.login()

    try:
        os.makedirs(TOKEN_DIR, exist_ok=True)
        if hasattr(garmin, "garth") and hasattr(garmin.garth, "dump"):
            garmin.garth.dump(TOKEN_DIR)
        elif hasattr(garmin, "client") and hasattr(garmin.client, "dump"):
            garmin.client.dump(TOKEN_DIR)
    except Exception:
        pass

    return garmin


def obtenir_lundi_semaine(date_ref: date | None = None) -> date:
    """
    Retourne le lundi de la semaine cible :
    - Lundi à Vendredi : lundi de la semaine en cours
    - Samedi ou Dimanche : lundi de la semaine suivante
    """
    ref = date_ref or datetime.now().date()
    if ref.weekday() >= 5:
        return ref + timedelta(days=(7 - ref.weekday()))
    return ref - timedelta(days=ref.weekday())


def calculer_date_seance(jour_fr: str, date_ref: date | None = None) -> str:
    """Convertit un nom de jour français ('Lundi'..'Dimanche') en date ISO 'YYYY-MM-DD'."""
    lundi = obtenir_lundi_semaine(date_ref)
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


def _extraire_courbe_telemetrique(details_bruts: dict, max_points: int = 150) -> list[dict]:
    """Extrait et échantillonne la courbe temporelle (FC, puissance, vitesse, altitude)."""
    descriptors = details_bruts.get("metricDescriptors") or []
    metrics_list = details_bruts.get("activityDetailMetrics") or []
    if not descriptors or not metrics_list:
        return []

    index_map: dict[str, int] = {}
    for desc in descriptors:
        key = desc.get("key")
        idx = desc.get("metricsIndex")
        if key is not None and idx is not None:
            index_map[key] = int(idx)

    idx_time = index_map.get("sumElapsedDuration")
    if idx_time is None:
        idx_time = index_map.get("sumDuration")
    idx_ts = index_map.get("directTimestamp")
    idx_hr = index_map.get("directHeartRate")
    idx_pwr = index_map.get("directPower")
    idx_spd = index_map.get("directSpeed")
    idx_ele = index_map.get("directElevation")

    pas = max(1, len(metrics_list) // max_points)
    t0_ms = None
    courbe: list[dict] = []

    for i in range(0, len(metrics_list), pas):
        vals = (metrics_list[i] or {}).get("metrics") or []
        if not vals:
            continue

        t_min = None
        if idx_time is not None and idx_time < len(vals) and vals[idx_time] is not None:
            t_min = round(float(vals[idx_time]) / 60.0, 2)
        elif idx_ts is not None and idx_ts < len(vals) and vals[idx_ts] is not None:
            ts_val = float(vals[idx_ts])
            if t0_ms is None:
                t0_ms = ts_val
            t_min = round((ts_val - t0_ms) / 60000.0, 2)
        else:
            t_min = round(i * 0.5, 2)

        hr = (
            int(round(float(vals[idx_hr])))
            if (idx_hr is not None and idx_hr < len(vals) and vals[idx_hr] is not None)
            else None
        )
        pwr = (
            int(round(float(vals[idx_pwr])))
            if (idx_pwr is not None and idx_pwr < len(vals) and vals[idx_pwr] is not None)
            else 0
        )
        vit_kmh = (
            round(float(vals[idx_spd]) * 3.6, 2)
            if (idx_spd is not None and idx_spd < len(vals) and vals[idx_spd] is not None)
            else 0.0
        )
        ele = (
            round(float(vals[idx_ele]), 1)
            if (idx_ele is not None and idx_ele < len(vals) and vals[idx_ele] is not None)
            else None
        )

        courbe.append({
            "t": t_min,
            "hr": hr,
            "pwr": pwr,
            "vit_kmh": vit_kmh,
            "ele": ele,
        })

    return courbe


def _calculer_decouplage_brut(courbe: list[dict], sport: str) -> float:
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


def _estimer_charge_si_absente(
    duree_min: float,
    bpm_moy: int,
    puissance_moy: int,
    ftp_velo: int,
    sport: str,
) -> float:
    """
    Calcule une charge physiologique (Banister TRIMP ou TSS puissance) lorsque Garmin
    n'exporte pas activityTrainingLoad (ex: BODY BIKE, piscine sans ceinture cardio).
    """
    if duree_min <= 0:
        return 0.0

    sport_low = (sport or "").lower()
    if puissance_moy > 0 and ftp_velo > 0 and any(k in sport_low for k in ("cycl", "bik", "ride", "vel")):
        intensity_factor = puissance_moy / float(ftp_velo)
        tss_est = ((duree_min * 60.0) * puissance_moy * intensity_factor) / (ftp_velo * 36.0)
        return round(max(1.0, tss_est), 1)

    if bpm_moy > 55:
        fc_repos = 52.0
        fc_max = 200.0
        hrr = max(0.25, min(1.0, (bpm_moy - fc_repos) / (fc_max - fc_repos)))
        trimp = duree_min * hrr * 0.64 * math.exp(1.92 * hrr)
        return round(max(1.0, trimp), 1)

    # Repli minimal si ni FC ni puissance (ex: natation en piscine sans capteur)
    facteur = 0.85 if "swim" in sport_low or "nat" in sport_low else 0.7
    return round(duree_min * facteur, 1)


def collecter_telemetrie_activite(
    garmin: Garmin, act_id: str, resume: dict, profil: dict | None = None
) -> dict:
    """Récupère l'intégralité des métriques, splits, zones FC et courbes d'une activité Garmin."""
    if profil is None:
        with get_connection() as conn:
            profil = get_profil_athlete(conn)
    plafond_z2 = int(profil.get("plafond_z2_bpm") or 149)
    ftp_velo = int(profil.get("ftp_velo_w") or 220)

    full_act = {}
    try:
        full_act = garmin.get_activity(act_id) or {}
    except Exception:
        full_act = {}

    summary = full_act.get("summaryDTO") or resume or {}
    act_type = (
        full_act.get("activityTypeDTO")
        or full_act.get("activityType")
        or resume.get("activityType")
        or {}
    )

    sport = str(act_type.get("typeKey") or resume.get("sport") or "inconnu")
    nom_seance = str(
        full_act.get("activityName")
        or resume.get("activityName")
        or sport
    )
    start_local = str(
        full_act.get("startTimeLocal")
        or summary.get("startTimeLocal")
        or resume.get("startTimeLocal")
        or datetime.now().strftime("%Y-%m-%d")
    )
    date_act = start_local[:10]

    distance_m = float(summary.get("distance") or resume.get("distance") or 0.0)
    duree_sec = float(summary.get("duration") or resume.get("duration") or 0.0)
    distance_km = round(distance_m / 1000.0, 2)
    duree_min = round(duree_sec / 60.0, 2)

    bpm_moy = int(round(float(summary.get("averageHR") or resume.get("averageHR") or 0)))
    bpm_max = int(round(float(summary.get("maxHR") or resume.get("maxHR") or 0)))

    puissance_moy = int(round(float(summary.get("averagePower") or resume.get("averagePower") or 0)))
    np_watts = int(round(float(summary.get("normalizedPower") or resume.get("normPower") or 0)))
    variability_index = (
        round(np_watts / puissance_moy, 2)
        if (puissance_moy > 0 and np_watts > 0)
        else 0.0
    )

    cadence_raw = float(
        summary.get("averageRunCadence")
        or summary.get("averageBikingCadence")
        or summary.get("averageSwimCadence")
        or resume.get("averageRunningCadenceInStepsPerMinute")
        or resume.get("averageBikingCadenceInRevPerMinute")
        or 0.0
    )
    cadence_moy = int(round(cadence_raw))

    te_aerobie = round(float(summary.get("trainingEffect") or resume.get("aerobicTrainingEffect") or 0.0), 1)
    te_anaerobie = round(float(summary.get("anaerobicTrainingEffect") or resume.get("anaerobicTrainingEffect") or 0.0), 1)
    training_load = round(
        float(
            summary.get("activityTrainingLoad")
            or summary.get("trainingLoad")
            or summary.get("aerobicTrainingLoad")
            or resume.get("activityTrainingLoad")
            or resume.get("trainingLoad")
            or 0.0
        ),
        1,
    )
    tss = round(float(summary.get("trainingStressScore") or resume.get("trainingStressScore") or 0.0), 1)
    if training_load <= 0.0 and tss > 0.0:
        training_load = tss
    if training_load <= 0.0 and duree_min > 0.0:
        training_load = _estimer_charge_si_absente(duree_min, bpm_moy, puissance_moy, ftp_velo, sport)

    denivele_pos = int(round(float(summary.get("elevationGain") or resume.get("elevationGain") or 0)))
    swolf = int(round(float(summary.get("averageSwolf") or resume.get("averageSwolf") or 0)))

    courbe: list[dict] = []
    try:
        details_bruts = garmin.get_activity_details(act_id) or {}
        courbe = _extraire_courbe_telemetrique(details_bruts)
    except Exception:
        courbe = []

    zones_fc: list[dict] = []
    try:
        zones_raw = garmin.get_activity_hr_in_timezones(act_id) or []
        for z in zones_raw:
            secs = float(z.get("secsInZone") or 0.0)
            zones_fc.append({
                "zone": f"Z{z.get('zoneNumber', '?')}",
                "seuil_bas": int(z.get("zoneLowBoundary") or 0),
                "minutes": round(secs / 60.0, 1),
            })
    except Exception:
        zones_fc = []

    temps_z2_min = 0.0
    temps_z3_plus_min = 0.0
    pts_hr = [p for p in courbe if p.get("hr") and p["hr"] > 40]
    if len(pts_hr) >= 5:
        t_prev = None
        for p in pts_hr:
            t_cur = float(p["t"] or 0.0)
            dt = 0.0 if t_prev is None else max(0.0, min(2.0, t_cur - t_prev))
            t_prev = t_cur
            if p["hr"] <= plafond_z2:
                temps_z2_min += dt
            else:
                temps_z3_plus_min += dt
        temps_z2_min = round(temps_z2_min, 1)
        temps_z3_plus_min = round(temps_z3_plus_min, 1)
    elif duree_min > 0 and bpm_moy > 0:
        if bpm_moy <= plafond_z2:
            temps_z2_min = round(duree_min, 1)
        else:
            temps_z3_plus_min = round(duree_min, 1)

    laps: list[dict] = []
    gct_laps: list[float] = []
    try:
        splits_raw = garmin.get_activity_splits(act_id) or {}
        lap_dtos = splits_raw.get("lapDTOs") or []
        for idx_lap, lap in enumerate(lap_dtos, start=1):
            l_dist_km = round(float(lap.get("distance") or 0.0) / 1000.0, 2)
            l_dur_sec = float(lap.get("duration") or 0.0)
            l_dur_min = round(l_dur_sec / 60.0, 2)
            l_hr_moy = int(round(float(lap.get("averageHR") or 0)))
            l_hr_max = int(round(float(lap.get("maxHR") or 0)))
            l_pwr = int(round(float(lap.get("averagePower") or 0)))
            l_cad = int(round(float(lap.get("averageRunCadence") or lap.get("averageBikingCadence") or 0)))
            l_gct = round(float(lap.get("groundContactTime") or 0.0), 1)
            if l_gct > 0:
                gct_laps.append(l_gct)

            allure_str = "-"
            if l_dist_km > 0 and l_dur_sec > 0:
                if "swim" in sport.lower():
                    sec_100m = l_dur_sec / (l_dist_km * 10.0)
                    allure_str = f"{sec_to_pace(sec_100m)}/100m"
                else:
                    sec_km = l_dur_sec / l_dist_km
                    allure_str = f"{sec_to_pace(sec_km)}/km"

            laps.append({
                "tour": idx_lap,
                "type": str(lap.get("intensityType") or "ACTIVE"),
                "distance_km": l_dist_km,
                "duree_min": l_dur_min,
                "allure": allure_str,
                "bpm_moy": l_hr_moy,
                "bpm_max": l_hr_max,
                "puissance_w": l_pwr,
                "cadence": l_cad,
                "gct_ms": l_gct if l_gct > 0 else None,
            })
    except Exception:
        laps = []

    dynamiques: dict = {}
    gct_moy = summary.get("groundContactTime")
    if gct_moy:
        dynamiques["temps_contact_sol_ms"] = round(float(gct_moy), 1)
    if len(gct_laps) >= 4:
        mil = len(gct_laps) // 2
        gct_1 = sum(gct_laps[:mil]) / mil
        gct_2 = sum(gct_laps[mil:]) / len(gct_laps[mil:])
        dynamiques["derive_contact_sol_ms"] = round(gct_2 - gct_1, 1)

    osc_vert = summary.get("verticalOscillation")
    if osc_vert:
        dynamiques["oscillation_verticale_cm"] = round(float(osc_vert) / 10.0 if float(osc_vert) > 30 else float(osc_vert), 1)

    stride_len = summary.get("strideLength")
    if stride_len:
        dynamiques["longueur_foulee_m"] = round(float(stride_len) / 100.0 if float(stride_len) > 10 else float(stride_len), 2)

    resp_rate = summary.get("averageRespirationRate")
    if resp_rate:
        dynamiques["respiration_rpm"] = round(float(resp_rate), 1)

    decouplage_pct = _calculer_decouplage_brut(courbe, sport)

    return {
        "date_act": date_act,
        "sport": sport,
        "nom_seance": nom_seance,
        "distance_km": distance_km,
        "duree_min": duree_min,
        "bpm_moy": bpm_moy,
        "bpm_max": bpm_max,
        "temps_z2_min": temps_z2_min,
        "temps_z3_plus_min": temps_z3_plus_min,
        "decouplage_pct": decouplage_pct,
        "puissance_moy": puissance_moy,
        "np_watts": np_watts,
        "variability_index": variability_index,
        "cadence_moy": cadence_moy,
        "te_aerobie": te_aerobie,
        "te_anaerobie": te_anaerobie,
        "training_load": training_load,
        "tss": tss,
        "denivele_pos": denivele_pos,
        "swolf": swolf,
        "dynamiques": dynamiques,
        "laps": laps,
        "zones_fc": zones_fc,
        "courbe": courbe,
    }


def synchroniser_etat_physiologique(
    garmin: Garmin, dates_supplementaires: set[str] | None = None
) -> None:
    """Met à jour HRV, FC de repos (<= 72 BPM), sommeil et Training Readiness sur 7 jours."""
    aujourd_hui = datetime.now().date()
    jours_cibles = {
        (aujourd_hui - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)
    }
    if dates_supplementaires:
        for d in dates_supplementaires:
            if d:
                jours_cibles.add(d[:10])

    with get_connection() as conn:
        conn.execute("UPDATE etat_physiologique SET fc_repos = NULL WHERE fc_repos > 72")
        for jour in sorted(jours_cibles):
            hrv_val = None
            rhr_val = None
            sleep_val = None
            readiness_val = None
            bb_val = None

            try:
                rhr_data = garmin.get_rhr_day(jour) or {}
                rhr_list = (
                    rhr_data.get("allMetrics", {})
                    .get("metricsMap", {})
                    .get("WELLNESS_RESTING_HEART_RATE", [])
                )
                if rhr_list and rhr_list[0].get("value") is not None:
                    candidat = int(round(float(rhr_list[0]["value"])))
                    if 35 <= candidat <= 72:
                        rhr_val = candidat
            except Exception:
                pass

            try:
                hrv_data = garmin.get_hrv_data(jour) or {}
                summary = hrv_data.get("hrvSummary") or {}
                if summary.get("lastNightAvg") is not None:
                    hrv_val = int(round(float(summary["lastNightAvg"])))
            except Exception:
                pass

            try:
                sleep_data = garmin.get_sleep_data(jour) or {}
                daily_sleep = sleep_data.get("dailySleepDTO") or {}
                score = (daily_sleep.get("sleepScores") or {}).get("overall", {}).get("value")
                if score is not None:
                    sleep_val = int(round(float(score)))
                if sleep_data.get("bodyBatteryChange") is not None:
                    bb_val = int(round(float(sleep_data["bodyBatteryChange"])))
            except Exception:
                pass

            try:
                tr_data = garmin.get_training_readiness(jour)
                if isinstance(tr_data, list) and tr_data:
                    score_tr = tr_data[0].get("score")
                    if score_tr is not None:
                        readiness_val = int(round(float(score_tr)))
                elif isinstance(tr_data, dict) and tr_data.get("score") is not None:
                    readiness_val = int(round(float(tr_data["score"])))
            except Exception:
                pass

            if any(v is not None for v in (hrv_val, rhr_val, sleep_val, readiness_val, bb_val)):
                sauvegarder_etat_physiologique(
                    conn, jour, hrv_val, rhr_val, sleep_val, readiness_val, bb_val
                )


def _extraire_json_reponse(resp) -> dict:
    """Extrait un dictionnaire JSON quelle que soit la classe de réponse HTTP retournée."""
    if resp is None:
        return {}
    if isinstance(resp, dict):
        return resp
    if hasattr(resp, "text") and not (resp.text or "").strip():
        return {}
    if hasattr(resp, "json"):
        try:
            data = resp.json()
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def _post_garmin_api(garmin: Garmin, endpoint: str, payload: dict) -> dict:
    """Envoie une requête POST authentifiée à Garmin Connect (compatible toutes versions garminconnect)."""
    if endpoint == "/workout-service/workout" and hasattr(garmin, "upload_workout"):
        res = garmin.upload_workout(payload)
        if isinstance(res, dict) and res.get("workoutId"):
            return res

    if hasattr(garmin, "client") and hasattr(garmin.client, "_run_request"):
        resp = garmin.client._run_request("POST", endpoint, json=payload)
        return _extraire_json_reponse(resp)

    if hasattr(garmin, "garth") and hasattr(garmin.garth, "post"):
        resp = garmin.garth.post("connectapi", endpoint, json=payload, api=True)
        return _extraire_json_reponse(resp)

    if hasattr(garmin, "client") and hasattr(garmin.client, "post"):
        try:
            resp = garmin.client.post("connectapi", endpoint, json=payload, api=True)
        except TypeError:
            resp = garmin.client.post(endpoint, json=payload)
        return _extraire_json_reponse(resp)

    raise RuntimeError("Méthode POST Garmin Connect introuvable sur l'objet Garmin.")


def _mapper_sport_garmin(sport: str) -> Dict[str, Any]:
    """Associe une discipline interne au sportType attendu par l'API Garmin Connect."""
    s = (sport or "").strip().lower()
    if any(k in s for k in ("velo", "vélo", "cycl", "bike", "ht", "home_trainer")):
        return {"sportTypeId": 2, "sportTypeKey": "cycling", "displayOrder": 2}
    if any(k in s for k in ("nat", "swim", "piscine", "eau")):
        return {"sportTypeId": 4, "sportTypeKey": "lap_swimming", "displayOrder": 4}
    if any(k in s for k in ("muscu", "strength", "renfo", "ppg")):
        return {"sportTypeId": 13, "sportTypeKey": "strength_training", "displayOrder": 13}
    # Repli par défaut : course à pied
    return {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}


def _mapper_type_etape(type_etape: str) -> Dict[str, Any]:
    """Convertit le type de bloc (warmup, interval, recovery, cooldown...) vers Garmin."""
    t = (type_etape or "").strip().lower()
    if any(k in t for k in ("warm", "echauff", "échauff")):
        return {"stepTypeId": 1, "stepTypeKey": "warmup", "displayOrder": 1}
    if any(k in t for k in ("cool", "retour", "calme")):
        return {"stepTypeId": 2, "stepTypeKey": "cooldown", "displayOrder": 2}
    if any(k in t for k in ("recup", "récup", "recovery", "trot")):
        return {"stepTypeId": 4, "stepTypeKey": "recovery", "displayOrder": 4}
    if any(k in t for k in ("rest", "repos", "pause")):
        return {"stepTypeId": 5, "stepTypeKey": "rest", "displayOrder": 5}
    return {"stepTypeId": 3, "stepTypeKey": "interval", "displayOrder": 3}


def _construire_cible_garmin(etape: Dict[str, Any]) -> Dict[str, Any]:
    """Construit la cible (FC, puissance, allure, cadence ou libre) d'une étape Garmin."""
    # 1. Fréquence cardiaque (BPM ou zone)
    fc_min = etape.get("fc_min") or etape.get("hr_min")
    fc_max = etape.get("fc_max") or etape.get("hr_max")
    zone_fc = etape.get("zone_fc") or etape.get("hr_zone")
    if fc_min is not None and fc_max is not None:
        return {
            "targetType": {
                "workoutTargetTypeId": 4,
                "workoutTargetTypeKey": "heart.rate.zone",
                "displayOrder": 4,
            },
            "targetValueOne": float(fc_min),
            "targetValueTwo": float(fc_max),
        }
    if zone_fc is not None:
        return {
            "targetType": {
                "workoutTargetTypeId": 4,
                "workoutTargetTypeKey": "heart.rate.zone",
                "displayOrder": 4,
            },
            "zoneNumber": int(zone_fc),
        }

    # 2. Puissance (Watts)
    w_min = etape.get("puissance_min") or etape.get("watts_min") or etape.get("power_min")
    w_max = etape.get("puissance_max") or etape.get("watts_max") or etape.get("power_max")
    if w_min is not None and w_max is not None:
        return {
            "targetType": {
                "workoutTargetTypeId": 2,
                "workoutTargetTypeKey": "power.zone",
                "displayOrder": 2,
            },
            "targetValueOne": float(w_min),
            "targetValueTwo": float(w_max),
        }

    # 3. Allure (m/s attendus par Garmin ; conversion si fournie en sec/km)
    allure_min = etape.get("allure_min_mps") or etape.get("pace_min_mps")
    allure_max = etape.get("allure_max_mps") or etape.get("pace_max_mps")
    if allure_min is not None and allure_max is not None:
        return {
            "targetType": {
                "workoutTargetTypeId": 6,
                "workoutTargetTypeKey": "pace.zone",
                "displayOrder": 6,
            },
            "targetValueOne": float(allure_min),
            "targetValueTwo": float(allure_max),
        }

    # 4. Cadence (rpm / spm)
    cad_min = etape.get("cadence_min")
    cad_max = etape.get("cadence_max")
    if cad_min is not None and cad_max is not None:
        return {
            "targetType": {
                "workoutTargetTypeId": 3,
                "workoutTargetTypeKey": "cadence",
                "displayOrder": 3,
            },
            "targetValueOne": float(cad_min),
            "targetValueTwo": float(cad_max),
        }

    # 5. Aucune cible imposée
    return {
        "targetType": {
            "workoutTargetTypeId": 1,
            "workoutTargetTypeKey": "no.target",
            "displayOrder": 1,
        }
    }


def _construire_etape_garmin(
    etape: Dict[str, Any],
    step_order: int,
    child_step_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Transforme une étape simple JSON en ExecutableStepDTO Garmin."""
    duree_sec = etape.get("duree_sec") or etape.get("duration_sec")
    if duree_sec is None and etape.get("duree_min") is not None:
        duree_sec = float(etape["duree_min"]) * 60.0

    distance_m = etape.get("distance_m")
    if distance_m is None and etape.get("distance_km") is not None:
        distance_m = float(etape["distance_km"]) * 1000.0

    if duree_sec is not None and float(duree_sec) > 0:
        end_condition = {
            "conditionTypeId": 2,
            "conditionTypeKey": "time",
            "displayOrder": 2,
            "displayable": True,
        }
        end_value: Optional[float] = float(duree_sec)
    elif distance_m is not None and float(distance_m) > 0:
        end_condition = {
            "conditionTypeId": 3,
            "conditionTypeKey": "distance",
            "displayOrder": 3,
            "displayable": True,
        }
        end_value = float(distance_m)
    else:
        end_condition = {
            "conditionTypeId": 1,
            "conditionTypeKey": "lap.button",
            "displayOrder": 1,
            "displayable": True,
        }
        end_value = None

    step_dto: Dict[str, Any] = {
        "type": "ExecutableStepDTO",
        "stepId": None,
        "stepOrder": step_order,
        "childStepId": child_step_id,
        "description": etape.get("description") or etape.get("notes") or None,
        "stepType": _mapper_type_etape(etape.get("type") or etape.get("step_type") or "interval"),
        "endCondition": end_condition,
        "endConditionValue": end_value,
    }
    step_dto.update(_construire_cible_garmin(etape))
    return step_dto


def _construire_liste_etapes_garmin(etapes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Construit la liste complète des étapes (y compris les blocs RepeatGroupDTO)."""
    workout_steps: List[Dict[str, Any]] = []
    step_order = 1
    repeat_group_counter = 1

    for item in etapes or []:
        reps = int(item.get("repetitions") or item.get("repeat") or 1)
        sous_etapes = item.get("etapes") or item.get("steps")

        if sous_etapes and reps > 1:
            group_id = repeat_group_counter
            repeat_group_counter += 1
            child_steps: List[Dict[str, Any]] = []
            child_order = 1
            for sub in sous_etapes:
                child_steps.append(
                    _construire_etape_garmin(sub, step_order=child_order, child_step_id=group_id)
                )
                child_order += 1

            workout_steps.append(
                {
                    "type": "RepeatGroupDTO",
                    "stepId": None,
                    "stepOrder": step_order,
                    "stepType": {
                        "stepTypeId": 6,
                        "stepTypeKey": "repeat",
                        "displayOrder": 6,
                    },
                    "numberOfIterations": reps,
                    "smartRepeat": False,
                    "childStepId": group_id,
                    "workoutSteps": child_steps,
                }
            )
            step_order += 1
        else:
            workout_steps.append(_construire_etape_garmin(item, step_order=step_order))
            step_order += 1

    return workout_steps


def envoyer_et_planifier_workout(
    workout_data: Dict[str, Any],
    date_str: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Crée une séance structurée sur Garmin Connect et la planifie au calendrier
    si une date (YYYY-MM-DD) est fournie.
    """
    client = connecter_garmin()

    titre = (
        workout_data.get("titre")
        or workout_data.get("title")
        or workout_data.get("workoutName")
        or "Séance Endurance AI Coach"
    )
    sport_raw = (
        workout_data.get("sport")
        or workout_data.get("discipline")
        or workout_data.get("type_sport")
        or "running"
    )
    description = workout_data.get("description") or workout_data.get("objectif") or ""
    etapes_brutes = workout_data.get("etapes") or workout_data.get("steps") or []

    sport_type = _mapper_sport_garmin(sport_raw)
    workout_steps = _construire_liste_etapes_garmin(etapes_brutes)

    # Garantir au moins une étape libre si la séance n'en contient aucune
    if not workout_steps:
        workout_steps = [
            _construire_etape_garmin(
                {"type": "interval", "description": description or titre},
                step_order=1,
            )
        ]

    payload = {
        "workoutName": titre,
        "description": description,
        "sportType": sport_type,
        "workoutSegments": [
            {
                "segmentOrder": 1,
                "sportType": sport_type,
                "workoutSteps": workout_steps,
            }
        ],
    }

    if hasattr(client, "upload_workout"):
        created = client.upload_workout(payload)
    else:
        created = client.connectapi("/workout-service/workout", method="POST", json=payload)

    workout_id = created.get("workoutId")
    if not workout_id:
        raise RuntimeError(f"Garmin Connect n'a pas renvoyé de workoutId : {created}")

    cible_date = (
        date_str
        or workout_data.get("date")
        or workout_data.get("date_str")
        or workout_data.get("scheduled_date")
    )
    scheduled_date: Optional[str] = None

    if cible_date:
        # Normalisation stricte au format YYYY-MM-DD
        scheduled_date = str(cible_date)[:10]
        datetime.strptime(scheduled_date, "%Y-%m-%d")
        client.connectapi(
            f"/workout-service/schedule/{workout_id}",
            method="POST",
            json={"date": scheduled_date},
        )

    return {
        "status": "ok",
        "workout_id": workout_id,
        "workout_name": titre,
        "scheduled_date": scheduled_date,
    }


def _mapper_type_etape(type_etape: str) -> dict:
    t = (type_etape or "").lower()
    if "echauff" in t or "warm" in t:
        return {"stepTypeId": 1, "stepTypeKey": "warmup"}
    if "repos" in t or "rest" in t:
        return {"stepTypeId": 5, "stepTypeKey": "rest"}
    if "recup" in t or "recov" in t:
        return {"stepTypeId": 4, "stepTypeKey": "recovery"}
    if "calme" in t or "cool" in t:
        return {"stepTypeId": 2, "stepTypeKey": "cooldown"}
    return {"stepTypeId": 3, "stepTypeKey": "interval"}


def _parser_nombre_securise(val) -> float | None:
    """Extrait un float propre depuis un nombre ou une chaîne ('145 bpm', '5:45', '5.75')."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    s = str(val).strip()
    if not s:
        return None
    m_pace = re.match(r"^(\d{1,2})\s*[:'m]\s*(\d{1,2})", s)
    if m_pace:
        return float(int(m_pace.group(1)) * 60 + int(m_pace.group(2)))
    m_num = re.search(r"-?\d+(?:[.,]\d+)?", s)
    if m_num:
        return float(m_num.group(0).replace(",", "."))
    return None


def _convertir_allure_en_ms(val) -> float | None:
    """
    Convertit une allure ('5:45', 5.75 min/km, 345 sec/km ou déjà en m/s) en m/s pour Garmin Connect.
    """
    if val is None:
        return None
    s = str(val).strip()
    m_pace = re.match(r"^(\d{1,2})\s*[:'m]\s*(\d{1,2})", s)
    if m_pace:
        sec_km = int(m_pace.group(1)) * 60 + int(m_pace.group(2))
        return round(1000.0 / sec_km, 3) if sec_km > 0 else None

    num = _parser_nombre_securise(val)
    if num is None or num <= 0:
        return None

    # Déjà en m/s (ex: 2.85 m/s)
    if 1.0 <= num <= 8.5 and ":" not in s and "'" not in s:
        # Si compris entre 2.5 et 8.5, vérifier si c'est une allure min/km (ex: 5.75 = 5'45/km) ou m/s
        if num >= 3.2:
            sec_km = num * 60.0
            return round(1000.0 / sec_km, 3)
        return round(num, 3)

    # Allure en min/km décimal (ex: 5.75 -> 345 s/km)
    if 2.5 <= num <= 15.0:
        sec_km = num * 60.0
        return round(1000.0 / sec_km, 3)

    # Allure en secondes/km (ex: 345 -> 2.899 m/s)
    if 150.0 <= num <= 900.0:
        return round(1000.0 / num, 3)

    return None


def _creer_executable_step(
    et: dict,
    step_order: int,
    child_step_id: int | None,
    est_natation: bool,
) -> dict:
    """Construit un objet ExecutableStepDTO strictement conforme à l'API Garmin Connect."""
    step_type = _mapper_type_etape(et.get("type_etape", "corps"))
    dist_m = _parser_nombre_securise(et.get("distance_m"))
    duree_sec = _parser_nombre_securise(et.get("duree_sec"))

    preferred_unit = None
    if dist_m is not None and dist_m > 0:
        end_condition = {"conditionTypeId": 3, "conditionTypeKey": "distance"}
        end_value = float(round(dist_m, 1))
        preferred_unit = {"unitKey": "meter"}
    elif duree_sec is not None and duree_sec > 0:
        end_condition = {"conditionTypeId": 2, "conditionTypeKey": "time"}
        end_value = float(round(duree_sec, 1))
    else:
        end_condition = {"conditionTypeId": 1, "conditionTypeKey": "lap.button"}
        end_value = None

    cible_type_raw = str(et.get("cible_type") or "aucune").strip().lower()
    if est_natation or step_type["stepTypeKey"] in ("rest", "recovery"):
        cible_type_raw = "aucune"

    target_type = {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target"}
    target_one = None
    target_two = None

    raw_min = et.get("cible_min")
    raw_max = et.get("cible_max")

    if raw_min is not None and raw_max is not None and cible_type_raw != "aucune":
        if "allure" in cible_type_raw or "pace" in cible_type_raw:
            ms_1 = _convertir_allure_en_ms(raw_min)
            ms_2 = _convertir_allure_en_ms(raw_max)
            if ms_1 is not None and ms_2 is not None:
                v_low, v_high = sorted((ms_1, ms_2))
                if 0.8 <= v_low <= 9.0 and 0.8 <= v_high <= 9.0:
                    target_type = {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone"}
                    target_one = v_low
                    target_two = v_high
        else:
            v1 = _parser_nombre_securise(raw_min)
            v2 = _parser_nombre_securise(raw_max)
            if v1 is not None and v2 is not None:
                v_min, v_max = sorted((v1, v2))
                if ("fc" in cible_type_raw or "heart" in cible_type_raw or "bpm" in cible_type_raw) and 40 <= v_min <= 220 and 40 <= v_max <= 220:
                    target_type = {"workoutTargetTypeId": 4, "workoutTargetTypeKey": "heart.rate.zone"}
                    target_one = int(round(v_min))
                    target_two = int(round(v_max))
                elif ("puiss" in cible_type_raw or "power" in cible_type_raw or "watt" in cible_type_raw) and 10 <= v_min <= 1500 and 10 <= v_max <= 1500:
                    target_type = {"workoutTargetTypeId": 2, "workoutTargetTypeKey": "power.zone"}
                    target_one = int(round(v_min))
                    target_two = int(round(v_max))
                elif ("cad" in cible_type_raw) and 30 <= v_min <= 240 and 30 <= v_max <= 240:
                    target_type = {"workoutTargetTypeId": 3, "workoutTargetTypeKey": "cadence.zone"}
                    target_one = int(round(v_min))
                    target_two = int(round(v_max))

    desc_raw = str(et.get("description") or et.get("consigne") or "").strip()
    description = desc_raw[:180] if desc_raw else None

    return {
        "type": "ExecutableStepDTO",
        "stepId": None,
        "stepOrder": step_order,
        "childStepId": child_step_id,
        "description": description,
        "stepType": step_type,
        "endCondition": end_condition,
        "preferredEndConditionUnit": preferred_unit,
        "endConditionValue": end_value,
        "endConditionCompare": None,
        "endConditionZone": None,
        "targetType": target_type,
        "targetValueOne": target_one,
        "targetValueTwo": target_two,
        "zoneNumber": None,
    }


def _convertir_unite_en_etape(valeur_str: str, unite_str: str, est_natation: bool) -> tuple[float | None, float | None]:
    """Convertit une valeur + unité ('30s', '8min', '1000m', '1.5km') en (distance_m, duree_sec)."""
    val = float(valeur_str.replace(",", "."))
    u = unite_str.strip().lower()
    if u in ("km", "kilometre", "kilometres", "kilomètre", "kilomètres"):
        return round(val * 1000.0, 1), None
    if u in ("m", "metre", "metres", "mètre", "mètres"):
        return round(val, 1), None
    if u in ("min", "mins", "minute", "minutes", "'"):
        return None, round(val * 60.0, 1)
    if u in ("s", "sec", "secs", "seconde", "secondes", '"'):
        return None, round(val, 1)
    return (round(val, 1), None) if est_natation else (None, round(val * 60.0, 1))


def _deplier_fractionne_si_resume(
    etapes_raw: list[dict], consignes: str, est_natation: bool
) -> list[dict]:
    """
    Si etapes_raw ne contient aucun bloc de répétition mais que consignes décrit explicitement
    un fractionné (ex: '6 x 30s', '4 x 1000m'), reconstruit le bloc de répétition effort + récup.
    """
    a_deja_repetition = any(
        int(e.get("repetitions") or e.get("nb_repetitions") or 0) > 1
        or str(e.get("type_etape") or "").lower() in ("repetition", "repeat", "bloc_repetition")
        for e in etapes_raw
    )
    nb_etapes_corps = sum(
        1
        for e in etapes_raw
        if str(e.get("type_etape") or "corps").lower() in ("corps", "interval", "intervalle")
    )
    if a_deja_repetition or nb_etapes_corps > 1 or not consignes:
        return etapes_raw

    match = re.search(
        r"(\d+)\s*[x×*]\s*(\d+(?:[.,]\d+)?)\s*(km|m|min|mins|minute|minutes|s|sec|secondes?|')",
        consignes,
        flags=re.IGNORECASE,
    )
    if not match:
        return etapes_raw

    reps = int(match.group(1))
    if reps < 2 or reps > 40:
        return etapes_raw

    dist_effort, dur_effort = _convertir_unite_en_etape(
        match.group(2), match.group(3), est_natation
    )

    suite_texte = consignes[match.end() : match.end() + 80]
    match_recup = re.search(
        r"(?:r(?:écup(?:ération)?)?|repos|pause)?\s*[=:]?\s*(\d+(?:[.,]\d+)?)\s*(km|m|min|mins|minute|minutes|s|sec|secondes?|')",
        suite_texte,
        flags=re.IGNORECASE,
    )
    if match_recup:
        dist_recup, dur_recup = _convertir_unite_en_etape(
            match_recup.group(1), match_recup.group(2), est_natation
        )
    else:
        dist_recup, dur_recup = (None, 30.0 if (dur_effort and dur_effort <= 60) else 60.0)

    etape_corps_modele = next(
        (
            e
            for e in etapes_raw
            if str(e.get("type_etape") or "corps").lower() in ("corps", "interval", "intervalle")
        ),
        {},
    )

    bloc_repetition = {
        "type_etape": "repetition",
        "repetitions": reps,
        "etapes": [
            {
                "type_etape": "corps",
                "description": f"Effort {match.group(2)}{match.group(3)}",
                "distance_m": dist_effort,
                "duree_sec": dur_effort,
                "cible_type": etape_corps_modele.get("cible_type") or "aucune",
                "cible_min": etape_corps_modele.get("cible_min"),
                "cible_max": etape_corps_modele.get("cible_max"),
            },
            {
                "type_etape": "repos" if est_natation else "recuperation",
                "description": "Récupération",
                "distance_m": dist_recup,
                "duree_sec": dur_recup,
                "cible_type": "aucune",
                "cible_min": None,
                "cible_max": None,
            },
        ],
    }

    if not etapes_raw:
        return [bloc_repetition]

    resultat = []
    remplace = False
    for e in etapes_raw:
        t = str(e.get("type_etape") or "corps").lower()
        if not remplace and t in ("corps", "interval", "intervalle"):
            resultat.append(bloc_repetition)
            remplace = True
        else:
            resultat.append(e)
    if not remplace:
        resultat.append(bloc_repetition)
    return resultat


def _construire_etapes_workout(
    etapes_raw: list[dict], est_natation: bool, consignes: str = ""
) -> list[dict]:
    """Construit la liste complète des étapes Garmin (ExecutableStepDTO et RepeatGroupDTO)."""
    etapes_traitees = _deplier_fractionne_si_resume(
        list(etapes_raw or []), consignes, est_natation
    )

    if not etapes_traitees:
        etapes_traitees = [
            {
                "type_etape": "corps",
                "description": consignes[:180] if consignes else "Corps de séance",
                "distance_m": 1000 if est_natation else None,
                "duree_sec": None if est_natation else 1800,
                "cible_type": "aucune",
            }
        ]

    steps_garmin: list[dict] = []
    step_order = 1
    next_child_id = 1

    for et in etapes_traitees:
        if not isinstance(et, dict):
            continue
        type_raw = str(et.get("type_etape") or "corps").lower()
        reps = int(_parser_nombre_securise(et.get("repetitions") or et.get("nb_repetitions")) or 0)
        sous_etapes = [s for s in (et.get("etapes") or et.get("sous_etapes") or []) if isinstance(s, dict)]

        if (reps > 1 or type_raw in ("repetition", "repeat", "bloc_repetition")) and sous_etapes:
            nb_iter = max(2, min(50, reps))
            group_order = step_order
            step_order += 1
            cid = next_child_id
            next_child_id += 1

            inner_steps = []
            for sub in sous_etapes:
                inner_steps.append(
                    _creer_executable_step(sub, step_order, cid, est_natation)
                )
                step_order += 1

            steps_garmin.append({
                "type": "RepeatGroupDTO",
                "stepId": None,
                "stepOrder": group_order,
                "stepType": {
                    "stepTypeId": 6,
                    "stepTypeKey": "repeat",
                },
                "childStepId": cid,
                "numberOfIterations": nb_iter,
                "smartRepeat": False,
                "workoutSteps": inner_steps,
            })
        else:
            steps_garmin.append(
                _creer_executable_step(et, step_order, None, est_natation)
            )
            step_order += 1

    return steps_garmin


def envoyer_et_planifier_workout(seance: dict) -> dict:
    """Crée une séance structurée sur Garmin Connect et la planifie à sa date dans le calendrier."""
    garmin = connecter_garmin()

    discipline = str(seance.get("discipline") or "Course à pied")
    jour = str(seance.get("jour") or "Lundi")
    volume = str(seance.get("volume") or "")
    consignes = str(seance.get("consignes") or "")

    date_iso = seance.get("date_iso") or calculer_date_seance(jour)
    sport_type = _mapper_sport_garmin(discipline)
    est_natation = sport_type["sportTypeKey"] == "lap_swimming"

    steps = _construire_etapes_workout(
        seance.get("etapes_garmin") or [], est_natation, consignes
    )

    nom_workout = f"IM27 - {discipline} ({volume})".strip()
    if len(nom_workout) > 80:
        nom_workout = nom_workout[:77] + "..."

    workout_payload = {
        "workoutName": nom_workout,
        "description": consignes[:450] if consignes else None,
        "sportType": sport_type,
        "workoutSegments": [
            {
                "segmentOrder": 1,
                "sportType": sport_type,
                "workoutSteps": steps,
            }
        ],
    }

    data_creee = _post_garmin_api(garmin, "/workout-service/workout", workout_payload)
    workout_id = data_creee.get("workoutId")
    if not workout_id:
        raise RuntimeError(f"Garmin n'a pas renvoyé de workoutId : {data_creee}")

    _post_garmin_api(garmin, f"/workout-service/schedule/{workout_id}", {"date": date_iso})

    return {
        "status": "ok",
        "workout_id": workout_id,
        "date_planifiee": date_iso,
        "nom_workout": nom_workout,
    }