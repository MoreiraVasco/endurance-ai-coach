import json
import os
import traceback
from datetime import datetime, timedelta
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from coach_service import generer_plan_ia
from database import (
    activite_existe,
    ajouter_seance_musculation,
    calculer_z2_automatique,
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
    init_db,
    maj_seance_excel,
    modifier_seance_musculation,
    recalculer_temps_z2_activites,
    restaurer_activite,
    sauvegarder_activite,
    sauvegarder_profil_athlete,
    sauvegarder_rapport_coach,
    supprimer_activite,
)
from excel_service import charger_planning_excel, importer_fichier_excel
from garmin_service import (
    calculer_date_seance,
    collecter_telemetrie_activite,
    connecter_garmin,
    envoyer_et_planifier_workout,
    obtenir_lundi_semaine,
    synchroniser_etat_physiologique,
)

app = FastAPI(title="Ironman AI Coach")

if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")


class WorkoutGarminRequest(BaseModel):
    seance: dict


class SerieMuscuItem(BaseModel):
    reps: int
    poids: float = 0.0


class ExerciceMuscuItem(BaseModel):
    nom: str
    series: list[SerieMuscuItem]


class MusculationRequest(BaseModel):
    date_act: str
    groupe_musculaire: str
    duree_min: float
    bpm_moy: int | None = 0
    bpm_max: int | None = 0
    rpe: int | None = None
    exercices: list[ExerciceMuscuItem] = []


class ProfilAthleteRequest(BaseModel):
    poids_kg: float
    ftp_velo_w: int
    allure_seuil_cap: str
    css_natation: str
    plafond_z2_bpm: int
    z2_auto: bool = False


@app.post("/api/profil/recalculer-z2-auto")
def recalculer_z2_auto_local() -> dict:
    """Calcule et applique le plafond Z2 automatique uniquement en base locale (sans toucher à Garmin)."""
    with get_connection() as conn:
        calcul = calculer_z2_automatique(conn)
        nouveau_z2 = calcul["plafond_z2_bpm"]
        maintenant = datetime.now().strftime("%Y-%m-%d %H:%M")
        conn.execute(
            "UPDATE profil_athlete SET plafond_z2_bpm = ?, date_maj = ? WHERE id = 1",
            (nouveau_z2, maintenant),
        )
        nb_seances = recalculer_temps_z2_activites(conn, nouveau_z2)
        profil = get_profil_athlete(conn)
    return {
        "status": "ok",
        "calcul": calcul,
        "seances_recalculees": nb_seances,
        "profil": profil,
    }


@app.get("/api/profil")
def lire_profil_athlete() -> dict:
    """Retourne les seuils physiologiques de l'athlète et ses zones calculées."""
    with get_connection() as conn:
        return get_profil_athlete(conn)


@app.put("/api/profil")
def maj_profil_athlete(req: ProfilAthleteRequest) -> dict:
    """Met à jour les seuils physiologiques de l'athlète dans SQLite."""
    try:
        with get_connection() as conn:
            profil = sauvegarder_profil_athlete(conn, req.model_dump())
        return {"status": "ok", "profil": profil}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/musculation")
def creer_seance_musculation(req: MusculationRequest) -> dict:
    """Enregistre une nouvelle séance de musculation structurée uniquement en local."""
    with get_connection() as conn:
        act_id = ajouter_seance_musculation(conn, req.model_dump())
    return {"status": "ok", "activity_id": act_id}


@app.put("/api/musculation/{activity_id}")
def update_seance_musculation(activity_id: str, req: MusculationRequest) -> dict:
    """Met à jour une séance de musculation existante dans la base locale."""
    with get_connection() as conn:
        modifiee = modifier_seance_musculation(conn, activity_id, req.model_dump())
    if not modifiee:
        raise HTTPException(status_code=404, detail="Séance de musculation introuvable.")
    return {"status": "ok", "activity_id": activity_id}


@app.post("/api/sync-garmin")
def sync_garmin() -> dict:
    """Synchronise les nouvelles séances Garmin avec l'intégralité de leur télémétrie."""
    try:
        garmin = connecter_garmin()
        activities = garmin.get_activities(0, 15)
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Erreur connexion Garmin : {e}")

    nouvelles = 0
    dates_physio = set()
    with get_connection() as conn:
        for act in activities:
            act_id = str(act["activityId"])
            if activite_existe(conn, act_id):
                continue
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Extraction complète séance {act_id}...", flush=True)
            data_complete = collecter_telemetrie_activite(garmin, act_id, act)
            sauvegarder_activite(conn, act_id, data_complete)
            dates_physio.add(data_complete["date_act"])
            nouvelles += 1

    synchroniser_etat_physiologique(garmin, dates_physio)
    with get_connection() as conn:
        profil = get_profil_athlete(conn)
        if profil.get("z2_auto"):
            nouveau_z2 = calculer_z2_automatique(conn)["plafond_z2_bpm"]
            if nouveau_z2 != profil["plafond_z2_bpm"]:
                conn.execute(
                    "UPDATE profil_athlete SET plafond_z2_bpm = ?, date_maj = ? WHERE id = 1",
                    (nouveau_z2, datetime.now().strftime("%Y-%m-%d %H:%M")),
                )
                recalculer_temps_z2_activites(conn, nouveau_z2)
    return {"status": "ok", "nouvelles_seances": nouvelles}


@app.post("/api/enrichir-activites")
def enrichir_activites() -> dict:
    """Retélécharge toute la télémétrie précise pour les séances Garmin déjà présentes en base."""
    try:
        garmin = connecter_garmin()
        activities = garmin.get_activities(0, 20)
        map_resumes = {str(a["activityId"]): a for a in activities}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Erreur connexion Garmin : {e}")

    mises_a_jour = 0
    dates_physio = set()
    with get_connection() as conn:
        for act_id, date_act, sport in get_activites_a_enrichir(conn, limit=20):
            if act_id.startswith("manual_"):
                continue
            resume = map_resumes.get(act_id, {"startTimeLocal": date_act, "activityType": {"typeKey": sport}})
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Enrichissement séance {act_id}...", flush=True)
            data_complete = collecter_telemetrie_activite(garmin, act_id, resume)
            sauvegarder_activite(conn, act_id, data_complete)
            dates_physio.add(data_complete["date_act"])
            mises_a_jour += 1

    synchroniser_etat_physiologique(garmin, dates_physio)
    return {"status": "ok", "seances_enrichies": mises_a_jour}


@app.post("/api/generer-training")
def generer_training() -> dict:
    """Génère le bilan (planning Excel actif en SQLite, profil, découplage, ACWR, macro 8 sem, EF) via Gemini."""
    with get_connection() as conn:
        profil_athlete = get_profil_athlete(conn)
        donnees_semaine, recuperation_semaine = get_donnees_semaine_coach(conn)
        historique_plans = get_historique_plans_coach(conn, limit=3)
        analyses_macro = get_analyses_macro_8_semaines(conn)
        planning_excel = get_contexte_macro_planning(conn)

    if not donnees_semaine:
        raise HTTPException(status_code=400, detail="Aucune séance dans ironman.db : clique d'abord sur « Sync Garmin ».")

    try:
        json_valide = generer_plan_ia(
            donnees_semaine,
            recuperation_semaine,
            historique_plans,
            analyses_macro,
            profil_athlete,
            planning_excel,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Erreur API Gemini : {e}")

    with get_connection() as conn:
        sauvegarder_rapport_coach(conn, json_valide)

    return {"status": "ok"}


@app.post("/api/envoyer-workout-garmin")
def envoyer_workout_garmin(req: WorkoutGarminRequest) -> dict:
    """Envoie une séance structurée sur Garmin Connect et la planifie sur le calendrier."""
    try:
        return envoyer_et_planifier_workout(req.seance)
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Erreur envoi Garmin : {e}")


@app.get("/api/activite/{activity_id}")
def get_activite_detail(activity_id: str) -> dict:
    """Retourne toute la télémétrie stockée et le découplage aérobie isolé pour une séance."""
    with get_connection() as conn:
        detail = get_activite_par_id(conn, activity_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Séance introuvable.")
    return detail


@app.delete("/api/activite/{activity_id}")
def delete_activite(activity_id: str) -> dict:
    """Supprime une séance enregistrée de la base locale."""
    with get_connection() as conn:
        supprimee = supprimer_activite(conn, activity_id)
    if not supprimee:
        raise HTTPException(status_code=404, detail="Séance introuvable.")
    return {"status": "ok", "activity_id": activity_id}


@app.post("/api/activite/{activity_id}/restaurer")
def restore_activite(activity_id: str) -> dict:
    """Retire une séance des ignorées et la réimporte immédiatement depuis Garmin."""
    with get_connection() as conn:
        date_sauvegardee, sport_sauvegarde = restaurer_activite(conn, activity_id)

    try:
        garmin = connecter_garmin()
        full_act = garmin.get_activity(activity_id)
        summary = full_act.get("summaryDTO", {}) if isinstance(full_act, dict) else {}
        act_type = (
            (full_act.get("activityTypeDTO") or full_act.get("activityType"))
            if isinstance(full_act, dict)
            else None
        ) or {}
        if not act_type.get("typeKey") and sport_sauvegarde:
            act_type = {"typeKey": sport_sauvegarde}

        resume = {
            "activityName": full_act.get("activityName") if isinstance(full_act, dict) else None,
            "activityType": act_type,
            "startTimeLocal": (
                (full_act.get("startTimeLocal") if isinstance(full_act, dict) else None)
                or summary.get("startTimeLocal")
                or date_sauvegardee
                or ""
            ),
        }
        data_complete = collecter_telemetrie_activite(garmin, activity_id, resume)
        with get_connection() as conn:
            sauvegarder_activite(conn, activity_id, data_complete)
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Séance débloquée, mais erreur lors du réimport Garmin : {e}",
        )

    return {"status": "ok", "activity_id": activity_id}


@app.post("/api/importer-planning-excel")
async def importer_planning_excel_route(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm", ".xls")):
        raise HTTPException(status_code=400, detail="Format invalide : sélectionne un fichier .xlsx, .xlsm ou .xls")
    contenu = await file.read()
    try:
        payload = importer_fichier_excel(contenu, file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Erreur lecture Excel : {exc}")

    sc = payload["semaine_a_planifier"]
    return {
        "message": f"Planning « {file.filename} » importé en base ({len(payload['semaines'])} sem. • Cap : {sc['semaine_code']}, {sc['volume_total_min']} min).",
        "planning_excel": payload,
    }


class SeanceExcelPatchRequest(BaseModel):
    statut_excel: str | None = None
    rpe_reel: str | None = None
    notes: str | None = None


@app.get("/api/planning-excel")
def get_planning_excel_complet() -> dict:
    """Retourne l'intégralité du classeur Excel importé (hebdo, quotidien, repères, règles, feuilles brutes)."""
    return charger_planning_excel()


@app.patch("/api/planning-excel/seance/{seance_id}")
def patch_seance_planning_excel(seance_id: int, req: SeanceExcelPatchRequest) -> dict:
    """Met à jour le statut, le RPE réel ou les notes d'une séance du planning Excel."""
    with get_connection() as conn:
        ok = maj_seance_excel(conn, seance_id, req.statut_excel, req.rpe_reel, req.notes)
    if not ok:
        raise HTTPException(status_code=404, detail="Séance Excel introuvable.")
    return {"status": "ok", "id": seance_id, "planning_excel": charger_planning_excel()}


@app.get("/api/dashboard")
def get_dashboard_data() -> dict:
    """Retourne les 15 dernières séances, le profil athlète, l'état physio, la vue macro et le rapport IA."""
    with get_connection() as conn:
        acts, rapport, physio = get_donnees_dashboard(conn)
        ignorees = get_activites_ignorees(conn)
        macro = get_analyses_macro_8_semaines(conn)
        profil = get_profil_athlete(conn)

    rapport_formate = None
    if rapport:
        date_gen_str, contenu_str = rapport[0], rapport[1]
        try:
            date_ref = datetime.strptime(date_gen_str[:10], "%Y-%m-%d").date()
        except Exception:
            date_ref = datetime.now().date()

        lundi_sem = obtenir_lundi_semaine(date_ref)
        dimanche_sem = lundi_sem + timedelta(days=6)
        num_semaine = lundi_sem.isocalendar()[1]

        plan_dict = json.loads(contenu_str)
        for seance in plan_dict.get("programme_semaine_suivante", []):
            d_iso = calculer_date_seance(seance.get("jour", ""), date_ref)
            seance["date_iso"] = d_iso
            seance["date_fr"] = datetime.strptime(d_iso, "%Y-%m-%d").strftime("%d/%m")

        rapport_formate = {
            "date": date_gen_str,
            "numero_semaine": num_semaine,
            "periode_semaine": f"{lundi_sem.strftime('%d/%m')} au {dimanche_sem.strftime('%d/%m/%Y')}",
            "contenu": json.dumps(plan_dict, ensure_ascii=False),
        }

    return {
        "activites": acts,
        "rapport": rapport_formate,
        "physio": physio,
        "ignorees": ignorees,
        "macro": macro,
        "profil": profil,
        "planning_excel": charger_planning_excel(),
    }


@app.get("/")
def dashboard():
    """Sert l'interface web locale."""
    index_path = os.path.join("static", "index.html")
    if not os.path.exists(index_path):
        return HTMLResponse("<h1>Fichier static/index.html manquant.</h1>", status_code=404)
    return FileResponse(index_path)


init_db()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)