import hashlib
import json
from datetime import date, datetime, timedelta
from typing import Any

from google.genai import types
from pydantic import BaseModel, Field

from core.database import JOURS_SEMAINE_ORDRE, get_connection
from core.repo_profils import get_profil_athlete, get_profil_entrainement_actif, get_profil_entrainement_par_id
from core.utils import (
    canoniser_discipline,
    parse_bool_tolerant,
    parse_duree_min_tolerante,
    parse_float_tolerant,
    parse_int_tolerant,
)
from services.coach_unifier import formater_cadre_profil_unifie
from services.garde_fous import normaliser_et_valider_seances_semaine
from services.garde_fous_charge import DISCIPLINES_VOLUME_ENDURANCE
from services.gemini_client import (
    schema_booleen,
    schema_entier,
    schema_liste,
    schema_nombre,
    schema_objet,
    schema_texte,
)
from services import progression
from services.ia_client import appeler_ia_json
from services.regles_profil import extraire_flags_profil, normaliser_jour_fr
from services.moments_journee import CONSIGNE_MOMENT, MOMENTS_PROPOSES
from services.profil_performance import evaluer_athlete
from services.strategie_blocs import (
    appliquer_theme,
    choisir_strategie,
    jours_de_course,
    semaine_strategie,
    semaines_sans_structure,
    texte_themes,
    types_de_periode,
)
from services.structure_saison import (
    HAUSSE_MAX_SEMAINE_CHARGE_PCT,
    calculer_structure_saison,
    ligne_semaine,
    resume_structure,
    volume_semaine_txt,
)


class DaySessionPlan(BaseModel):
    jour: str
    discipline: str
    duree_min: int
    distance_cible: str
    intensite: str
    contenu: str
    nutrition_consigne: str
    moment: str = ""  # cf. services/moments_journee.py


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
    semaines_reprises: int = 0  # semaines reprises d'une génération interrompue, sans nouvel appel à l'IA
    ia: list[str] = Field(default_factory=list)  # IA qui ont répondu, ex. ["Mistral (mistral-large-latest)"]
    # Repère de départ calculé par l'app (dernière semaine de charge réelle) et bilan de S01, affichés dans l'Excel
    reference_depart: dict[str, Any] | None = None
    # Structure de saison calculée par l'app (services/structure_saison.py) : montée, phases et volume visé par semaine
    structure_saison: dict[str, Any] | None = None
    # Thème de chaque bloc et séances clés de chaque semaine (services/strategie_blocs.py)
    strategie_blocs: dict[str, Any] | None = None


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
    moment: str = ""
    type_seance: str = ""  # séance de la bibliothèque demandée par le thème du bloc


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


def schema_reponse_macro(nb_semaines: int, types_seances: list[str] | None = None) -> types.Schema:
    """
    Structure imposée à un bloc du macro-plan (sortie structurée) : exactement `nb_semaines` semaines. `types_seances` :
    séances de la bibliothèque attendues dans ces semaines, que l'IA désigne dans `type_seance`.
    """
    seance = schema_objet({
        "jour": schema_texte(enum=list(JOURS_SEMAINE_ORDRE)),
        "moment": schema_texte(enum=MOMENTS_PROPOSES),
        "discipline": schema_texte(),
        "duree_min": schema_entier(),
        "distance_km": schema_nombre(),
        "volume": schema_texte(),
        "intensite": schema_texte(),
        "cible_cardio_allure": schema_texte(),
        "contenu": schema_texte(),
        "nutrition": schema_texte(),
        **({"type_seance": schema_texte(enum=[*types_seances, "libre"])} if types_seances else {}),
    })
    semaine = schema_objet({
        "phase": schema_texte(),
        "is_recovery_week": schema_booleen(),
        "target_tss": schema_entier(),
        "focus_nutrition": schema_texte(),
        "brick_session": schema_texte(),
        "coach_rationale": schema_texte(),
        "seances": schema_liste(seance),
    })
    return schema_objet({
        "plan_title": schema_texte(),
        "macro_strategy": schema_texte(),
        "weeks": schema_liste(semaine, min_items=nb_semaines, max_items=nb_semaines),
    })


def _hydrater_semaine(
    cw: CompactWeekPlan,
    idx_global: int,
    lundi_base: date,
    profil_entrainement: dict[str, Any],
    profil_athlete: dict[str, Any],
    structure: dict[str, Any] | None = None,
    strategie: dict[str, Any] | None = None,
) -> WeekPlan:
    lundi_sem = lundi_base + timedelta(days=7 * idx_global)
    seances_brutes = [s.model_dump() for s in cw.seances]
    theme = semaine_strategie(strategie, lundi_sem.isoformat())
    if theme:
        # Séance clé écrite par la bibliothèque, séances intenses hors thème ramenées en entretien
        for s in seances_brutes:
            s["jour"] = normaliser_jour_fr(s["jour"])
        appliquer_theme(
            seances_brutes, *theme, profil_entrainement, profil_athlete, jours_de_course(profil_entrainement, lundi_sem)
        )
    semaines_app = (structure or {}).get("semaines") or []
    semaine_app = semaines_app[idx_global] if idx_global < len(semaines_app) else None
    if semaine_app:
        # Structure de saison calculée par l'app : phase et semaine allégée imposées ; volume d'endurance visé
        # (total - renfo) plafonné à +10 % et complété s'il manque plus de 5 % (séances faciles allongées)
        phase, recuperation = semaine_app["phase"], bool(semaine_app["is_recovery_week"])
        enveloppe = {
            "volume_min": int(semaine_app["endurance_min"]),
            "phase": phase,
            "source": f"structure de saison, S{idx_global + 1:02d}",
            "allonger_sous": True,
        }
    else:
        # Sans structure (aucun historique) : volume cible du profil (+10 % toléré) et phase de la semaine générée
        phase, recuperation = cw.phase, bool(cw.is_recovery_week)
        enveloppe = {
            "volume_min": int(round(parse_float_tolerant(profil_entrainement.get("volume_hebdo_cible_h"), 0.0) * 60)),
            "phase": cw.phase,
            "source": "volume cible du profil",
        }

    seances_unifiees = normaliser_et_valider_seances_semaine(
        seances_brutes=seances_brutes,
        profil_entrainement=profil_entrainement,
        profil_athlete=profil_athlete,
        lundi_semaine=lundi_sem,
        completer_jours_repos=True,
        enveloppe=enveloppe,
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
                moment=s["moment"],
            )
        )

    return WeekPlan(
        week_number=idx_global + 1,
        start_date=lundi_sem.isoformat(),
        phase=phase or "Base Aérobie",
        is_recovery_week=recuperation,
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
                    moment=str(s.get("moment") or ""),
                    type_seance=str(s.get("type_seance") or ""),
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


# ------------------------------------------------------- génération interrompue : semaines obtenues gardées en base
# Colonnes d'un profil d'entraînement qui changent sans que ses réglages changent : son activation (faite par la
# route Macro avant l'import du plan, et par la page « Objectif & Profil ») met à jour est_actif et date_maj.
_COLONNES_PROFIL_HORS_SIGNATURE = {"id", "est_actif", "date_creation", "date_maj"}


def _empreinte_reglages_profil(profil_id: Any) -> str | None:
    """Empreinte des réglages bruts du profil d'entraînement en base (objectif, quotas, jours, consignes...)."""
    if profil_id is None:
        return None
    with get_connection() as conn:
        curseur = conn.execute("SELECT * FROM profils_entrainement WHERE id = ?", (profil_id,))
        ligne = curseur.fetchone()
        colonnes = [c[0] for c in curseur.description]
    if not ligne:
        return None
    reglages = {col: val for col, val in zip(colonnes, ligne) if col not in _COLONNES_PROFIL_HORS_SIGNATURE}
    texte = json.dumps(reglages, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def _signature_generation(
    profil_entrainement: dict[str, Any], start_monday: str, nb_semaines: int, race_date: str | None
) -> str:
    """
    Identité d'une génération : la reprise ne vaut que pour le même plan (mêmes réglages du profil d'entraînement,
    même lundi de départ, même horizon). Les réglages sont comparés en base et non par la date de modification du
    profil, que sa simple activation change. Le profil athlète n'y entre pas : la synchro Garmin le modifie (Z2
    automatique), et les semaines reprises repassent de toute façon par les garde-fous avec les zones du moment.
    """
    return json.dumps(
        {
            "profil": profil_entrainement.get("id"),
            "reglages": _empreinte_reglages_profil(profil_entrainement.get("id")),
            "depart": start_monday,
            "semaines": nb_semaines,
            "course": race_date,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def _charger_generation_interrompue(
    signature: str,
) -> tuple[str, str, list[CompactWeekPlan], dict[str, Any] | None, dict[str, Any] | None] | None:
    """
    Titre, stratégie, semaines déjà obtenues d'une génération interrompue de ce même plan, repère de départ avec
    lequel S01 a été demandée (None : S01 demandée sans repère) et thèmes de ses blocs (None : génération commencée par
    une version sans thèmes, ils sont alors choisis à la reprise), sinon None.
    """
    with get_connection() as conn:
        ligne = conn.execute(
            "SELECT signature, titre, strategie, semaines_json, reference_depart_json, strategie_blocs_json "
            "FROM macro_generation_en_cours WHERE id = 1"
        ).fetchone()
    if not ligne or ligne[0] != signature:
        return None
    try:
        semaines = [CompactWeekPlan.model_validate(w) for w in json.loads(ligne[3] or "[]")]
    except (TypeError, ValueError):
        return None
    try:
        reference = json.loads(ligne[4]) if ligne[4] else None
    except (TypeError, ValueError):
        reference = None
    if not isinstance(reference, dict):
        reference = None
    try:
        themes = json.loads(ligne[5]) if ligne[5] else None
    except (TypeError, ValueError):
        themes = None
    if not isinstance(themes, dict):
        themes = None
    return (ligne[1] or "", ligne[2] or "", semaines, reference, themes) if semaines else None


def _sauver_generation_en_cours(
    signature: str,
    titre: str,
    strategie: str,
    semaines: list[CompactWeekPlan],
    reference: dict[str, Any] | None,
    themes: dict[str, Any] | None = None,
) -> None:
    """
    Semaines obtenues jusqu'ici (réponses de l'IA, avant garde-fous), gardées pour une éventuelle reprise avec le
    repère de départ de S01 et les thèmes des blocs : la reprise les réutilise même si des séances ont été
    synchronisées entre-temps.
    """
    with get_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO macro_generation_en_cours "
            "(id, signature, date_maj, titre, strategie, semaines_json, reference_depart_json, strategie_blocs_json) "
            "VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
            (
                signature,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
                titre,
                strategie,
                json.dumps([w.model_dump() for w in semaines], ensure_ascii=False),
                json.dumps(reference, ensure_ascii=False) if reference else None,
                json.dumps(themes, ensure_ascii=False) if themes else None,
            ),
        )


def effacer_generation_en_cours() -> None:
    """Plan complet importé : plus rien à reprendre."""
    with get_connection() as conn:
        conn.execute("DELETE FROM macro_generation_en_cours")


def _libelle_ia(suivi: dict[str, Any]) -> str:
    return f"{suivi.get('nom')} ({suivi['modele']})" if suivi.get("modele") else str(suivi.get("nom") or "")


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


# ------------------------------------------- départ du plan : dernière semaine de charge réelle (calcul de l'app)
NB_SEMAINES_REFERENCE_DEPART = 4  # semaines complètes examinées avant S01 (jamais la semaine en cours)
SEUIL_SEMAINE_ALLEGEE = 0.85  # sous 85 % de la plus chargée : semaine allégée (assimilation, maladie, coupure)
PLAFOND_DEPART_MOYENNE = 1.3  # sécurité : S01 au plus 1,3 fois la moyenne des semaines examinées (après une coupure)


def _reference_depart(
    activites: list[tuple[Any, ...]],
    lundi_depart: date,
    aujourd_hui: date,
    premiere_activite: date | None = None,
) -> dict[str, Any] | None:
    """
    Dernière semaine de charge réelle avant S01, calculée sans IA. `activites` : lignes (date, sport, durée en
    min, distance en km). Seules comptent les semaines complètes (lundi-dimanche, terminées avant aujourd'hui) parmi
    les 4 dernières, sans celles d'avant la première activité enregistrée. Une semaine sous 85 % de la plus chargée
    est allégée (assimilation, maladie, coupure) : la référence est la plus récente des autres. La cible de S01 est
    son volume de natation + vélo + course, plafonné à 1,3 fois la moyenne des semaines examinées ; ses séances de
    vélo et de course les plus longues servent de plancher aux sorties longues. None sans séance d'endurance.
    """
    dernier_lundi = min(aujourd_hui - timedelta(days=aujourd_hui.weekday()), lundi_depart) - timedelta(days=7)
    lundis = [dernier_lundi - timedelta(days=7 * k) for k in range(NB_SEMAINES_REFERENCE_DEPART)]
    if premiere_activite is not None:
        lundis = [lundi for lundi in lundis if lundi + timedelta(days=6) >= premiere_activite]
    cles = ("endurance", "natation", "velo", "course", "renfo", "velo_long", "course_long", "course_long_km")
    semaines = {lundi: dict.fromkeys(cles, 0.0) for lundi in lundis}
    for jour, sport, duree, km in activites:
        try:
            jour_act = date.fromisoformat(str(jour)[:10])
        except ValueError:
            continue
        semaine = semaines.get(jour_act - timedelta(days=jour_act.weekday()))
        if semaine is None:
            continue
        discipline = canoniser_discipline(str(sport or ""))
        minutes = max(0.0, parse_float_tolerant(duree, 0.0))
        if discipline in DISCIPLINES_VOLUME_ENDURANCE:
            semaine["endurance"] += minutes
        if discipline in ("natation", "velo", "course", "renfo"):
            semaine[discipline] += minutes
        if discipline == "velo":
            semaine["velo_long"] = max(semaine["velo_long"], minutes)
        elif discipline == "course" and minutes > semaine["course_long"]:
            semaine["course_long"], semaine["course_long_km"] = minutes, max(0.0, parse_float_tolerant(km, 0.0))
    plus_chargee = max((s["endurance"] for s in semaines.values()), default=0.0)
    if plus_chargee <= 0:
        return None
    seuil = SEUIL_SEMAINE_ALLEGEE * plus_chargee
    lundi_ref = next(lundi for lundi in lundis if semaines[lundi]["endurance"] >= seuil)
    ref = semaines[lundi_ref]
    moyenne = sum(s["endurance"] for s in semaines.values()) / len(semaines)
    endurance = int(round(ref["endurance"]))
    plafond = int(round(PLAFOND_DEPART_MOYENNE * moyenne))
    return {
        "semaine_du": lundi_ref.isoformat(),
        "endurance_min": endurance,
        "natation_min": int(round(ref["natation"])),
        "velo_min": int(round(ref["velo"])),
        "course_min": int(round(ref["course"])),
        "renfo_min": int(round(ref["renfo"])),
        "sortie_longue_velo_min": int(round(ref["velo_long"])),
        "sortie_longue_course_min": int(round(ref["course_long"])),
        "sortie_longue_course_km": round(ref["course_long_km"], 1),
        "semaines": [
            {
                "lundi": lundi.isoformat(),
                "endurance_min": int(round(semaines[lundi]["endurance"])),
                "allegee": semaines[lundi]["endurance"] < seuil,
            }
            for lundi in lundis
        ],
        "semaines_examinees": len(semaines),
        "moyenne_endurance_min": int(round(moyenne)),
        "cible_s01_endurance_min": min(endurance, plafond),
        "plafonnee": plafond < endurance,
    }


def _plafonner_planchers_sorties_longues(reference: dict[str, Any], profil_entrainement: dict[str, Any] | None) -> None:
    """Planchers de sorties longues ramenés sous les plafonds du profil hors IA auto ; aucun pour un sport facultatif."""
    profil = profil_entrainement or {}
    facultatifs = extraire_flags_profil(profil)["facultatifs"]
    if "velo" in facultatifs:
        reference["sortie_longue_velo_min"] = 0
    if "course" in facultatifs:
        reference["sortie_longue_course_min"], reference["sortie_longue_course_km"] = 0, 0.0
    plafond_velo = parse_int_tolerant(profil.get("duree_max_sortie_longue_velo"), 0)
    if plafond_velo > 0 and not profil.get("sortie_longue_ia_auto_velo"):
        reference["sortie_longue_velo_min"] = min(reference["sortie_longue_velo_min"], plafond_velo)
    plafond_km = parse_float_tolerant(profil.get("distance_max_sortie_longue_cap"), 0.0)
    km = reference["sortie_longue_course_km"]
    if plafond_km > 0 and km > plafond_km and not profil.get("sortie_longue_ia_auto_course"):
        reference["sortie_longue_course_min"] = int(reference["sortie_longue_course_min"] * plafond_km / km)
        reference["sortie_longue_course_km"] = round(plafond_km, 1)


def calculer_reference_depart(
    lundi_depart: date,
    profil_entrainement: dict[str, Any] | None = None,
    aujourd_hui: date | None = None,
) -> dict[str, Any] | None:
    """Repère de départ du plan (cf. _reference_depart) à partir des activités Garmin en base."""
    aujourd_hui = aujourd_hui or date.today()
    fin = min(aujourd_hui - timedelta(days=aujourd_hui.weekday()), lundi_depart)
    debut = fin - timedelta(days=7 * NB_SEMAINES_REFERENCE_DEPART)
    with get_connection() as conn:
        activites = conn.execute(
            "SELECT substr(date_act, 1, 10), sport, duree_min, distance_km FROM activites "
            "WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) < ?",
            (debut.isoformat(), fin.isoformat()),
        ).fetchall()
        premiere = conn.execute("SELECT MIN(substr(date_act, 1, 10)) FROM activites").fetchone()[0]
    try:
        premiere_activite = date.fromisoformat(premiere) if premiere else None
    except ValueError:
        premiere_activite = None
    reference = _reference_depart(activites, lundi_depart, aujourd_hui, premiere_activite)
    if reference:
        _plafonner_planchers_sorties_longues(reference, profil_entrainement)
    return reference


def _km_fr(km: float) -> str:
    return f"{km:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def _consigne_depart(
    reference: dict[str, Any] | None, garmin_28j: dict[str, Any], structure: dict[str, Any] | None = None
) -> str:
    """
    Consigne de départ de S01 : la dernière semaine de charge réelle, ou à défaut d'historique la moyenne 28 j. Avec
    la structure de saison, S01 vise le volume total qu'elle lui donne (renfo compris) : celui du repère pour une
    semaine de charge, 70 % pour une semaine allégée (l'athlète sort de plusieurs semaines de charge).
    """
    if not reference:
        return (
            "Calibre S01 en continuité directe avec les 7 derniers jours et la moyenne 28j "
            f"({garmin_28j['heures_hebdo_moy']} h/sem, ACWR={garmin_28j['acwr']}) sans hausse > +10 %"
        )
    lundi = date.fromisoformat(reference["semaine_du"])
    semaine_reelle = (
        f"semaine du {lundi:%d/%m} : {reference['endurance_min']} min de natation + vélo + course à pied, dont vélo "
        f"{reference['velo_min']}, course à pied {reference['course_min']}, natation {reference['natation_min']}"
        + (f", plus {reference['renfo_min']} min de renfo" if reference.get("renfo_min") else "")
    )
    s01 = ((structure or {}).get("semaines") or [None])[0]
    s01_en_charge = s01 is None or s01["type"] in ("charge", "pic")
    if s01_en_charge:
        cible = (
            f"{volume_semaine_txt(s01)}, à ±5 %"
            if s01
            else f"{reference['cible_s01_endurance_min']} min de natation + vélo + course à pied (±5 %, renforcement "
            "en plus selon les quotas)"
        )
        consigne = (
            "S01 reprend au niveau de la dernière semaine de charge réelle de l'athlète, calculée par l'application sur "
            f"ses semaines complètes hors semaine allégée ({semaine_reelle}). S01 doit totaliser {cible} : ce repère, "
            "et non la moyenne 28j, fixe le départ"
        )
    else:
        consigne = (
            "Dernière semaine de charge réelle de l'athlète, calculée par l'application sur ses semaines complètes hors "
            f"semaine allégée : {semaine_reelle}. "
            + (
                "L'athlète sort de plusieurs semaines de charge : S01 est sa semaine allégée"
                if s01["type"] == "allegee"
                else f"S01 est en phase « {s01['phase']} »"
            )
            + f", {volume_semaine_txt(s01)}, à ±5 % ; ce repère, et non la moyenne 28j, fixe le départ"
        )
    if reference["plafonnee"]:
        consigne += (
            f" (repère plafonné à 1,3 fois la moyenne des {reference['semaines_examinees']} dernières semaines, "
            f"{reference['moyenne_endurance_min']} min, après une période allégée)"
        )
    planchers = []
    if reference["sortie_longue_velo_min"] > 0:
        planchers.append(f"une sortie longue vélo d'au moins {reference['sortie_longue_velo_min']} min")
    if reference["sortie_longue_course_min"] > 0:
        km = reference["sortie_longue_course_km"]
        planchers.append(
            f"une course longue d'au moins {reference['sortie_longue_course_min']} min"
            + (f" ({_km_fr(km)} km)" if km > 0 else "")
        )
    if planchers:
        quand = "dès S01" if s01_en_charge else "dès la première semaine de charge"
        consigne += f" ; {quand}, " + " et ".join(planchers) + " (ses dernières séances les plus longues)"
    if structure:
        return consigne + " ; ensuite, suis la structure de saison ci-dessous"
    return consigne + f" ; ensuite, pas de hausse > +{HAUSSE_MAX_SEMAINE_CHARGE_PCT} % d'une semaine de charge à la suivante"


def _bilan_semaine(semaine: WeekPlan) -> dict[str, int]:
    """Volume de natation + vélo + course et séances les plus longues de vélo et de course d'une semaine générée."""

    def plus_longue(discipline: str) -> int:
        return max((d.duree_min for d in semaine.days if canoniser_discipline(d.discipline) == discipline), default=0)

    return {
        "endurance_min": semaine.swim_minutes + semaine.bike_minutes + semaine.run_minutes,
        "sortie_longue_velo_min": plus_longue("velo"),
        "sortie_longue_course_min": plus_longue("course"),
    }


def generate_macro_plan_with_gemini(
    context: dict[str, Any],
    num_weeks: int,
    start_monday: str,
    race_date: str | None = None,
) -> MacroPlanPayload:
    """
    Génère le macro-plan par blocs de TAILLE_BLOC_SEMAINES semaines (une seule réponse de l'IA ne
    tient pas un plan de 20+ semaines de façon fiable). Un bloc rendu incomplet est complété par
    un appel supplémentaire ; si l'IA ne rend plus rien, une erreur explicite est levée plutôt
    que d'importer silencieusement un plan tronqué.
    Chaque bloc obtenu est gardé en base (macro_generation_en_cours) : si la génération s'interrompt
    (IA saturée, quota...), la relance du même plan reprend au premier bloc manquant au lieu de
    redemander les semaines déjà obtenues. La route efface cette sauvegarde une fois le plan importé.
    S01 part de la dernière semaine de charge réelle, calculée par l'app (calculer_reference_depart ; une
    reprise garde le repère avec lequel S01 a été demandée). La structure de saison, calculée par l'app depuis ce
    repère (services/structure_saison.py : cycles 3+1, montée choisie dans le profil, pic au volume cible renfo
    compris, affûtage), est donnée à l'IA semaine par semaine ; elle impose la phase et la semaine allégée de chaque
    semaine, et son volume d'endurance au garde-fou (plafond +10 %, semaine complétée s'il manque plus de 5 %). Sans
    historique d'entraînement, l'IA fixe la progression comme avant.
    Avant les semaines, une demande courte fixe le thème de chaque bloc d'après les forces et faiblesses de l'athlète
    (services/strategie_blocs.py) ; les séances clés de chaque semaine en découlent et sont écrites par l'application.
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
                            "moment": "libre",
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
    compactes: list[CompactWeekPlan] = []
    appels_vides = 0
    ia_utilisees: list[str] = []

    # Reprise d'une génération interrompue de ce même plan : ses semaines ne sont pas redemandées à l'IA, et le
    # repère de départ reste celui avec lequel S01 a été demandée, même si des séances ont été synchronisées depuis
    progression.etape("Calcul du point de départ et de la structure de saison")
    signature = _signature_generation(profil_ent_complet, start_monday, nb_semaines, race_date)
    interrompue = _charger_generation_interrompue(signature)
    if interrompue:
        titre_plan, strategie, deja_obtenues, reference, themes = interrompue
    else:
        themes = None
        # Départ du plan : dernière semaine de charge réelle, calculée par l'app (la moyenne 28 j compte les semaines
        # allégées et le début de la semaine en cours, et ignore les séances pas encore synchronisées)
        deja_obtenues = []
        reference = calculer_reference_depart(lundi_base, profil_ent_complet)
    # Structure de saison calculée depuis le repère : identique à la reprise (même repère, mêmes réglages du profil)
    structure = calculer_structure_saison(lundi_base, nb_semaines, reference, profil_ent_complet, race_date)
    progression.terminer_etape(
        f"Point de départ et structure de saison calculés ({nb_semaines} semaines)" if structure
        else f"Point de départ calculé ({nb_semaines} semaines)"
    )
    if not themes:
        # Aussi pour une génération commencée par une version sans thèmes : les semaines déjà obtenues les suivront
        with get_connection() as conn:
            evaluation = evaluer_athlete(conn, profil_ent_complet)
        ia_themes: dict[str, Any] = {}
        themes = choisir_strategie(
            (structure or {}).get("semaines") or semaines_sans_structure(lundi_base, nb_semaines, race_date),
            profil_ent_complet, evaluation, cadre_unifie, seuils, ia_themes,
        )
        if ia_themes.get("nom"):
            ia_utilisees.append(_libelle_ia(ia_themes))
    if interrompue:
        for cw in deja_obtenues[:nb_semaines]:
            compactes.append(cw)
            semaines_collectees.append(
                _hydrater_semaine(
                    cw, len(semaines_collectees), lundi_base, profil_ent_complet, profil_athlete_complet, structure, themes
                )
            )
        n = len(semaines_collectees)
        suite = (
            "aucun appel à l'IA nécessaire"
            if n >= nb_semaines
            else f"seules S{n + 1:02d}..S{nb_semaines:02d} sont demandées à l'IA"
        )
        progression.journal(f"[Macro] Reprise d'une génération interrompue : S01..S{n:02d} déjà obtenues, {suite}.")
        progression.etape(f"Reprise de la génération interrompue : semaines 1 à {n} déjà obtenues, non redemandées")
        progression.terminer_etape()
    semaines_reprises = len(semaines_collectees)
    progression.avancer(semaines_reprises, nb_semaines, "semaines")
    if reference:
        progression.journal(
            f"[Macro] Départ calé sur la semaine de charge du {date.fromisoformat(reference['semaine_du']):%d/%m}"
            f"{' (repère de la génération interrompue)' if interrompue else ''} : "
            f"repère = {reference['cible_s01_endurance_min']} min de natation + vélo + course, sortie longue vélo "
            f">= {reference['sortie_longue_velo_min']} min, course longue >= {reference['sortie_longue_course_min']} min."
        )
    resume = resume_structure(structure) if structure else None
    if resume:
        progression.journal(f"[Macro] Structure de saison : {resume['montee']} ; {resume['reperes']}.")

    if race_date and semaine_course:
        consigne_course = f"Date de course cible : {race_date} (semaine S{semaine_course:02d} du plan complet). " + (
            "Pic de volume, affûtage et semaine de course : suis la structure de saison de la règle 2."
            if structure
            else "Affûtage progressif sur les 2 semaines qui précèdent la course."
        )
    else:
        consigne_course = f"Horizon total du plan : {nb_semaines} semaines."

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
            continuite = _consigne_depart(reference, garmin_28j, structure)
            donnees = f"DONNÉES UNIFIÉES ATHLÈTE, GARMIN 28J, EF Z2 & 7 DERNIERS JOURS : {context_complet}\n"
        else:
            continuite = (
                "Poursuis en continuité directe avec les semaines déjà planifiées (résumé plus haut), en suivant la "
                "structure de saison ci-dessous"
                if structure
                else "Poursuis la progression en continuité directe avec les semaines déjà planifiées "
                f"ci-dessous (pas de hausse > +{HAUSSE_MAX_SEMAINE_CHARGE_PCT} % d'une semaine de charge à la suivante)"
            )
            donnees = (
                f"SEMAINES DÉJÀ PLANIFIÉES (ne pas les renvoyer) :\n{_resume_semaines_precedentes(semaines_collectees)}\n"
                f"DONNÉES DE RÉFÉRENCE ATHLÈTE : {context_leger}\n"
            )
        if structure:
            lignes_bloc = "\n".join(
                f"   - {ligne_semaine(s)}" for s in structure["semaines"][idx_debut:idx_debut + taille]
            )
            regle_volume = (
                f"2. {continuite}.\n"
                "   STRUCTURE DE SAISON CALCULÉE PAR L'APPLICATION (cycles de 3 semaines de charge + 1 semaine allégée ; "
                f"{resume['montee']} ; {resume['reperes']}). Volume total visé de chaque semaine du bloc, renfo "
                "compris, à ±5 % :\n"
                f"{lignes_bloc}\n"
                "   Reprends la phase indiquée dans `phase`, et mets `is_recovery_week` à true pour les semaines allégées et "
                "d'affûtage (l'application les impose). Construis directement chaque semaine à son volume visé : une "
                "semaine à plus de 5 % en dessous est complétée par l'application (séances faciles allongées).\n"
            )
        else:
            regle_volume = (
                f"2. {continuite}, puis progresse vers {vol_cible_h} h/sem (renfo compris) avec une semaine allégée "
                "(-30 %) toutes les 4 semaines du plan complet (S04, S08, S12...).\n"
            )

        lundis = [(lundi_base + timedelta(days=7 * (idx_debut + i))).isoformat() for i in range(taille)]
        types_bloc = types_de_periode(themes, lundis) if themes else []
        regle_themes = (
            "\n6. THÈMES DES BLOCS, déjà décidés d'après les forces et faiblesses de l'athlète. Chaque semaine contient les "
            "séances ci-dessous : mets leur identifiant dans `type_seance`, place-les au meilleur jour et donne-leur au moins la "
            "durée indiquée (l'application écrit leur contenu exact). Toutes les autres séances ont `type_seance` = `libre` et "
            "restent en endurance ou en technique : AUCUNE autre séance intense de vélo ou de course à pied.\n"
            f"{texte_themes(themes, lundis, profil_athlete_complet)}"
            if types_bloc
            else ""
        )
        prompt = (
            "Tu es un entraîneur expert en sports d'endurance. "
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
            f"   {CONSIGNE_MOMENT.format(champ='contenu')}\n"
            f"{regle_volume}"
            "3. Respecte strictement les quotas (fixes vs IA_AUTO), jours fixes, jours de repos et règles d'agencement du cadre ci-dessus.\n"
            "4. Unités unifiées : Natation en mètres dans `volume` (ex: '2 200 m') et km dans `distance_km` (ex: 2.2) ; "
            "Course à pied obligatoirement en km dans `volume` et `distance_km` ; Vélo en durée + km. `duree_min` est un entier en minutes.\n"
            f"5. Z2 strictement <= {z2_cap} bpm (FTP {seuils['ftp_velo_w']} W, Seuil CAP {seuils['allure_seuil_cap']}/km, "
            f"CSS {seuils['css_natation']}/100m). Rédige en français concis."
            f"{regle_themes}"
        )

        if not appels_vides:  # une réponse vide est redemandée dans la même étape
            progression.etape(f"Semaines {num_debut} à {num_fin} sur {nb_semaines} : construction par l'IA")
        ia: dict[str, Any] = {}
        try:
            raw_json = appeler_ia_json(
                prompt=prompt,
                etiquette=etiquette,
                temperature=0.2,
                schema=schema_reponse_macro(taille, types_bloc),
                usage="macro",
                suivi=ia,
            )
        except RuntimeError as exc:
            if not semaines_collectees:
                raise
            n = len(semaines_collectees)
            vendredi = (lundi_base + timedelta(days=4)).strftime("%d/%m")
            raise RuntimeError(
                f"{exc} Les semaines S01 à S{n:02d} déjà générées ({n}/{nb_semaines}) sont gardées. Relance d'ici le "
                f"vendredi {vendredi} avec le même profil (réglages inchangés) et le même nombre de semaines : seules "
                f"les semaines S{n + 1:02d} à S{nb_semaines:02d} seront demandées à l'IA."
            ) from exc
        libelle_ia = _libelle_ia(ia)
        if libelle_ia and libelle_ia not in ia_utilisees:
            ia_utilisees.append(libelle_ia)
        bloc_compact = _parser_reponse_compacte(raw_json)
        if not titre_plan:
            titre_plan = bloc_compact.plan_title
        if not strategie:
            strategie = bloc_compact.macro_strategy

        nouvelles = bloc_compact.weeks[:taille]
        if not nouvelles:
            appels_vides += 1
            if appels_vides < MAX_APPELS_VIDES_CONSECUTIFS:
                progression.alerter("L'IA n'a renvoyé aucune semaine : nouvelle demande")
            if appels_vides >= MAX_APPELS_VIDES_CONSECUTIFS:
                raise RuntimeError(
                    f"L'IA n'a renvoyé aucune semaine pour S{num_debut:02d}..S{num_fin:02d} "
                    f"({len(semaines_collectees)}/{nb_semaines} semaines obtenues). "
                    "Plan incomplet non importé : relance la génération"
                    + (", les semaines déjà obtenues seront reprises." if semaines_collectees else ".")
                )
            continue
        appels_vides = 0

        if len(nouvelles) < taille:
            progression.journal(
                f"[{etiquette}] Bloc incomplet ({len(nouvelles)}/{taille} semaines) : "
                "les semaines manquantes sont redemandées."
            )
            progression.alerter(
                f"L'IA n'a renvoyé que {len(nouvelles)} semaine(s) sur {taille} : les suivantes sont redemandées"
            )

        for cw in nouvelles:
            semaines_collectees.append(
                _hydrater_semaine(
                    cw=cw,
                    idx_global=len(semaines_collectees),
                    lundi_base=lundi_base,
                    profil_entrainement=profil_ent_complet,
                    profil_athlete=profil_athlete_complet,
                    structure=structure,
                    strategie=themes,
                )
            )
            compactes.append(cw)
        _sauver_generation_en_cours(signature, titre_plan, strategie, compactes, reference, themes)
        progression.avancer(len(semaines_collectees), nb_semaines, "semaines")
        progression.terminer_etape(
            f"Semaines {num_debut} à {num_debut + len(nouvelles) - 1} sur {nb_semaines} obtenues"
            + (f" avec {libelle_ia}" if libelle_ia else "")
        )

    if reference and semaines_collectees:
        vise = structure["semaines"][0]["endurance_min"] if structure else reference["cible_s01_endurance_min"]
        reference["s01"] = {**_bilan_semaine(semaines_collectees[0]), "vise_endurance_min": vise}
        progression.journal(
            f"[Macro] S01 obtenue : {reference['s01']['endurance_min']} min de natation + vélo + course pour "
            f"{vise} visées, sortie longue vélo {reference['s01']['sortie_longue_velo_min']} min, "
            f"course longue {reference['s01']['sortie_longue_course_min']} min."
        )
    return MacroPlanPayload(
        plan_title=titre_plan or f"Macro-Planning Triathlon ({len(semaines_collectees)} semaines)",
        total_weeks=len(semaines_collectees),
        macro_strategy=strategie,
        weeks=semaines_collectees,
        semaines_reprises=semaines_reprises,
        ia=ia_utilisees,
        reference_depart=reference,
        structure_saison=structure,
        strategie_blocs=themes,
    )
