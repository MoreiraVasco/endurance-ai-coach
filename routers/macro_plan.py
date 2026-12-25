import asyncio
import re
import traceback
from datetime import date, datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from core.database import get_connection
from core.repo_profils import activer_profil_entrainement, get_profil_athlete
from core.utils import lundi_semaine_cible
from services.excel_macro_exporter import build_macro_plan_xlsx
from services import progression
from services.excel_service import importer_fichier_excel
from services.gemini_macro_planner import effacer_generation_en_cours, generate_macro_plan_with_gemini
from services.strategie_blocs import enregistrer_strategie, lire_strategie, strategie_affichee
from services.telemetry_aggregator import build_28d_context

router = APIRouter(prefix="/api/macro-plan", tags=["Macro Planning IA"])


def _generer_macro_plan_sync(weeks: int, profile_id: int | None) -> tuple[bytes, str, dict]:
    progression.etape("Lecture de ton profil et de tes 28 derniers jours d'entraînement")
    today = date.today()
    # Même règle que le Coach Hebdo : S01 = semaine en cours (lundi-vendredi) ou suivante (week-end)
    start_monday = lundi_semaine_cible(today)

    with get_connection() as conn:
        context = build_28d_context(conn=conn, profile_id=profile_id)

    profil_actif = context["profil_entrainement_actif"]
    date_comp_str = (profil_actif.get("date_competition") or "").strip()[:10]
    race_date: str | None = None

    if date_comp_str:
        try:
            d_comp = datetime.strptime(date_comp_str, "%Y-%m-%d").date()
            if d_comp >= start_monday:
                race_date = d_comp.isoformat()
        except ValueError:
            pass

    if weeks <= 0:
        if not race_date:
            raise ValueError(
                "Aucune date de compétition future valide n'est enregistrée sur ce profil. "
                "Renseigne et enregistre la date de course dans « Objectif & Profil » avant de lancer le mode Auto."
            )
        d_comp = date.fromisoformat(race_date)
        nb_semaines = ((d_comp - start_monday).days // 7) + 1
        nb_semaines = max(1, min(52, nb_semaines))
    else:
        nb_semaines = max(1, min(52, int(weeks)))

    macro_plan = generate_macro_plan_with_gemini(
        context=context,
        num_weeks=nb_semaines,
        start_monday=start_monday.isoformat(),
        race_date=race_date,
    )

    progression.etape("Création du fichier Excel et import dans ton planning")
    xlsx_stream = build_macro_plan_xlsx(plan=macro_plan, context=context)
    xlsx_bytes = xlsx_stream.getvalue()

    nom_profil = profil_actif.get("nom_profil") or "Profil"
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", nom_profil)
    filename = f"Macro_Planning_IA_{slug}_{nb_semaines}sem_{start_monday.isoformat()}.xlsx"

    # Le plan importé devient la référence du Coach Hebdo : le profil pour lequel il a été construit
    # doit donc être le profil actif (sinon le coach hebdo arbitrerait avec d'autres quotas/objectifs).
    if profile_id is not None and profil_actif.get("id") is not None:
        with get_connection() as conn:
            activer_profil_entrainement(conn, int(profil_actif["id"]))

    resume_planning = importer_fichier_excel(xlsx_bytes, filename)
    enregistrer_strategie(macro_plan.strategie_blocs)
    # Plan complet importé : la génération n'a plus rien à reprendre
    effacer_generation_en_cours()
    if macro_plan.semaines_reprises and isinstance(resume_planning, dict):
        resume_planning["semaines_reprises"] = macro_plan.semaines_reprises
    if macro_plan.ia and isinstance(resume_planning, dict):
        resume_planning["ia"] = macro_plan.ia
    return xlsx_bytes, filename, resume_planning


@router.get("/blocs")
def lire_blocs():
    """Thème de chaque bloc du macro-planning actif et séances clés de ses semaines."""
    with get_connection() as conn:
        return strategie_affichee(lire_strategie(conn), get_profil_athlete(conn), date.today())


@router.post("/export-xlsx")
async def export_macro_planning_excel(
    weeks: int = Query(default=0, ge=0, le=52),
    profile_id: int | None = Query(default=None),
    suivi: Annotated[str | None, Query(pattern=progression.MOTIF_IDENTIFIANT)] = None,
) -> StreamingResponse:
    # `suivi` : identifiant choisi par l'interface pour afficher l'avancement (GET /api/progression/{suivi})
    with progression.suivre(suivi, "Macro-planning IA"):
        try:
            xlsx_bytes, filename, resume = await asyncio.to_thread(
                _generer_macro_plan_sync, weeks, profile_id
            )
        except ValueError as exc:
            traceback.print_exc()
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            traceback.print_exc()
            raise HTTPException(
                status_code=500,
                detail=f"Échec de la génération du macro-planning : {exc}",
            ) from exc

    entetes = {"Content-Disposition": f'attachment; filename="{filename}"'}
    # Semaines reprises d'une génération interrompue, signalées par l'interface
    reprises = resume.get("semaines_reprises") if isinstance(resume, dict) else None
    if reprises:
        entetes["X-Macro-Semaines-Reprises"] = str(int(reprises))
    ia = resume.get("ia") if isinstance(resume, dict) else None
    if ia:
        entetes["X-Macro-IA"] = quote(", puis ".join(ia))  # un en-tête HTTP n'accepte pas les accents
    return StreamingResponse(
        iter([xlsx_bytes]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=entetes,
    )