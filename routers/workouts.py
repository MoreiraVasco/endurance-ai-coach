import asyncio
import io
import re
from datetime import datetime, timedelta
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from config import GARMIN_EMAIL, GARMIN_PASSWORD, JOURS_SYNCHRO
from core.database import get_connection
from core.repositories import (
    activite_existe,
    ajouter_seance_musculation,
    get_activite_par_id,
    get_activites_a_enrichir,
    get_profil_athlete,
    get_profil_entrainement_actif,
    maj_seance_excel,
    marquer_seances_realisees,
    modifier_seance_musculation,
    restaurer_activite,
    sauvegarder_activite,
    supprimer_activite,
)
from services.excel_service import (
    appliquer_trame_profil_en_base,
    charger_planning_excel,
    generer_classeur_excel_profil,
    importer_fichier_excel,
)
from services.garmin_service import (
    collecter_telemetrie_activite,
    connecter_garmin,
    synchroniser_etat_physiologique,
)
from services.metrics_service import (
    calculer_z2_automatique,
    recalculer_temps_z2_activites,
)

router = APIRouter(prefix="/api", tags=["Séances, Garmin & Excel"])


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


def _sync_garmin_sync() -> dict:
    if not GARMIN_EMAIL or not GARMIN_PASSWORD:
        raise ValueError("Identifiants Garmin manquants dans .env")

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
        profil = get_profil_athlete(conn)
        plafond_z2 = profil["plafond_z2_bpm"]

        if profil.get("z2_auto"):
            est_z2 = calculer_z2_automatique(conn)
            if est_z2["plafond_z2_bpm"] != plafond_z2:
                plafond_z2 = est_z2["plafond_z2_bpm"]
                conn.execute(
                    "UPDATE profil_athlete SET plafond_z2_bpm = ?, date_maj = ? WHERE id = 1",
                    (plafond_z2, datetime.now().strftime("%Y-%m-%d %H:%M")),
                )
                recalculer_temps_z2_activites(conn, plafond_z2)
                profil = get_profil_athlete(conn)

        nouvelles = 0
        for act in activites:
            act_id = str(act["activityId"])
            if activite_existe(conn, act_id):
                continue

            seance_data = collecter_telemetrie_activite(client, act_id, act, profil=profil)
            sauvegarder_activite(conn, act_id, seance_data)
            nouvelles += 1

        # Les séances du planning réalisées (même jour, même discipline) passent automatiquement à « Fait »
        seances_validees = marquer_seances_realisees(conn)

    return {
        "nouvelles_seances": nouvelles,
        "seances_validees": seances_validees,
        "recuperation": bilan_recuperation,
    }


def _enrichir_activites_sync() -> int:
    if not GARMIN_EMAIL or not GARMIN_PASSWORD:
        raise ValueError("Identifiants Garmin manquants dans .env")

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
    if not GARMIN_EMAIL or not GARMIN_PASSWORD:
        raise ValueError("Identifiants Garmin manquants dans .env")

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


# ==============================================================================
# ROUTES MUSCULATION, GARMIN & HISTORIQUE DES SÉANCES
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


@router.post("/sync-garmin")
async def synchroniser_garmin():
    try:
        resultat = await asyncio.to_thread(_sync_garmin_sync)
        return {"status": "ok", **resultat}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/enrichir-activites")
async def enrichir_activites():
    try:
        enrichies = await asyncio.to_thread(_enrichir_activites_sync)
        return {"status": "ok", "seances_enrichies": enrichies}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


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
    try:
        await asyncio.to_thread(_restaurer_activite_sync, activity_id)
        return {"status": "ok", "activity_id": activity_id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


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
