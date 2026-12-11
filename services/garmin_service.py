import math
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectTooManyRequestsError,
)
import config
from core import secrets_locaux
from core.database import get_connection, sec_to_pace
from core.repositories import (
    get_profil_athlete,
    get_profil_entrainement_actif,
    sauvegarder_etat_physiologique,
)
from core.utils import date_du_jour_semaine, lundi_semaine_cible, sans_accents
from services.metrics_service import (
    FC_REPOS_MAX_PLAUSIBLE,
    FC_REPOS_MIN_PLAUSIBLE,
    calculer_decouplage_aerobie as _calculer_decouplage_brut,
    estimer_charge_si_absente as _estimer_charge_si_absente,
    repartir_temps_zones,
)

from typing import Any, Dict, List, Optional

# Chemin absolu (dossier du projet par défaut, modifiable via GARMIN_TOKEN_DIR dans le .env) :
# les jetons sont retrouvés même si l'application n'est pas lancée depuis le dossier du projet.
TOKEN_DIR = config.GARMIN_TOKEN_DIR

# Le compte Garmin se connecte depuis la fenêtre ⌚ du site : e-mail et mot de passe, puis code de validation
# si Garmin en envoie un. Seuls les jetons de session sont gardés sur le PC (TOKEN_DIR), jamais le mot de passe.
# Les identifiants GARMIN_EMAIL / GARMIN_PASSWORD du fichier .env (ancienne méthode) restent lus en secours.
FICHIER_JETONS_GARMIN = "garmin_tokens.json"  # format garminconnect >= 0.3
FICHIERS_JETONS_ANCIENS = ("oauth1_token.json", "oauth2_token.json")  # ancien format (garth)
CLE_SECRET_EMAIL_GARMIN = "garmin_email"  # e-mail du compte, pour l'affichage (chiffré, voir core.secrets_locaux)
DUREE_VALIDITE_CODE_SEC = 10 * 60
ESSAIS_CODE_MAX = 3
FORMAT_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
MESSAGE_GARMIN_NON_CONNECTE = (
    "Compte Garmin non connecté : connecte-le dans la fenêtre ⌚ Montre (en haut de la page)."
)


class ErreurConnexionGarmin(RuntimeError):
    """Garmin Connect injoignable ou qui bloque la connexion : rien à corriger dans les identifiants."""


# Connexion commencée depuis le site et qui attend le code de validation (un seul compte à la fois).
_connexion_en_attente: dict | None = None
_verrou_connexion = threading.Lock()


def _chemins_jetons_garmin() -> list[str]:
    if TOKEN_DIR.lower().endswith(".json") and not os.path.isdir(TOKEN_DIR):
        return [TOKEN_DIR]
    return [os.path.join(TOKEN_DIR, nom) for nom in (FICHIER_JETONS_GARMIN, *FICHIERS_JETONS_ANCIENS)]


def session_garmin_presente() -> bool:
    """Vrai si une session Garmin (jetons) est enregistrée sur ce PC."""
    return any(os.path.isfile(chemin) for chemin in _chemins_jetons_garmin())


def _sauvegarder_jetons(garmin: Garmin) -> None:
    """Écrit les jetons de session dans TOKEN_DIR (lève une exception si l'écriture échoue)."""
    if not TOKEN_DIR.lower().endswith(".json"):
        os.makedirs(TOKEN_DIR, exist_ok=True)
    if hasattr(garmin, "garth") and hasattr(garmin.garth, "dump"):
        garmin.garth.dump(TOKEN_DIR)
    elif hasattr(garmin, "client") and hasattr(garmin.client, "dump"):
        garmin.client.dump(TOKEN_DIR)
    else:
        raise RuntimeError("cette version de garminconnect ne sait pas enregistrer la session")


def connecter_garmin() -> Garmin:
    """
    Client Garmin Connect authentifié : session enregistrée lors de la connexion faite depuis le site,
    à défaut identifiants GARMIN_EMAIL / GARMIN_PASSWORD du fichier .env.
    """
    erreur_session: Exception | None = None
    if session_garmin_presente():
        try:
            garmin = Garmin()
            garmin.login(TOKEN_DIR)
            return garmin
        except Exception as exc:
            erreur_session = exc

    email = (getattr(config, "GARMIN_EMAIL", "") or "").strip()
    password = getattr(config, "GARMIN_PASSWORD", "") or ""
    if not email or not password:
        if erreur_session is None:
            raise ValueError(MESSAGE_GARMIN_NON_CONNECTE)
        print(f"[Garmin] Session enregistrée inutilisable : {type(erreur_session).__name__}", flush=True)
        if isinstance(erreur_session, GarminConnectAuthenticationError):
            raise ValueError("La session Garmin a expiré : reconnecte ton compte dans la fenêtre ⌚ Montre.")
        raise ErreurConnexionGarmin(
            f"Garmin Connect ne répond pas ({type(erreur_session).__name__}) : réessaie dans quelques minutes."
        )

    garmin = Garmin(email, password)
    garmin.login()

    try:
        _sauvegarder_jetons(garmin)
    except Exception:
        pass

    return garmin


def _masquer_email(email: str | None) -> str | None:
    if not email:
        return None
    local, _, domaine = email.partition("@")
    return f"{local[:2]}•••@{domaine}" if domaine else "•••"


def _attente_valide() -> dict | None:
    """Connexion en attente de code encore valable ; une attente expirée est oubliée."""
    global _connexion_en_attente
    attente = _connexion_en_attente
    if attente is not None and time.monotonic() > attente["expire"]:
        _connexion_en_attente = None
        return None
    return attente


def etat_connexion_garmin() -> dict:
    """État de la connexion Garmin pour la fenêtre ⌚ (aucun secret : l'e-mail est masqué)."""
    email = secrets_locaux.lire(CLE_SECRET_EMAIL_GARMIN)
    attente = _attente_valide()
    return {
        "connecte": session_garmin_presente(),
        "compte": _masquer_email(email),
        "connecte_le": secrets_locaux.date_enregistrement(CLE_SECRET_EMAIL_GARMIN) if email else None,
        "identifiants_env": bool(getattr(config, "GARMIN_EMAIL", None) and getattr(config, "GARMIN_PASSWORD", None)),
        "code_en_attente": attente is not None,
        "compte_en_attente": _masquer_email(attente["email"]) if attente else None,
    }


def _erreur_connexion_garmin(exc: Exception) -> Exception:
    """Erreur de garminconnect traduite en message lisible (le détail technique reste dans la console)."""
    print(f"[Garmin] Échec de la connexion depuis le site : {type(exc).__name__}: {str(exc)[:200]}", flush=True)
    if isinstance(exc, GarminConnectTooManyRequestsError):
        return ErreurConnexionGarmin(
            "Garmin bloque temporairement les connexions depuis ce PC (trop de tentatives) : "
            "réessaie dans 15 à 30 minutes."
        )
    if isinstance(exc, GarminConnectAuthenticationError):
        return ValueError(
            "Garmin refuse ces identifiants : vérifie l'e-mail et le mot de passe de ton compte Garmin Connect."
        )
    return ErreurConnexionGarmin(
        "Garmin Connect est injoignable pour le moment : vérifie ta connexion internet et réessaie dans quelques minutes."
    )


def _finaliser_connexion(garmin: Garmin, email: str) -> None:
    garmin.password = None
    try:
        _sauvegarder_jetons(garmin)
    except Exception as exc:
        raise ErreurConnexionGarmin(
            f"Connexion acceptée par Garmin, mais la session n'a pas pu être enregistrée sur ce PC "
            f"({type(exc).__name__}) : vérifie les droits du dossier {TOKEN_DIR}."
        ) from None
    try:
        secrets_locaux.enregistrer(CLE_SECRET_EMAIL_GARMIN, email)
    except Exception as exc:
        print(f"[Garmin] E-mail du compte non mémorisé pour l'affichage ({type(exc).__name__}).", flush=True)
    print("[Garmin] Compte connecté depuis le site : session enregistrée.", flush=True)


def demarrer_connexion_garmin(email: str, mot_de_passe: str) -> dict:
    """
    Connecte le compte Garmin saisi sur le site. Retourne {"statut": "connecte"} ou, si Garmin envoie un
    code de validation, {"statut": "code_requis"} : la connexion se termine alors avec valider_code_garmin().
    Le mot de passe n'est jamais enregistré : seuls les jetons de session le sont.
    """
    global _connexion_en_attente
    email = (email or "").strip()
    if len(email) > 254 or not FORMAT_EMAIL.fullmatch(email):
        raise ValueError("Adresse e-mail invalide : saisis celle de ton compte Garmin Connect.")
    if not mot_de_passe or len(mot_de_passe) > 256:
        raise ValueError("Saisis le mot de passe de ton compte Garmin Connect.")
    if not _verrou_connexion.acquire(blocking=False):
        raise ValueError("Une connexion Garmin est déjà en cours : patiente quelques secondes.")
    try:
        _connexion_en_attente = None
        garmin = Garmin(email, mot_de_passe, return_on_mfa=True)
        try:
            statut, etat_client = garmin.login()
        except Exception as exc:
            raise _erreur_connexion_garmin(exc) from None
        if statut == "needs_mfa":
            garmin.password = None  # le code de validation suffit pour terminer
            _connexion_en_attente = {
                "garmin": garmin,
                "etat": etat_client,
                "email": email,
                "expire": time.monotonic() + DUREE_VALIDITE_CODE_SEC,
                "essais": 0,
            }
            print("[Garmin] Connexion depuis le site : Garmin demande un code de validation.", flush=True)
            return {
                "statut": "code_requis",
                "message": "Garmin vient d'envoyer un code de validation (e-mail ou SMS) : saisis-le pour terminer.",
            }
        _finaliser_connexion(garmin, email)
        return {"statut": "connecte", "message": "Compte Garmin connecté."}
    finally:
        _verrou_connexion.release()


def valider_code_garmin(code: str) -> dict:
    """Termine la connexion commencée par demarrer_connexion_garmin() avec le code reçu (3 essais, 10 minutes)."""
    global _connexion_en_attente
    code = re.sub(r"\s+", "", code or "")
    if not re.fullmatch(r"\d{4,8}", code):
        raise ValueError("Saisis le code à 6 chiffres envoyé par Garmin.")
    if not _verrou_connexion.acquire(blocking=False):
        raise ValueError("Une vérification Garmin est déjà en cours : patiente quelques secondes.")
    try:
        attente = _attente_valide()
        if attente is None:
            raise ValueError("Aucune connexion Garmin n'attend de code (ou le code a expiré) : recommence la connexion.")
        garmin = attente["garmin"]
        client = getattr(garmin, "client", None)
        try:
            if client is not None and hasattr(client, "resume_login"):
                client.resume_login(attente["etat"], code)
            else:
                garmin.resume_login(attente["etat"], code)
        except GarminConnectAuthenticationError as exc:
            # garminconnect signale aussi une coupure réseau pendant la vérification comme un refus du code
            if "connection error" in str(exc).lower():
                print(f"[Garmin] Vérification du code interrompue : {str(exc)[:200]}", flush=True)
                raise ErreurConnexionGarmin(
                    "Garmin Connect injoignable pendant la vérification du code : réessaie dans un instant."
                ) from None
            attente["essais"] += 1
            restants = ESSAIS_CODE_MAX - attente["essais"]
            if restants <= 0:
                _connexion_en_attente = None
                raise ValueError("Code refusé trois fois : recommence la connexion pour recevoir un nouveau code.") from None
            raise ValueError(f"Code refusé par Garmin : vérifie-le et réessaie ({restants} essai(s) restant(s)).") from None
        except Exception as exc:
            raise _erreur_connexion_garmin(exc) from None
        _connexion_en_attente = None
        _finaliser_connexion(garmin, attente["email"])
        return {"statut": "connecte", "message": "Compte Garmin connecté."}
    finally:
        _verrou_connexion.release()


def annuler_connexion_garmin() -> None:
    """Abandonne la connexion qui attendait un code de validation."""
    global _connexion_en_attente
    _connexion_en_attente = None


def deconnecter_garmin() -> None:
    """Oublie la session Garmin enregistrée sur ce PC (jetons de session et e-mail affiché)."""
    annuler_connexion_garmin()
    for chemin in _chemins_jetons_garmin():
        try:
            os.remove(chemin)
        except FileNotFoundError:
            pass
    secrets_locaux.effacer(CLE_SECRET_EMAIL_GARMIN)
    print("[Garmin] Session Garmin supprimée de ce PC.", flush=True)


def obtenir_lundi_semaine(date_ref: date | None = None) -> date:
    """
    Retourne le lundi de la semaine cible (règle unique définie dans core.utils.lundi_semaine_cible) :
    - Lundi à Vendredi : lundi de la semaine en cours
    - Samedi ou Dimanche : lundi de la semaine suivante
    """
    return lundi_semaine_cible(date_ref)


def calculer_date_seance(jour_fr: str, date_ref: date | None = None) -> str:
    """Convertit un nom de jour français ('Lundi'..'Dimanche') en date ISO 'YYYY-MM-DD'."""
    return date_du_jour_semaine(obtenir_lundi_semaine(date_ref), jour_fr)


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


def collecter_telemetrie_activite(
    garmin: Garmin, act_id: str, resume: dict, profil: dict | None = None
) -> dict:
    """Récupère l'intégralité des métriques, splits, zones FC et courbes d'une activité Garmin."""
    if profil is None:
        with get_connection() as conn:
            profil = get_profil_athlete(conn)
    plafond_z2 = int(profil.get("plafond_z2_bpm") or 149)
    ftp_velo = int(profil.get("ftp_velo_w") or 220)
    estimation_fc = profil.get("estimation_z2_auto") or {}
    fc_repos_ref = float(estimation_fc.get("fc_repos_bpm") or 52.0)
    fc_max_ref = float(estimation_fc.get("fc_max_estimee_bpm") or 200.0)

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
        training_load = _estimer_charge_si_absente(
            duree_min, bpm_moy, puissance_moy, ftp_velo, sport, fc_repos_ref, fc_max_ref
        )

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

    temps_z2_min, temps_z3_plus_min = repartir_temps_zones(courbe, duree_min, bpm_moy, plafond_z2)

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
) -> dict:
    """
    Met à jour HRV, FC de repos, sommeil et Training Readiness sur 7 jours (+ jours d'activité).
    La FC de repos Garmin est enregistrée telle quelle dès qu'elle est physiologiquement plausible
    (30 à 120 BPM) : une valeur élevée (journée sans port nocturne, maladie, fatigue) n'est plus effacée.
    Le tri entre mesures fiables (nuits) et relevés de journée est fait à la lecture
    (services.metrics_service.estimer_fc_repos_reference).
    Les échecs ne sont plus silencieux : ils sont journalisés et résumés dans le dictionnaire retourné
    ({'jours': n, 'hrv': k, 'fc_repos': k, 'sommeil': k, 'readiness': k, 'erreurs': {...}}).
    """
    aujourd_hui = datetime.now().date()
    jours_cibles = {
        (aujourd_hui - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)
    }
    if dates_supplementaires:
        for d in dates_supplementaires:
            if d:
                jours_cibles.add(d[:10])

    bilan = {"jours": len(jours_cibles), "hrv": 0, "fc_repos": 0, "sommeil": 0, "readiness": 0}
    erreurs: dict[str, str] = {}

    def _noter_erreur(mesure: str, jour: str, exc: Exception) -> None:
        if mesure not in erreurs:
            erreurs[mesure] = f"{jour} : {type(exc).__name__}: {exc}"[:200]

    with get_connection() as conn:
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
                    if FC_REPOS_MIN_PLAUSIBLE <= candidat <= FC_REPOS_MAX_PLAUSIBLE:
                        rhr_val = candidat
            except Exception as exc:
                _noter_erreur("fc_repos", jour, exc)

            try:
                hrv_data = garmin.get_hrv_data(jour) or {}
                summary = hrv_data.get("hrvSummary") or {}
                if summary.get("lastNightAvg") is not None:
                    hrv_val = int(round(float(summary["lastNightAvg"])))
            except Exception as exc:
                _noter_erreur("hrv", jour, exc)

            try:
                sleep_data = garmin.get_sleep_data(jour) or {}
                daily_sleep = sleep_data.get("dailySleepDTO") or {}
                score = (daily_sleep.get("sleepScores") or {}).get("overall", {}).get("value")
                if score is not None:
                    sleep_val = int(round(float(score)))
                if sleep_data.get("bodyBatteryChange") is not None:
                    bb_val = int(round(float(sleep_data["bodyBatteryChange"])))
            except Exception as exc:
                _noter_erreur("sommeil", jour, exc)

            try:
                tr_data = garmin.get_training_readiness(jour)
                if isinstance(tr_data, list) and tr_data:
                    score_tr = tr_data[0].get("score")
                    if score_tr is not None:
                        readiness_val = int(round(float(score_tr)))
                elif isinstance(tr_data, dict) and tr_data.get("score") is not None:
                    readiness_val = int(round(float(tr_data["score"])))
            except Exception as exc:
                _noter_erreur("readiness", jour, exc)

            bilan["hrv"] += hrv_val is not None
            bilan["fc_repos"] += rhr_val is not None
            bilan["sommeil"] += sleep_val is not None
            bilan["readiness"] += readiness_val is not None

            if any(v is not None for v in (hrv_val, rhr_val, sleep_val, readiness_val, bb_val)):
                sauvegarder_etat_physiologique(
                    conn, jour, hrv_val, rhr_val, sleep_val, readiness_val, bb_val
                )

    n = bilan["jours"]
    print(
        f"[Sync récupération] {n} jour(s) : HRV {bilan['hrv']}/{n}, FC repos {bilan['fc_repos']}/{n}, "
        f"sommeil {bilan['sommeil']}/{n}, Training Readiness {bilan['readiness']}/{n}",
        flush=True,
    )
    for mesure, detail in erreurs.items():
        print(f"[Sync récupération] Échec lecture {mesure} (1re erreur) -> {detail}", flush=True)
    bilan["erreurs"] = erreurs
    return bilan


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


# Abréviation du format d'épreuve (ordre important : « Half Ironman / 70.3 » contient « ironman »,
# « Semi-Marathon » contient « marathon »).
_ABREVIATIONS_FORMAT_EPREUVE = (
    ("70.3", "70.3"),
    ("half", "70.3"),
    ("semi", "SEMI"),
    ("ironman", "IM"),
    ("olympique", "TRI"),
    ("marathon", "MAR"),
)


def prefixe_seances_garmin(profil_entrainement: dict | None) -> str:
    """
    Préfixe du nom des séances envoyées à Garmin, tiré de l'objectif du profil actif :
    format d'épreuve abrégé + année de la compétition (ex. Ironman le 08/05/2027 -> « IM27 »,
    70.3 en 2028 -> « 70.3 2028 », format personnalisé « Ecotrail de Paris » -> « Ecotrail 2027 »).
    Sans objectif renseigné : « Coach IA ».
    """
    p = profil_entrainement or {}
    format_norm = sans_accents(str(p.get("format_epreuve") or "")).lower()
    abreviation = next((abr for cle, abr in _ABREVIATIONS_FORMAT_EPREUVE if cle in format_norm), "")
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