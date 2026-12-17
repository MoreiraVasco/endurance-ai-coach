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
from core.repo_activites import sauvegarder_etat_physiologique
from core.repo_profils import get_profil_athlete
from core.utils import date_du_jour_semaine, lundi_semaine_cible
from services.metrics_service import (
    FC_REPOS_MAX_PLAUSIBLE,
    FC_REPOS_MIN_PLAUSIBLE,
    calculer_decouplage_aerobie as _calculer_decouplage_brut,
    estimer_charge_si_absente as _estimer_charge_si_absente,
    repartir_temps_zones,
)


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
        est_natation = "swim" in sport.lower()
        for idx_lap, lap in enumerate(lap_dtos, start=1):
            l_dist_m = float(lap.get("distance") or 0.0)
            # Au mètre près : arrondi au centième de km, une longueur de 25 m devenait 0,03 km (allure fausse)
            l_dist_km = round(l_dist_m / 1000.0, 3)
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
            if l_dist_m > 0 and l_dur_sec > 0:
                if est_natation:
                    allure_str = f"{sec_to_pace(l_dur_sec * 100.0 / l_dist_m)}/100m"
                else:
                    allure_str = f"{sec_to_pace(l_dur_sec * 1000.0 / l_dist_m)}/km"

            type_tour = str(lap.get("intensityType") or "ACTIVE")
            if est_natation and l_dist_m <= 0 and not lap.get("numberOfActiveLengths"):
                type_tour = "REST"  # en piscine, Garmin ne type pas ses tours : sans longueur nagée, c'est une pause

            laps.append({
                "tour": idx_lap,
                "type": type_tour,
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


