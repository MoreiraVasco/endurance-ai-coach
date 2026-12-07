import asyncio
import json
from datetime import date, datetime, timedelta
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from config import GARMIN_EMAIL, GARMIN_PASSWORD
from core.database import get_connection
from core.repositories import (
    get_activites_ignorees,
    get_analyses_macro_8_semaines,
    get_contexte_macro_planning,
    get_donnees_dashboard,
    get_donnees_semaine_coach,
    get_historique_plans_coach,
    get_profil_athlete,
    get_profil_entrainement_actif,
    lister_profils_entrainement,
    marquer_seances_realisees,
    sauvegarder_rapport_coach,
)
from core.utils import date_du_jour_semaine, lundi_semaine_cible
from services.coach_unifier import synchroniser_plan_hebdo_vers_macro
from services.excel_service import charger_planning_excel
from services.garmin_service import envoyer_et_planifier_workout
from services.prompts import generer_plan_ia

router = APIRouter(prefix="/api", tags=["Coach IA & Dashboard"])


class WorkoutGarminInput(BaseModel):
    seance: dict


class EtatFormeInput(BaseModel):
    """État de forme déclaré avant la génération du training de la semaine (facultatif)."""
    etat: Literal["rien", "bien", "fatigue", "malade", "blessure"] = "rien"
    precisions: str = Field("", max_length=500)
    disciplines_a_eviter: list[Literal["natation", "velo", "course", "renfo"]] = Field(default_factory=list)


def _generer_training_sync(etat_forme: dict | None = None) -> dict:
    with get_connection() as conn:
        profil_athlete = get_profil_athlete(conn)
        profil_entrainement = get_profil_entrainement_actif(conn)
        donnees_semaine, recuperation_semaine = get_donnees_semaine_coach(conn)
        historique_plans = get_historique_plans_coach(conn, limit=3)
        analyses_macro = get_analyses_macro_8_semaines(conn)
        planning_excel = get_contexte_macro_planning(conn)
        nb_activites_total = conn.execute("SELECT COUNT(*) FROM activites").fetchone()[0]

    # Une semaine sans séance n'est pas bloquante (reprise après coupure) : le contexte signale
    # alors la date de la dernière séance. Seule une base totalement vide empêche la génération.
    if not donnees_semaine and not recuperation_semaine and nb_activites_total == 0:
        raise ValueError("Aucune donnée disponible. Synchronise Garmin ou ajoute une séance de musculation d'abord.")

    json_valide = generer_plan_ia(
        donnees_semaine=donnees_semaine,
        recuperation_semaine=recuperation_semaine,
        historique_plans=historique_plans,
        analyses_macro=analyses_macro,
        profil_athlete=profil_athlete,
        planning_excel=planning_excel,
        profil_entrainement=profil_entrainement,
        etat_forme=etat_forme,
    )
    plan_obj = json.loads(json_valide)

    with get_connection() as conn:
        sync_info = synchroniser_plan_hebdo_vers_macro(conn, plan_obj)
        if sync_info:
            plan_obj["semaine_macro_synchronisee"] = sync_info
            marquer_seances_realisees(conn)
        sauvegarder_rapport_coach(conn, json.dumps(plan_obj, ensure_ascii=False))

    return plan_obj


def _envoyer_workout_sync(seance: dict) -> dict:
    if not GARMIN_EMAIL or not GARMIN_PASSWORD:
        raise ValueError("Identifiants Garmin manquants dans .env")
    return envoyer_et_planifier_workout(seance)


@router.get("/dashboard")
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

        lundi_cible = lundi_semaine_cible(date_ref)
        contenu_enrichi = contenu_str
        try:
            plan_obj = json.loads(contenu_str)
            # Les plans récents mémorisent leur semaine cible : elle prime sur le recalcul depuis la date.
            lundi_plan = str((plan_obj.get("semaine_cible") or {}).get("lundi") or "")[:10]
            if lundi_plan:
                lundi_cible = date.fromisoformat(lundi_plan)
            for s in plan_obj.get("programme_semaine_suivante", []):
                date_iso_str = str(s.get("date_iso") or "")[:10] or date_du_jour_semaine(lundi_cible, s.get("jour", ""))
                dt_seance = datetime.strptime(date_iso_str, "%Y-%m-%d").date()
                s["date_iso"] = date_iso_str
                s["date_fr"] = dt_seance.strftime("%d/%m")
            contenu_enrichi = json.dumps(plan_obj, ensure_ascii=False)
        except Exception:
            pass

        dimanche_cible = lundi_cible + timedelta(days=6)
        numero_semaine = lundi_cible.isocalendar()[1]
        periode_semaine = f"{lundi_cible.strftime('%d/%m')} au {dimanche_cible.strftime('%d/%m/%Y')}"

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


@router.post("/generer-training")
async def generer_training(etat_forme: EtatFormeInput | None = None):
    try:
        plan = await asyncio.to_thread(
            _generer_training_sync, etat_forme.model_dump() if etat_forme else None
        )
        return {"status": "ok", "plan": plan}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/envoyer-workout-garmin")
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