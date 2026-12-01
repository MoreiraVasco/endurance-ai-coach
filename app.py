import asyncio
import io
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from coach_service import generer_plan_ia
from config import GARMIN_EMAIL, GARMIN_PASSWORD, JOURS_SYNCHRO
from database import (
    activer_profil_entrainement,
    activite_existe,
    ajouter_seance_musculation,
    calculer_z2_automatique,
    creer_profil_entrainement,
    get_activite_par_id,
    get_activites_a_enrichir,
    get_activites_ignorees,
    get_analyses_macro_8_semaines,
    get_connection,
    get_contexte_macro_planning,
    get_donnees_dashboard,
    get_donnees_semaine_coach,
    get_historique_plans_coach,
    get_profil_athlete,
    get_profil_entrainement_actif,
    get_profil_entrainement_par_id,
    init_db,
    lister_profils_entrainement,
    maj_seance_excel,
    modifier_profil_entrainement,
    modifier_seance_musculation,
    recalculer_temps_z2_activites,
    restaurer_activite,
    sauvegarder_activite,
    sauvegarder_profil_athlete,
    sauvegarder_rapport_coach,
    supprimer_activite,
    supprimer_profil_entrainement,
)
from excel_service import (
    appliquer_trame_profil_en_base,
    charger_planning_excel,
    generer_classeur_excel_profil,
    importer_fichier_excel,
)
from garmin_service import (
    calculer_date_seance,
    collecter_telemetrie_activite,
    connecter_garmin,
    envoyer_et_planifier_workout,
    obtenir_lundi_semaine,
    synchroniser_etat_physiologique,
)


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


class ProfilAthleteInput(BaseModel):
    poids_kg: float = Field(..., ge=35.0, le=200.0)
    ftp_velo_w: int = Field(..., ge=50, le=600)
    allure_seuil_cap: str = Field(..., min_length=3, max_length=10)
    css_natation: str = Field(..., min_length=3, max_length=10)
    plafond_z2_bpm: int = Field(..., ge=100, le=200)
    z2_auto: bool = False


class ProfilEntrainementInput(BaseModel):
    nom_profil: str = Field(..., min_length=1, max_length=120)
    nom_competition: str = Field("", max_length=160)
    date_competition: str = Field("", max_length=20)
    format_epreuve: str = Field("Ironman (3,8 / 180 / 42,2 km)", max_length=120)
    objectif_principal: str = Field("", max_length=250)
    objectif_chrono: str = Field("", max_length=80)
    nb_natation: int = Field(2, ge=0, le=14)
    nb_velo: int = Field(3, ge=0, le=14)
    nb_course: int = Field(3, ge=0, le=14)
    nb_renfo: int = Field(1, ge=0, le=14)
    quotas_ia_auto: bool = False
    volume_hebdo_cible_h: float = Field(10.5, ge=0.5, le=45.0)
    duree_max_sortie_longue_velo: int = Field(240, ge=0, le=720)
    distance_max_sortie_longue_cap: float = Field(24.0, ge=0.0, le=100.0)
    sortie_longue_ia_auto: bool = False
    jours_fixes: dict[str, list[str]] = Field(default_factory=dict)
    jours_repos: list[str] = Field(default_factory=list)
    regles_agencement: list[str] = Field(default_factory=list)
    materiel_disponible: str = Field("", max_length=600)
    consignes_specifiques: str = Field("", max_length=1500)
    activer: bool = True


class WorkoutGarminInput(BaseModel):
    seance: dict


class SeanceExcelPatchInput(BaseModel):
    statut_excel: str | None = None
    rpe_reel: str | None = None
    notes: str | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    os.makedirs("static", exist_ok=True)
    yield


app = FastAPI(title="Ironman AI Coach", lifespan=lifespan)
os.makedirs("static", exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")


def _sync_garmin_sync() -> int:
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
    synchroniser_etat_physiologique(client, dates_activites)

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

    return nouvelles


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


def _generer_training_sync() -> dict:
    with get_connection() as conn:
        profil_athlete = get_profil_athlete(conn)
        profil_entrainement = get_profil_entrainement_actif(conn)
        donnees_semaine, recuperation_semaine = get_donnees_semaine_coach(conn)
        historique_plans = get_historique_plans_coach(conn, limit=3)
        analyses_macro = get_analyses_macro_8_semaines(conn)
        planning_excel = get_contexte_macro_planning(conn)

    if not donnees_semaine and not recuperation_semaine:
        raise ValueError("Aucune donnée disponible. Synchronise Garmin ou ajoute une séance de musculation d'abord.")

    json_valide = generer_plan_ia(
        donnees_semaine=donnees_semaine,
        recuperation_semaine=recuperation_semaine,
        historique_plans=historique_plans,
        analyses_macro=analyses_macro,
        profil_athlete=profil_athlete,
        planning_excel=planning_excel,
        profil_entrainement=profil_entrainement,
    )
    with get_connection() as conn:
        sauvegarder_rapport_coach(conn, json_valide)

    return json.loads(json_valide)


def _envoyer_workout_sync(seance: dict) -> dict:
    if not GARMIN_EMAIL or not GARMIN_PASSWORD:
        raise ValueError("Identifiants Garmin manquants dans .env")
    return envoyer_et_planifier_workout(seance)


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


@app.get("/")
def lire_interface():
    return FileResponse("static/index.html")


@app.get("/api/dashboard")
def obtenir_dashboard():
    with get_connection() as conn:
        acts, rapport, physio = get_donnees_dashboard(conn)
        ignorees = get_activites_ignorees(conn)
        macro = get_analyses_macro_8_semaines(conn)
        profil = get_profil_athlete(conn)
        profil_entrainement_actif = get_profil_entrainement_actif(conn)
        profils_entrainement = lister_profils_entrainement(conn)

    planning_excel = charger_planning_excel()

    rapport_data = None
    if rapport:
        date_gen_str, contenu_str = rapport
        try:
            date_ref = datetime.strptime(date_gen_str[:10], "%Y-%m-%d").date()
        except Exception:
            date_ref = datetime.now().date()

        lundi_cible = obtenir_lundi_semaine(date_ref)
        dimanche_cible = lundi_cible + timedelta(days=6)
        numero_semaine = lundi_cible.isocalendar()[1]
        periode_semaine = f"{lundi_cible.strftime('%d/%m')} au {dimanche_cible.strftime('%d/%m/%Y')}"

        try:
            plan_obj = json.loads(contenu_str)
            for s in plan_obj.get("programme_semaine_suivante", []):
                date_iso_str = calculer_date_seance(s.get("jour", ""), date_ref)
                dt_seance = datetime.strptime(date_iso_str, "%Y-%m-%d").date()
                s["date_iso"] = date_iso_str
                s["date_fr"] = dt_seance.strftime("%d/%m")
            contenu_enrichi = json.dumps(plan_obj, ensure_ascii=False)
        except Exception:
            contenu_enrichi = contenu_str

        rapport_data = {
            "date": date_gen_str,
            "numero_semaine": numero_semaine,
            "periode_semaine": periode_semaine,
            "contenu": contenu_enrichi,
        }

    return {
        "profil": profil,
        "profil_entrainement": profil_entrainement_actif,
        "profils_entrainement": profils_entrainement,
        "activites": acts,
        "rapport": rapport_data,
        "physio": physio,
        "ignorees": ignorees,
        "macro": macro,
        "planning_excel": planning_excel,
    }


# ==============================================================================
# ROUTES PROFILS D'ENTRAÎNEMENT & OBJECTIFS (MULTI-PROFILS COMMUTABLES)
# ==============================================================================

@app.get("/api/profils")
def api_lister_profils():
    with get_connection() as conn:
        profils = lister_profils_entrainement(conn)
        actif = get_profil_entrainement_actif(conn)
    return {"profils": profils, "profil_actif": actif}


@app.post("/api/profils")
def api_creer_profil(payload: ProfilEntrainementInput):
    try:
        with get_connection() as conn:
            data = payload.model_dump()
            activer = bool(data.pop("activer", True))
            cree = creer_profil_entrainement(conn, data, activer=activer)
            profils = lister_profils_entrainement(conn)
            actif = get_profil_entrainement_actif(conn)
        return {
            "status": "ok",
            "profil": cree,
            "profil_actif": actif,
            "profils": profils,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.put("/api/profils/{profil_id}")
def api_modifier_profil(profil_id: int, payload: ProfilEntrainementInput):
    try:
        with get_connection() as conn:
            data = payload.model_dump()
            data["est_actif"] = bool(data.pop("activer", False))
            modifie = modifier_profil_entrainement(conn, profil_id, data)
            if not modifie:
                raise HTTPException(status_code=404, detail="Profil d'entraînement introuvable.")
            profils = lister_profils_entrainement(conn)
            actif = get_profil_entrainement_actif(conn)
        return {
            "status": "ok",
            "profil": modifie,
            "profil_actif": actif,
            "profils": profils,
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/profils/{profil_id}")
def api_supprimer_profil(profil_id: int):
    try:
        with get_connection() as conn:
            supprime = supprimer_profil_entrainement(conn, profil_id)
            if not supprime:
                raise HTTPException(status_code=404, detail="Profil d'entraînement introuvable.")
            profils = lister_profils_entrainement(conn)
            actif = get_profil_entrainement_actif(conn)
        return {
            "status": "ok",
            "profil_actif": actif,
            "profils": profils,
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/profils/{profil_id}/activer")
def api_activer_profil(profil_id: int):
    try:
        with get_connection() as conn:
            active = activer_profil_entrainement(conn, profil_id)
            if not active:
                raise HTTPException(status_code=404, detail="Profil d'entraînement introuvable.")
            profils = lister_profils_entrainement(conn)
        return {
            "status": "ok",
            "profil_actif": active,
            "profils": profils,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==============================================================================
# ROUTES PROFIL PHYSIOLOGIQUE (SEUILS & ZONES)
# ==============================================================================

@app.get("/api/profil")
def lire_profil():
    with get_connection() as conn:
        return get_profil_athlete(conn)


@app.put("/api/profil")
def mettre_a_jour_profil(payload: ProfilAthleteInput):
    try:
        with get_connection() as conn:
            profil = sauvegarder_profil_athlete(conn, payload.model_dump())
        return {"status": "ok", "profil": profil}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/profil/recalculer-z2-auto")
def recalculer_z2_auto_endpoint():
    try:
        with get_connection() as conn:
            estimation = calculer_z2_automatique(conn)
            nouveau_z2 = estimation["plafond_z2_bpm"]
            conn.execute(
                "UPDATE profil_athlete SET plafond_z2_bpm = ?, z2_auto = 1, date_maj = ? WHERE id = 1",
                (nouveau_z2, datetime.now().strftime("%Y-%m-%d %H:%M")),
            )
            nb_acts = recalculer_temps_z2_activites(conn, nouveau_z2)
            profil = get_profil_athlete(conn)
        return {
            "status": "ok",
            "calcul": estimation,
            "seances_recalculees": nb_acts,
            "profil": profil,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==============================================================================
# ROUTES MUSCULATION, GARMIN & COACH IA
# ==============================================================================

@app.post("/api/musculation")
def enregistrer_musculation(seance: SeanceMuscuInput):
    try:
        with get_connection() as conn:
            act_id = ajouter_seance_musculation(conn, seance.model_dump())
        return {"status": "ok", "activity_id": act_id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.put("/api/musculation/{activity_id}")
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


@app.post("/api/sync-garmin")
async def synchroniser_garmin():
    try:
        nouvelles = await asyncio.to_thread(_sync_garmin_sync)
        return {"status": "ok", "nouvelles_seances": nouvelles}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/enrichir-activites")
async def enrichir_activites():
    try:
        enrichies = await asyncio.to_thread(_enrichir_activites_sync)
        return {"status": "ok", "seances_enrichies": enrichies}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/generer-training")
async def generer_training():
    try:
        plan = await asyncio.to_thread(_generer_training_sync)
        return {"status": "ok", "plan": plan}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/envoyer-workout-garmin")
async def envoyer_workout_garmin(payload: WorkoutGarminInput):
    try:
        res = await asyncio.to_thread(_envoyer_workout_sync, payload.seance)
        return {
            "status": "ok",
            "workout_id": res.get("workout_id"),
            "date_planifiee": res.get("date_planifiee"),
            "nom_workout": res.get("nom_workout"),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/activite/{activity_id}")
def detail_activite(activity_id: str):
    with get_connection() as conn:
        data = get_activite_par_id(conn, activity_id)
    if not data:
        raise HTTPException(status_code=404, detail="Séance introuvable")
    return data


@app.delete("/api/activite/{activity_id}")
def effacer_activite(activity_id: str):
    with get_connection() as conn:
        ok = supprimer_activite(conn, activity_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Séance introuvable")
    return {"status": "ok", "activity_id": activity_id}


@app.post("/api/activite/{activity_id}/restaurer")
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

@app.post("/api/importer-planning-excel")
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


@app.get("/api/export-planning-excel")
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


@app.post("/api/generer-planning-excel-profil")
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


@app.get("/api/planning-excel")
def lire_planning_excel():
    return charger_planning_excel()


@app.patch("/api/planning-excel/seance/{seance_id}")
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