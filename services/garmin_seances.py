"""
Envoi des séances du plan vers Garmin Connect : traduction des étapes du coach en séance structurée Garmin
(sport, étapes, répétitions, cibles d'allure, de puissance ou de fréquence cardiaque), nom préfixé par l'objectif
du profil actif, création puis planification à la date de la séance dans le calendrier.
"""
import math
import re
from typing import Any, Dict

from garminconnect import Garmin

from core.database import get_connection
from core.formats_epreuve import est_triathlon_longue_distance, est_triathlon_mi_distance
from core.repo_profils import get_profil_entrainement_actif
from core.utils import sans_accents
from services.garmin_service import calculer_date_seance, connecter_garmin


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

    # Unités les plus longues d'abord : sinon « 3 min » serait lu « 3 m » (mètres)
    match = re.search(
        r"(\d+)\s*[x×*]\s*(\d+(?:[.,]\d+)?)\s*(km|minutes?|mins?|secondes?|sec|s|m|')",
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
        r"(?:r(?:écup(?:ération)?)?|repos|pause)?\s*[=:]?\s*(\d+(?:[.,]\d+)?)\s*(km|minutes?|mins?|secondes?|sec|s|m|')",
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


# Abréviation du format d'épreuve, premier test vérifié (ordre important : « Semi-Marathon » contient « marathon »).
_ABREVIATIONS_FORMAT_EPREUVE = (
    (est_triathlon_mi_distance, "MD"),
    (lambda f: "semi" in f, "SEMI"),
    (est_triathlon_longue_distance, "LD"),
    (lambda f: "olympique" in f, "TRI"),
    (lambda f: "marathon" in f, "MAR"),
)


def prefixe_seances_garmin(profil_entrainement: dict | None) -> str:
    """
    Préfixe du nom des séances envoyées à Garmin, tiré de l'objectif du profil actif :
    format d'épreuve abrégé + année de la compétition (ex. triathlon longue distance le 08/05/2027 -> « LD27 »,
    mi-distance en 2028 -> « MD28 », format personnalisé « Ecotrail de Paris » -> « Ecotrail 2027 »).
    Sans objectif renseigné : « Coach IA ».
    """
    p = profil_entrainement or {}
    format_norm = sans_accents(str(p.get("format_epreuve") or "")).lower()
    abreviation = next((abr for test, abr in _ABREVIATIONS_FORMAT_EPREUVE if test(format_norm)), "")
    if not abreviation:
        mots = str(p.get("nom_competition") or "").split()
        abreviation = mots[0][:12] if mots else ""
    if not abreviation:
        return "Coach IA"

    annee = str(p.get("date_competition") or "")[:4]
    if not (len(annee) == 4 and annee.isdigit()):
        return abreviation
    return f"{abreviation}{annee[2:]}" if abreviation.isalpha() and abreviation.isupper() else f"{abreviation} {annee}"


def envoyer_et_planifier_workout(seance: dict) -> dict:
    """Crée une séance structurée sur Garmin Connect et la planifie à sa date dans le calendrier."""
    garmin = connecter_garmin()

    try:
        with get_connection() as conn:
            prefixe = prefixe_seances_garmin(get_profil_entrainement_actif(conn))
    except Exception as exc:
        print(f"[Garmin] Profil actif illisible pour nommer la séance ({exc}) : préfixe « Coach IA ».", flush=True)
        prefixe = "Coach IA"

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

    nom_workout = f"{prefixe} - {discipline} ({volume})".strip()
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
