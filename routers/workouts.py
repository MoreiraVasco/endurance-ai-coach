import asyncio
import io
import re
from datetime import date, datetime, timedelta
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from config import JOURS_SYNCHRO
from core.database import get_connection
from core.repositories import maj_seance_excel, marquer_seances_realisees
from core.repo_activites import (
    activite_existe,
    ajouter_seance_musculation,
    compter_activites_coros_a_enrichir,
    get_activite_par_id,
    get_activites_a_enrichir,
    get_activites_coros_a_enrichir,
    modifier_seance_musculation,
    reconcilier_activites_remplacees,
    restaurer_activite,
    sauvegarder_activite,
    supprimer_activite,
)
from core.repo_profils import get_marque_montre, get_profil_athlete, get_profil_entrainement_actif
from routers.connexions import exiger_meme_origine
from services.coros_seances import envoyer_seance as envoyer_seance_coros
from services.coros_service import (
    ClientCoros,
    CorosNonConnecte,
    ErreurCoros,
    ErreurOutilCoros,
    FormatCorosInattendu,
    QuotaFitAtteint,
    quota_fit_restant,
)
from services.coros_activites import (
    collecter_activite,
    identifiant_activite,
    lire_identifiant,
    lister_activites,
    seance_depuis_fichier_fit,
    synchroniser_recuperation,
    telecharger_fit,
)
from services.excel_service import charger_planning_excel, importer_fichier_excel
from services.excel_trame import appliquer_trame_profil_en_base, generer_classeur_excel_profil
from services.garmin_service import (
    ErreurConnexionGarmin,
    collecter_telemetrie_activite,
    connecter_garmin,
    synchroniser_etat_physiologique,
)
from services.garmin_seances import envoyer_et_planifier_workout
from services.fit_decoder import FitInvalide
from services.seuils_auto import appliquer_seuils_auto
from services.metrics_service import (
    calculer_z2_automatique,
    recalculer_temps_z2_activites,
)

router = APIRouter(prefix="/api", tags=["Séances, montre & Excel"])

# Séances COROS complétées par clic sur « Enrichir les séances » (COROS limite les fichiers FIT à 50 par 24 h)
LIMITE_ENRICHISSEMENT_COROS = 10


class EnvoiSeanceMontreInput(BaseModel):
    seance: dict
    # Disciplines des séances placées avant elle le même jour : distingue deux séances du même sport un même jour
    disciplines_avant: list[str] = Field(default_factory=list, max_length=20)


class SerieMuscuInput(BaseModel):
    reps: int = Field(..., ge=1, le=300)
    poids: float = Field(0.0, ge=0.0, le=500.0)


class ExerciceMuscuInput(BaseModel):
    nom: str = Field(..., min_length=1, max_length=120)
    series: list[SerieMuscuInput] = Field(..., min_length=1)


class SeanceMuscuInput(BaseModel):
    date_act: str
    groupe_musculaire: str = "Full Body / Gainage Triathlon"
    duree_min: float = Field(..., gt=0, le=300)
    rpe: int | None = Field(None, ge=1, le=10)
    bpm_moy: int | None = Field(0, ge=0, le=230)
    bpm_max: int | None = Field(0, ge=0, le=230)
    exercices: list[ExerciceMuscuInput] = Field(..., min_length=1)


class SeanceExcelPatchInput(BaseModel):
    statut_excel: str | None = None
    rpe_reel: str | None = None
    notes: str | None = None


def _maj_z2_automatique(conn) -> dict:
    """Profil de l'athlète ; en mode Z2 automatique, le plafond est d'abord recalculé d'après les dernières données."""
    profil = get_profil_athlete(conn)
    if profil.get("z2_auto"):
        est_z2 = calculer_z2_automatique(conn)
        if est_z2["plafond_z2_bpm"] != profil["plafond_z2_bpm"]:
            conn.execute(
                "UPDATE profil_athlete SET plafond_z2_bpm = ?, date_maj = ? WHERE id = 1",
                (est_z2["plafond_z2_bpm"], datetime.now().strftime("%Y-%m-%d %H:%M")),
            )
            recalculer_temps_z2_activites(conn, est_z2["plafond_z2_bpm"])
            profil = get_profil_athlete(conn)
    return profil


def _sync_garmin_sync() -> dict:
    client = connecter_garmin()

    date_debut = (datetime.now() - timedelta(days=JOURS_SYNCHRO)).strftime("%Y-%m-%d")
    date_fin = datetime.now().strftime("%Y-%m-%d")
    activites = client.get_activities_by_date(date_debut, date_fin) or []

    dates_activites = {
        str(act.get("startTimeLocal") or "")[:10]
        for act in activites
        if act.get("startTimeLocal")
    }
    bilan_recuperation = synchroniser_etat_physiologique(client, dates_activites)

    with get_connection() as conn:
        profil = _maj_z2_automatique(conn)

        nouvelles = 0
        for act in activites:
            act_id = str(act["activityId"])
            if activite_existe(conn, act_id):
                continue

            seance_data = collecter_telemetrie_activite(client, act_id, act, profil=profil)
            sauvegarder_activite(conn, act_id, seance_data)
            nouvelles += 1

        # Séance réimportée dans Garmin Connect sous un nouveau numéro (ex. fichier enrichi BODY BIKE) :
        # l'ancienne version, disparue de Garmin, est retirée pour ne pas compter la séance deux fois
        ids_garmin = {str(act["activityId"]) for act in activites if act.get("activityId") is not None}
        remplacees = reconcilier_activites_remplacees(conn, ids_garmin, date_debut)

        # Les séances du planning réalisées (même jour, même discipline) passent automatiquement à « Fait »
        seances_validees = marquer_seances_realisees(conn)
        appliquer_seuils_auto(conn)  # seuils cochés « auto » : recalculés avec les nouvelles séances

    return {
        "nouvelles_seances": nouvelles,
        "seances_remplacees": len(remplacees),
        "seances_validees": seances_validees,
        "recuperation": bilan_recuperation,
    }


def _enrichir_activites_sync() -> int:
    client = connecter_garmin()
    with get_connection() as conn:
        profil = get_profil_athlete(conn)
        a_enrichir = get_activites_a_enrichir(conn, limit=20)
        enrichies = 0

        for act_id, date_act, sport in a_enrichir:
            if str(act_id).startswith("manual_"):
                continue
            try:
                summary = client.get_activity(act_id) or {}
                resume_fallback = {
                    "activityId": act_id,
                    "activityName": summary.get("activityName", sport),
                    "startTimeLocal": summary.get("startTimeLocal", f"{date_act} 08:00:00"),
                    "activityType": summary.get("activityType", {"typeKey": sport}),
                    "sport": sport,
                }
                seance_data = collecter_telemetrie_activite(
                    client, str(act_id), resume_fallback, profil=profil
                )
                sauvegarder_activite(conn, str(act_id), seance_data)
                enrichies += 1
            except Exception as e:
                print(f"Impossible d'enrichir l'activité {act_id}: {e}")

    return enrichies


def _restaurer_activite_sync(activity_id: str) -> None:
    client = connecter_garmin()
    with get_connection() as conn:
        profil = get_profil_athlete(conn)
        date_prec, sport_prec = restaurer_activite(conn, activity_id)
        summary = client.get_activity(activity_id) or {}
        resume_fallback = {
            "activityId": activity_id,
            "activityName": summary.get("activityName", "Séance restaurée"),
            "startTimeLocal": summary.get(
                "startTimeLocal",
                f"{date_prec or datetime.now().strftime('%Y-%m-%d')} 08:00:00",
            ),
            "activityType": summary.get("activityType", {"typeKey": sport_prec or "running"}),
            "sport": sport_prec or "running",
        }

        seance_data = collecter_telemetrie_activite(
            client, str(activity_id), resume_fallback, profil=profil
        )
        sauvegarder_activite(conn, str(activity_id), seance_data)
        marquer_seances_realisees(conn)


def _sync_coros_sync() -> dict:
    """
    Synchro COROS : activités des JOURS_SYNCHRO derniers jours (fichier FIT complet en priorité, résumé au-delà de
    la limite COROS de 50 fichiers par 24 h) et récupération (HRV, FC de repos, sommeil, état de récupération).
    """
    fin = date.today()
    debut = fin - timedelta(days=JOURS_SYNCHRO)
    with ClientCoros() as client:
        enregistrements = lister_activites(client, debut, fin)
        bilan_recuperation = synchroniser_recuperation(client)

        conn = get_connection()
        try:
            with conn:
                profil = _maj_z2_automatique(conn)
            nouvelles = en_resume = 0
            quota_atteint = False
            # Les plus récentes d'abord : si la limite de fichiers FIT est atteinte, les plus anciennes arrivent en résumé
            for enregistrement in reversed(enregistrements):
                act_id = identifiant_activite(enregistrement["label_id"], enregistrement.get("sport_type"))
                if activite_existe(conn, act_id):
                    continue
                seance = collecter_activite(client, enregistrement, profil, fit_autorise=not quota_atteint)
                quota_atteint = bool(seance.pop("quota_atteint", False)) or quota_atteint
                # Validée séance par séance : une synchro interrompue garde les fichiers FIT déjà obtenus
                with conn:
                    sauvegarder_activite(conn, act_id, seance)
                nouvelles += 1
                en_resume += seance.get("source_donnees") == "coros_resume"
            with conn:
                seances_validees = marquer_seances_realisees(conn)
                appliquer_seuils_auto(conn)
            restantes = compter_activites_coros_a_enrichir(conn)
        finally:
            conn.close()

    return {
        "nouvelles_seances": nouvelles,
        "seances_validees": seances_validees,
        "recuperation": bilan_recuperation,
        "seances_en_resume": en_resume,
        "a_enrichir": restantes,
        "quota_fit_atteint": quota_atteint,
        "quota_fit_restant": quota_fit_restant(),
    }


def _enrichir_coros_sync() -> dict:
    """Complète par leur fichier FIT les séances COROS arrivées en résumé (les plus récentes d'abord)."""
    with ClientCoros() as client:
        conn = get_connection()
        try:
            profil = get_profil_athlete(conn)
            enrichies = 0
            quota_atteint = False
            for act_id, _date, _sport, nom, _dist, _duree in get_activites_coros_a_enrichir(conn, LIMITE_ENRICHISSEMENT_COROS):
                identite = lire_identifiant(act_id)
                if not identite:
                    continue
                label_id, code_sport = identite
                try:
                    contenu = telecharger_fit(client, label_id, code_sport)
                except QuotaFitAtteint:
                    quota_atteint = True
                    break
                except ErreurOutilCoros as exc:
                    print(f"[COROS] Fichier FIT refusé pour {act_id}, nouvel essai au prochain clic : {exc}", flush=True)
                    continue
                except (FitInvalide, FormatCorosInattendu) as exc:
                    contenu = b""
                    print(f"[COROS] Pas de fichier FIT pour {act_id} : {exc}", flush=True)
                if contenu is None:
                    continue  # activité encore en cours sur la montre : réessayée au prochain clic
                seance = seance_depuis_fichier_fit(contenu, profil, nom) if contenu else None
                with conn:
                    if seance:
                        sauvegarder_activite(conn, act_id, seance)
                        enrichies += 1
                    else:
                        # Fichier absent ou illisible chez COROS : la séance garde son résumé et n'est plus
                        # redemandée à chaque clic (chaque essai compte dans la limite de 50 fichiers par 24 h)
                        conn.execute(
                            "UPDATE activites SET source_donnees = 'coros_sans_fit' WHERE activity_id = ?",
                            (act_id,),
                        )
            if enrichies:
                with conn:
                    marquer_seances_realisees(conn)
                    appliquer_seuils_auto(conn)
            restantes = compter_activites_coros_a_enrichir(conn)
        finally:
            conn.close()
    return {
        "seances_enrichies": enrichies,
        "a_enrichir": restantes,
        "quota_fit_atteint": quota_atteint,
        "quota_fit_restant": quota_fit_restant(),
    }


def _restaurer_coros_sync(activity_id: str) -> None:
    """Réimporte une séance COROS de la corbeille (fichier FIT si possible, sinon résumé)."""
    label_id, code_sport = lire_identifiant(activity_id)
    with get_connection() as conn:
        infos = conn.execute(
            "SELECT date_act, distance_km, duree_min FROM activites_ignorees WHERE activity_id = ?",
            (activity_id,),
        ).fetchone()
        profil = get_profil_athlete(conn)
    date_act = str(infos[0] or "")[:10] if infos else ""

    with ClientCoros() as client:
        enregistrement = None
        if date_act:
            # La liste COROS du jour redonne le nom et le résumé de la séance
            jour = date.fromisoformat(date_act)
            try:
                enregistrement = next(
                    (e for e in lister_activites(client, jour - timedelta(days=1), jour + timedelta(days=1))
                     if str(e["label_id"]) == str(label_id)),
                    None,
                )
            except ErreurCoros as exc:
                print(f"[COROS] Liste du {date_act} indisponible : {exc}", flush=True)
        if not enregistrement:
            enregistrement = {
                "label_id": label_id,
                "sport_type": code_sport,
                "date": date_act or None,
                "distance_km": infos[1] if infos else None,
                "duree_min": infos[2] if infos else None,
            }
        seance = collecter_activite(client, enregistrement, profil)
    seance.pop("quota_atteint", None)

    with get_connection() as conn:
        restaurer_activite(conn, activity_id)
        sauvegarder_activite(conn, activity_id, seance)
        marquer_seances_realisees(conn)


def _marque_montre() -> str:
    with get_connection() as conn:
        return get_marque_montre(conn)


def _erreur_http(exc: Exception) -> HTTPException:
    """Erreur d'une synchro de montre traduite en réponse lisible par l'interface."""
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, CorosNonConnecte):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, (ErreurCoros, ErreurConnexionGarmin)):
        return HTTPException(status_code=502, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


# ==============================================================================
# ROUTES MUSCULATION, MONTRE (GARMIN, COROS) & HISTORIQUE DES SÉANCES
# ==============================================================================


@router.post("/musculation")
def enregistrer_musculation(seance: SeanceMuscuInput):
    try:
        with get_connection() as conn:
            act_id = ajouter_seance_musculation(conn, seance.model_dump())
            seances_validees = marquer_seances_realisees(conn)
        return {"status": "ok", "activity_id": act_id, "seances_validees": seances_validees}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/musculation/{activity_id}")
def editer_musculation(activity_id: str, seance: SeanceMuscuInput):
    if not activity_id.startswith("manual_"):
        raise HTTPException(status_code=400, detail="Seules les séances manuelles locales sont modifiables.")
    try:
        with get_connection() as conn:
            ok = modifier_seance_musculation(conn, activity_id, seance.model_dump())
        if not ok:
            raise HTTPException(status_code=404, detail="Séance de musculation introuvable.")
        return {"status": "ok", "activity_id": activity_id}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/sync-montre")
async def synchroniser_montre():
    """Synchro de la montre choisie (bouton « Sync » de l'en-tête) : Garmin ou COROS."""
    marque = _marque_montre()
    try:
        resultat = await asyncio.to_thread(_sync_coros_sync if marque == "coros" else _sync_garmin_sync)
        return {"status": "ok", "marque": marque, **resultat}
    except Exception as e:
        raise _erreur_http(e)


@router.post("/enrichir-activites")
async def enrichir_activites():
    marque = _marque_montre()
    try:
        if marque == "coros":
            resultat = await asyncio.to_thread(_enrichir_coros_sync)
            return {"status": "ok", "marque": marque, **resultat}
        enrichies = await asyncio.to_thread(_enrichir_activites_sync)
        return {"status": "ok", "marque": marque, "seances_enrichies": enrichies}
    except Exception as e:
        raise _erreur_http(e)


@router.post("/envoyer-seance-montre", dependencies=[Depends(exiger_meme_origine)])
async def envoyer_seance_montre(payload: EnvoiSeanceMontreInput):
    """
    Bouton « Envoyer » d'une séance du plan : sur Garmin Connect (séance créée puis planifiée) ou dans le
    calendrier COROS (créée, ou mise à jour si elle y est déjà), selon la montre choisie.
    """
    marque = _marque_montre()
    try:
        if marque == "coros":
            resultat = await asyncio.to_thread(envoyer_seance_coros, payload.seance, payload.disciplines_avant)
        else:
            resultat = await asyncio.to_thread(envoyer_et_planifier_workout, payload.seance)
    except Exception as e:
        raise _erreur_http(e)
    return {**resultat, "status": "ok", "marque": marque}


@router.get("/activite/{activity_id}")
def detail_activite(activity_id: str):
    with get_connection() as conn:
        data = get_activite_par_id(conn, activity_id)
    if not data:
        raise HTTPException(status_code=404, detail="Séance introuvable")
    return data


@router.delete("/activite/{activity_id}")
def effacer_activite(activity_id: str):
    with get_connection() as conn:
        ok = supprimer_activite(conn, activity_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Séance introuvable")
    return {"status": "ok", "activity_id": activity_id}


@router.post("/activite/{activity_id}/restaurer")
async def restaurer_activite_endpoint(activity_id: str):
    # La source se lit dans l'identifiant (coros_... pour COROS), quelle que soit la montre choisie aujourd'hui
    restauration = _restaurer_coros_sync if lire_identifiant(activity_id) else _restaurer_activite_sync
    try:
        await asyncio.to_thread(restauration, activity_id)
        return {"status": "ok", "activity_id": activity_id}
    except Exception as e:
        raise _erreur_http(e)


# ==============================================================================
# ROUTES EXCEL (IMPORT, SUIVI, EXPORT & TRAME DYNAMIQUE DEPUIS PROFIL ACTIF)
# ==============================================================================


@router.post("/importer-planning-excel")
async def importer_planning_excel_endpoint(file: UploadFile = File(...)):
    nom = file.filename or "planning.xlsx"
    if not nom.lower().endswith((".xlsx", ".xlsm", ".xls")):
        raise HTTPException(status_code=400, detail="Format invalide. Importe un fichier Excel (.xlsx).")

    try:
        contenu = await file.read()
        resume = await asyncio.to_thread(importer_fichier_excel, contenu, nom)
        return {
            "status": "ok",
            "message": f"Planning '{nom}' importé ({len(resume.get('semaines', []))} semaines, {len(resume.get('seances', []))} lignes).",
            "planning_excel": resume,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur lecture Excel : {e}")


@router.get("/export-planning-excel")
def exporter_planning_excel_profil():
    """Génère et télécharge un fichier .xlsx pré-structuré selon le profil d'entraînement actif."""
    try:
        with get_connection() as conn:
            profil_entrainement = get_profil_entrainement_actif(conn)
            profil_athlete = get_profil_athlete(conn)

        xlsx_bytes, _ = generer_classeur_excel_profil(profil_entrainement, profil_athlete)
        slug_nom = re.sub(r"[^a-zA-Z0-9_-]+", "_", profil_entrainement.get("nom_profil") or "Profil")
        filename = f"Programme_{slug_nom}.xlsx"

        return StreamingResponse(
            io.BytesIO(xlsx_bytes),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur génération Excel : {e}")


@router.post("/generer-planning-excel-profil")
def generer_et_appliquer_trame_profil():
    """Pré-structure et charge en base la trame Excel issue du profil d'entraînement actif."""
    try:
        with get_connection() as conn:
            profil_entrainement = get_profil_entrainement_actif(conn)
            profil_athlete = get_profil_athlete(conn)

        resume = appliquer_trame_profil_en_base(profil_entrainement, profil_athlete)
        return {
            "status": "ok",
            "message": (
                f"Trame générée depuis « {profil_entrainement.get('nom_profil')} » "
                f"({len(resume.get('semaines', []))} semaines)."
            ),
            "planning_excel": resume,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur génération trame : {e}")


@router.get("/planning-excel")
def lire_planning_excel():
    return charger_planning_excel()


@router.patch("/planning-excel/seance/{seance_id}")
def patch_seance_excel(seance_id: int, payload: SeanceExcelPatchInput):
    with get_connection() as conn:
        ok = maj_seance_excel(
            conn,
            seance_id=seance_id,
            statut_excel=payload.statut_excel,
            rpe_reel=payload.rpe_reel,
            notes=payload.notes,
        )
    if not ok:
        raise HTTPException(status_code=404, detail="Séance Excel introuvable.")
    return {"status": "ok", "planning_excel": charger_planning_excel()}
