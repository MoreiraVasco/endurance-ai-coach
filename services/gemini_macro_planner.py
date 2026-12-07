import json
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field

from core.database import get_connection
from core.repositories import get_profil_athlete, get_profil_entrainement_actif, get_profil_entrainement_par_id
from core.utils import parse_bool_tolerant, parse_duree_min_tolerante, parse_float_tolerant, parse_int_tolerant
from services.coach_unifier import (
    appeler_gemini_json,
    canoniser_discipline,
    formater_cadre_profil_unifie,
    normaliser_et_valider_seances_semaine,
)


class DaySessionPlan(BaseModel):
    jour: str
    discipline: str
    duree_min: int
    distance_cible: str
    intensite: str
    contenu: str
    nutrition_consigne: str


class WeekPlan(BaseModel):
    week_number: int
    start_date: str
    phase: str
    is_recovery_week: bool
    swim_sessions: int
    swim_minutes: int
    swim_km: float
    bike_sessions: int
    bike_minutes: int
    bike_km: float
    run_sessions: int
    run_minutes: int
    run_km: float
    strength_minutes: int
    target_tss: int
    focus_nutrition: str
    brick_session: str
    coach_rationale: str
    days: list[DaySessionPlan]


class MacroPlanPayload(BaseModel):
    plan_title: str
    total_weeks: int
    macro_strategy: str
    weeks: list[WeekPlan]


class CompactSession(BaseModel):
    jour: str = "Lundi"
    discipline: str = "Course à pied"
    duree_min: int = 0
    distance_km: float = 0.0
    volume: str = ""
    intensite: str = ""
    cible_cardio_allure: str = ""
    contenu: str = ""
    nutrition: str = ""


class CompactWeekPlan(BaseModel):
    phase: str = "Base Aérobie"
    is_recovery_week: bool = False
    target_tss: int = 350
    focus_nutrition: str = ""
    brick_session: str = "Aucune"
    coach_rationale: str = ""
    seances: list[CompactSession] = Field(default_factory=list)


class CompactMacroPlanPayload(BaseModel):
    plan_title: str = "Macro-Planning Triathlon IA"
    macro_strategy: str = ""
    weeks: list[CompactWeekPlan] = Field(default_factory=list)


def _hydrater_semaine(
    cw: CompactWeekPlan,
    idx_global: int,
    lundi_base: date,
    profil_entrainement: dict[str, Any],
    profil_athlete: dict[str, Any],
) -> WeekPlan:
    lundi_sem = lundi_base + timedelta(days=7 * idx_global)
    seances_brutes = [s.model_dump() for s in cw.seances]

    seances_unifiees = normaliser_et_valider_seances_semaine(
        seances_brutes=seances_brutes,
        profil_entrainement=profil_entrainement,
        profil_athlete=profil_athlete,
        lundi_semaine=lundi_sem,
        completer_jours_repos=True,
    )

    swim_sessions = swim_minutes = 0
    swim_km = 0.0
    bike_sessions = bike_minutes = 0
    bike_km = 0.0
    run_sessions = run_minutes = 0
    run_km = 0.0
    strength_minutes = 0
    days_complets: list[DaySessionPlan] = []

    for s in seances_unifiees:
        dc = canoniser_discipline(s["discipline"])
        dur = int(s["duree_min"] or 0)
        dkm = float(s["distance_km"] or 0.0)

        if dc == "natation" and dur > 0:
            swim_sessions += 1
            swim_minutes += dur
            swim_km += dkm
        elif dc == "velo" and dur > 0:
            bike_sessions += 1
            bike_minutes += dur
            bike_km += dkm
        elif dc == "course" and dur > 0:
            run_sessions += 1
            run_minutes += dur
            run_km += dkm
        elif dc == "brick" and dur > 0:
            min_v = int(round(dur * 0.72))
            min_c = max(10, dur - min_v)
            bike_sessions += 1
            bike_minutes += min_v
            bike_km += round(dkm * 0.82, 1)
            run_sessions += 1
            run_minutes += min_c
            run_km += round(dkm * 0.18, 1)
        elif dc == "renfo" and dur > 0:
            strength_minutes += dur
        elif dc == "competition" and dur > 0:
            s_p = int(round(dur * 0.10))
            b_p = int(round(dur * 0.55))
            r_p = max(0, dur - s_p - b_p)
            swim_sessions += 1
            swim_minutes += s_p
            bike_sessions += 1
            bike_minutes += b_p
            run_sessions += 1
            run_minutes += r_p

        intensite_affiche = (
            f"{s['intensite']} ({s['cible_cardio_allure']})"
            if s.get("cible_cardio_allure") and s["cible_cardio_allure"] not in s["intensite"]
            else s["intensite"]
        )
        days_complets.append(
            DaySessionPlan(
                jour=s["jour"],
                discipline=s["discipline"],
                duree_min=dur,
                distance_cible=s["distance_cible"],
                intensite=intensite_affiche,
                contenu=s["consignes"],
                nutrition_consigne=s["nutrition"],
            )
        )

    return WeekPlan(
        week_number=idx_global + 1,
        start_date=lundi_sem.isoformat(),
        phase=cw.phase or "Base Aérobie",
        is_recovery_week=bool(cw.is_recovery_week),
        swim_sessions=swim_sessions,
        swim_minutes=swim_minutes,
        swim_km=round(swim_km, 2),
        bike_sessions=bike_sessions,
        bike_minutes=bike_minutes,
        bike_km=round(bike_km, 1),
        run_sessions=run_sessions,
        run_minutes=run_minutes,
        run_km=round(run_km, 1),
        strength_minutes=strength_minutes,
        target_tss=int(cw.target_tss or 0),
        focus_nutrition=cw.focus_nutrition or "",
        brick_session=cw.brick_session or "Aucune",
        coach_rationale=cw.coach_rationale or "",
        days=days_complets,
    )


def _parser_reponse_compacte(raw: dict[str, Any]) -> CompactMacroPlanPayload:
    weeks_clean: list[CompactWeekPlan] = []
    for w in raw.get("weeks") or []:
        if not isinstance(w, dict):
            continue
        seances_clean: list[CompactSession] = []
        for s in w.get("seances") or w.get("days") or []:
            if not isinstance(s, dict):
                continue
            seances_clean.append(
                CompactSession(
                    jour=str(s.get("jour") or "Lundi"),
                    discipline=str(s.get("discipline") or "Course à pied"),
                    duree_min=max(0, parse_duree_min_tolerante(s.get("duree_min"), 0)),
                    distance_km=max(0.0, parse_float_tolerant(s.get("distance_km"), 0.0)),
                    volume=str(s.get("volume") or ""),
                    intensite=str(s.get("intensite") or ""),
                    cible_cardio_allure=str(s.get("cible_cardio_allure") or ""),
                    contenu=str(s.get("contenu") or s.get("consignes") or ""),
                    nutrition=str(s.get("nutrition") or s.get("nutrition_consigne") or ""),
                )
            )
        weeks_clean.append(
            CompactWeekPlan(
                phase=str(w.get("phase") or "Base Aérobie"),
                is_recovery_week=parse_bool_tolerant(w.get("is_recovery_week"), False),
                target_tss=parse_int_tolerant(w.get("target_tss"), 350) or 350,
                focus_nutrition=str(w.get("focus_nutrition") or ""),
                brick_session=str(w.get("brick_session") or "Aucune"),
                coach_rationale=str(w.get("coach_rationale") or ""),
                seances=seances_clean,
            )
        )

    return CompactMacroPlanPayload(
        plan_title=str(raw.get("plan_title") or "Macro-Planning Triathlon IA"),
        macro_strategy=str(raw.get("macro_strategy") or ""),
        weeks=weeks_clean,
    )


TAILLE_BLOC_SEMAINES = 8
MAX_APPELS_VIDES_CONSECUTIFS = 2


def _resume_semaines_precedentes(semaines: list[WeekPlan], nb: int = 4) -> str:
    """Résumé chiffré des dernières semaines déjà générées, pour assurer la continuité entre blocs."""
    lignes = []
    for w in semaines[-nb:]:
        total = w.swim_minutes + w.bike_minutes + w.run_minutes + w.strength_minutes
        lignes.append(
            f"- S{w.week_number:02d} (lundi {w.start_date}) {w.phase}"
            f"{' [ASSIMILATION]' if w.is_recovery_week else ''} : {total} min au total "
            f"(natation {w.swim_minutes}, vélo {w.bike_minutes}, CAP {w.run_minutes} min / {w.run_km} km, "
            f"renfo {w.strength_minutes}), TSS cible {w.target_tss}"
        )
    return "\n".join(lignes)


def generate_macro_plan_with_gemini(
    context: dict[str, Any],
    num_weeks: int,
    start_monday: str,
    race_date: str | None = None,
) -> MacroPlanPayload:
    """
    Génère le macro-plan par blocs de TAILLE_BLOC_SEMAINES semaines (une seule réponse Gemini ne
    tient pas un plan de 20+ semaines de façon fiable). Un bloc rendu incomplet est complété par
    un appel supplémentaire ; si Gemini ne rend plus rien, une erreur explicite est levée plutôt
    que d'importer silencieusement un plan tronqué.
    """
    nb_semaines = max(1, int(num_weeks))

    profil_ctx = context["profil_entrainement_actif"]
    seuils = context["seuils_physiologiques"]
    garmin_28j = context["historique_garmin_28j"]

    with get_connection() as conn:
        profil_ent_complet = (
            get_profil_entrainement_par_id(conn, int(profil_ctx["id"]))
            if profil_ctx.get("id")
            else get_profil_entrainement_actif(conn)
        ) or profil_ctx
        profil_athlete_complet = get_profil_athlete(conn)

    cadre_unifie = formater_cadre_profil_unifie(profil_ent_complet, profil_athlete_complet)
    z2_cap = seuils["plafond_z2_bpm"]
    vol_cible_h = profil_ctx["volume_hebdo_cible_h"]
    lundi_base = date.fromisoformat(start_monday)

    context_complet = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    context_leger = json.dumps(
        {
            "profil_entrainement_actif": context.get("profil_entrainement_actif"),
            "seuils_physiologiques": context.get("seuils_physiologiques"),
            "historique_garmin_28j": context.get("historique_garmin_28j"),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )

    semaine_course: int | None = None
    if race_date:
        try:
            semaine_course = (date.fromisoformat(race_date) - lundi_base).days // 7 + 1
        except ValueError:
            semaine_course = None

    if race_date and semaine_course:
        consigne_course = (
            f"Date de course cible : {race_date} (semaine S{semaine_course:02d} du plan complet). "
            "Affûtage progressif sur les 2 semaines qui précèdent la course."
        )
    else:
        consigne_course = f"Horizon total du plan : {nb_semaines} semaines."

    schema_exemple = json.dumps(
        {
            "plan_title": f"Macro-Planning Triathlon ({nb_semaines} semaines)",
            "macro_strategy": "Synthèse stratégique du cycle complet",
            "weeks": [
                {
                    "phase": "Base Aérobie",
                    "is_recovery_week": False,
                    "target_tss": 400,
                    "focus_nutrition": "Protocole glucides/hydratation",
                    "brick_session": "Vélo -> Course à pied ou Aucune",
                    "coach_rationale": "Justification basée sur Garmin 28j, EF Z2 et fatigue récente 7j",
                    "seances": [
                        {
                            "jour": "Lundi",
                            "discipline": "Natation",
                            "duree_min": 55,
                            "distance_km": 2.2,
                            "volume": "2 200 m",
                            "intensite": "Z2 Technique & Endurance",
                            "cible_cardio_allure": "1:51–1:57 /100m (CSS)",
                            "contenu": "Échauffement 400 m, éducatifs, corps de séance, retour au calme.",
                            "nutrition": "500 ml eau + électrolytes",
                        }
                    ],
                }
            ],
        },
        ensure_ascii=False,
    )

    titre_plan = ""
    strategie = ""
    semaines_collectees: list[WeekPlan] = []
    appels_vides = 0

    while len(semaines_collectees) < nb_semaines:
        idx_debut = len(semaines_collectees)
        taille = min(TAILLE_BLOC_SEMAINES, nb_semaines - idx_debut)
        num_debut, num_fin = idx_debut + 1, idx_debut + taille
        lundis_bloc = ", ".join(
            f"S{idx_debut + i + 1:02d} = lundi {(lundi_base + timedelta(days=7 * (idx_debut + i))).isoformat()}"
            for i in range(taille)
        )
        etiquette = f"Macro S{num_debut:02d}..S{num_fin:02d}/{nb_semaines:02d}"

        if idx_debut == 0:
            continuite = (
                "Calibre S01 en continuité directe avec les 7 derniers jours et la moyenne 28j "
                f"({garmin_28j['heures_hebdo_moy']} h/sem, ACWR={garmin_28j['acwr']}) sans hausse > +10 %"
            )
            donnees = f"DONNÉES UNIFIÉES ATHLÈTE, GARMIN 28J, EF Z2 & 7 DERNIERS JOURS : {context_complet}\n"
        else:
            continuite = (
                "Poursuis la progression en continuité directe avec les semaines déjà planifiées "
                "ci-dessous (pas de hausse > +10 % d'une semaine de charge à la suivante)"
            )
            donnees = (
                f"SEMAINES DÉJÀ PLANIFIÉES (ne pas les renvoyer) :\n{_resume_semaines_precedentes(semaines_collectees)}\n"
                f"DONNÉES DE RÉFÉRENCE ATHLÈTE : {context_leger}\n"
            )

        prompt = (
            "Tu es un entraîneur expert en triathlon longue distance. "
            "Réponds UNIQUEMENT en JSON valide (sans texte autour ni balises markdown) en respectant exactement cette structure :\n"
            f"{schema_exemple}\n\n"
            f"{cadre_unifie}\n\n"
            f"MISSION : le plan complet compte {nb_semaines} semaines (S01 = lundi {start_monday}). "
            f"Génère EXACTEMENT {taille} semaines dans `weeks`, de S{num_debut:02d} à S{num_fin:02d} "
            f"({lundis_bloc}). {consigne_course}\n"
            f"{donnees}"
            "RÈGLES IMPÉRATIVES :\n"
            f"1. `weeks` doit contenir exactement {taille} éléments, dans l'ordre S{num_debut:02d} -> S{num_fin:02d}. "
            "Dans `seances`, liste chaque séance séparément (si 2 séances le même jour, crée 2 objets distincts avec le même `jour`). Omets les jours de repos.\n"
            f"2. {continuite}, puis progresse vers {vol_cible_h} h/sem avec une semaine d'assimilation (-25 %) "
            "toutes les 4 semaines du plan complet (S04, S08, S12...).\n"
            "3. Respecte strictement les quotas (fixes vs IA_AUTO), jours fixes, jours de repos et règles d'agencement du cadre ci-dessus.\n"
            "4. Unités unifiées : Natation en mètres dans `volume` (ex: '2 200 m') et km dans `distance_km` (ex: 2.2) ; "
            "Course à pied obligatoirement en km dans `volume` et `distance_km` ; Vélo en durée + km. `duree_min` est un entier en minutes.\n"
            f"5. Z2 strictement <= {z2_cap} bpm (FTP {seuils['ftp_velo_w']} W, Seuil CAP {seuils['allure_seuil_cap']}/km, "
            f"CSS {seuils['css_natation']}/100m). Rédige en français concis."
        )

        raw_json = appeler_gemini_json(prompt=prompt, etiquette=etiquette, temperature=0.2)
        bloc_compact = _parser_reponse_compacte(raw_json)
        if not titre_plan:
            titre_plan = bloc_compact.plan_title
        if not strategie:
            strategie = bloc_compact.macro_strategy

        nouvelles = bloc_compact.weeks[:taille]
        if not nouvelles:
            appels_vides += 1
            if appels_vides >= MAX_APPELS_VIDES_CONSECUTIFS:
                raise RuntimeError(
                    f"Gemini n'a renvoyé aucune semaine pour S{num_debut:02d}..S{num_fin:02d} "
                    f"({len(semaines_collectees)}/{nb_semaines} semaines obtenues). "
                    "Plan incomplet non importé : relance la génération."
                )
            continue
        appels_vides = 0

        if len(nouvelles) < taille:
            print(
                f"[{etiquette}] Bloc incomplet ({len(nouvelles)}/{taille} semaines) : "
                "les semaines manquantes sont redemandées.",
                flush=True,
            )

        for cw in nouvelles:
            semaines_collectees.append(
                _hydrater_semaine(
                    cw=cw,
                    idx_global=len(semaines_collectees),
                    lundi_base=lundi_base,
                    profil_entrainement=profil_ent_complet,
                    profil_athlete=profil_athlete_complet,
                )
            )

    return MacroPlanPayload(
        plan_title=titre_plan or f"Macro-Planning Triathlon ({len(semaines_collectees)} semaines)",
        total_weeks=len(semaines_collectees),
        macro_strategy=strategie,
        weeks=semaines_collectees,
    )
