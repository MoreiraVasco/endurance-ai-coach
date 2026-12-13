"""
Thème de chaque bloc du macro-planning (3 semaines de charge + 1 allégée). L'IA choisit, en une seule demande pour toute
la saison, la priorité de chaque bloc d'après le profil, les données de la montre et les courses ; l'application vérifie
ce choix, corrige ce qui n'est pas cohérent, puis en déduit la séance clé de chaque semaine et son niveau.

Règles de cohérence imposées par l'application :
- une seule priorité par bloc (un sport, une qualité), les autres sports en entretien sans séance intense ;
- deux types de séances clés au plus, de la même famille, repris de semaine en semaine avec un niveau de plus ;
- une qualité adaptée à la phase (vitesse, force et VMA loin de la course, allure de course près de la course) ;
- jamais la même priorité plus de deux blocs de suite ; un point fort ne devient pas la priorité d'un bloc de base ;
- semaine allégée : rappel court ou test, semaine de course : la course elle-même.
"""
import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from core.database import JOURS_SEMAINE_ORDRE, _normaliser_objectifs_intermediaires, get_connection
from core.utils import canoniser_discipline, parse_bool_tolerant, parse_int_tolerant, sans_accents
from services.bibliotheque_seances import (
    PHASES_QUALITE,
    QUALITES,
    QUALITES_VOISINES,
    SPORTS,
    TEST_PAR_SPORT,
    TYPES_SEANCES,
    allure_est_dure,
    evenement_intermediaire,
    evenement_principal,
    nombre_niveaux,
    qualites_sport,
    rendre_seance,
    sports_evenement,
    types_entretien,
    types_pour,
)
from services.garde_fous_charge import DUREE_SORTIE_LONGUE_MIN, _est_seance_course, _rendre_seance_facile, _seance_dure
from services.gemini_client import schema_booleen, schema_entier, schema_liste, schema_objet, schema_texte
from services.ia_client import appeler_ia_json
from services.profil_performance import formater_evaluation, niveaux_par_qualite
from services.regles_profil import QUOTAS_DISCIPLINES, _jours_fixes_par_discipline, extraire_flags_profil

MAX_BLOCS_MEME_THEME = 2
TYPES_SEMAINE_CHARGE = {"charge", "pic"}
LIBELLES_PHASE = {"base": "base", "dev": "développement", "spe": "spécifique", "pic": "pic de volume", "aff": "affûtage et course"}
# Ordre de préférence de l'application quand elle choisit elle-même, par phase
_PREFERENCES = {
    "base": ("force", "vma", "pma", "seuil", "endurance", "vitesse", "technique"),
    "dev": ("seuil", "vma", "pma", "endurance", "force", "vitesse", "technique"),
    "spe": ("endurance", "seuil", "allure", "technique"),
    "pic": ("allure", "endurance"),
    "aff": ("allure",),
}
_POIDS_NIVEAU = {"faible": 0, "inconnu": 1, "moyen": 1, "fort": 3}
_ENTRETIEN_DEFAUT = {
    "course": ("course_lignes_droites", "course_tempo"),
    "velo": ("velo_force", "velo_tempo", "velo_velocite"),
    "natation": ("natation_technique", "natation_endurance", "natation_force"),
}


# ------------------------------------------------------------------------------------------------ découpage en blocs
def _categorie_phase(semaine: dict[str, Any]) -> str:
    if semaine["type"] in ("affutage", "course", "apres_course"):
        return "aff"
    if semaine["type"] == "pic":
        return "pic"
    phase = sans_accents(semaine.get("phase"))
    if "specifique" in phase:
        return "spe"
    return "base" if "base" in phase else "dev"


def semaines_sans_structure(lundi: date, nb: int, date_course: str | None) -> list[dict[str, Any]]:
    """Semaines d'un plan sans structure de saison (aucun historique) : une semaine allégée toutes les quatre."""
    from core.database import calculer_echeance_et_phase  # noqa: PLC0415

    course = date.fromisoformat(date_course[:10]) if date_course else None
    semaines = []
    for i in range(nb):
        debut = lundi + timedelta(weeks=i)
        restantes = (course - debut).days // 7 if course else None
        if restantes is not None and restantes <= 2:
            type_semaine = "apres_course" if restantes < 0 else ("course" if restantes == 0 else "affutage")
        else:
            type_semaine = "allegee" if i % 4 == 3 else "charge"
        semaines.append({"semaine": i + 1, "lundi": debut.isoformat(), "type": type_semaine,
                         "phase": calculer_echeance_et_phase(date_course, debut)["phase_periodisation"]})
    return semaines


def decouper_blocs(semaines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Blocs du plan : chacun se termine par sa semaine allégée ; le pic puis l'affûtage et la course ont leur bloc."""
    groupes: list[list[dict]] = []
    for s in semaines:
        if groupes:
            precedente = groupes[-1][-1]
            nouveau = (
                (precedente["type"] == "allegee" and len(groupes[-1]) > 1)
                or (_categorie_phase(s) in ("pic", "aff") and _categorie_phase(precedente) != _categorie_phase(s))
            )
        else:
            nouveau = True
        if nouveau:
            groupes.append([s])
        else:
            groupes[-1].append(s)
    blocs = []
    for i, groupe in enumerate(groupes):
        charge = [s for s in groupe if s["type"] in TYPES_SEMAINE_CHARGE] or groupe
        blocs.append({
            "bloc": i + 1,
            "semaine_debut": groupe[0]["semaine"],
            "semaine_fin": groupe[-1]["semaine"],
            "lundi_debut": groupe[0]["lundi"],
            "dimanche_fin": (date.fromisoformat(groupe[-1]["lundi"]) + timedelta(days=6)).isoformat(),
            "phase": _categorie_phase(charge[0]),
            "_semaines": groupe,
        })
    return blocs


def _courses_par_bloc(blocs: list[dict], profil: dict[str, Any]) -> list[dict[str, Any]]:
    """Objectifs intermédiaires datés dans le plan, avec le bloc qui les contient ou les prépare."""
    principale = str(profil.get("date_competition") or "")[:10]
    courses = []
    for o in _normaliser_objectifs_intermediaires(profil.get("objectifs_intermediaires")):
        if o["date"] != principale and blocs[0]["lundi_debut"] <= o["date"] <= blocs[-1]["dimanche_fin"]:
            courses.append({**o, "evenement": evenement_intermediaire(o)})
    return courses


def _evenement_bloc(bloc: dict[str, Any], courses: list[dict], principal: dict[str, Any], sport: str) -> dict[str, Any]:
    """Épreuve dont l'allure se travaille dans le bloc : course proche (pendant le bloc ou 2 semaines après), sinon l'objectif."""
    if bloc["phase"] not in ("pic", "aff"):
        # Une course dans la première semaine du bloc a été préparée par le bloc précédent
        debut = (date.fromisoformat(bloc["lundi_debut"]) + timedelta(days=7)).isoformat()
        limite = (date.fromisoformat(bloc["dimanche_fin"]) + timedelta(days=14)).isoformat()
        for c in courses:
            if debut <= c["date"] <= limite and c["niveau"] >= 2 and sport in sports_evenement(c["evenement"]):
                return {**c["evenement"], "proche": True}
    return principal


def sports_du_plan(profil: dict[str, Any]) -> list[str]:
    """Sports d'endurance pratiqués selon les quotas du profil."""
    flags = extraire_flags_profil(profil)
    return [s for s in SPORTS if flags[QUOTAS_DISCIPLINES[s][0]] or flags[QUOTAS_DISCIPLINES[s][1]] > 0]


# -------------------------------------------------------------------------------------------- choix et vérification
class _Contexte:
    def __init__(self, blocs, profil, evaluation):
        self.blocs, self.profil, self.evaluation = blocs, profil, evaluation
        self.sports = sports_du_plan(profil)
        self.principal = evenement_principal(profil)
        self.prioritaires = [s for s in self.sports if s in sports_evenement(self.principal)] or self.sports
        self.courses = _courses_par_bloc(blocs, profil)
        self.niveaux = niveaux_par_qualite(evaluation)

    def evenement(self, bloc: dict, sport: str) -> dict:
        return _evenement_bloc(bloc, self.courses, self.principal, sport)

    def qualite_permise(self, bloc: dict, sport: str, qualite: str) -> bool:
        if qualite not in qualites_sport(sport) or not types_pour(sport, qualite, self.evenement(bloc, sport)):
            return False
        if qualite == "allure":  # avant la phase spécifique, l'allure ne se travaille que pour une course proche
            return bloc["phase"] in ("spe", "pic", "aff") or bool(self.evenement(bloc, sport).get("proche"))
        return bloc["phase"] in PHASES_QUALITE[qualite]


def _themes_de_suite(choisis: list[dict], sport: str, qualite: str) -> int:
    n = 0
    for b in reversed(choisis):
        if (b["sport"], b["qualite"]) != (sport, qualite):
            break
        n += 1
    return n


def _choix_application(ctx: _Contexte, bloc: dict, choisis: list[dict]) -> tuple[str, str]:
    """Priorité choisie par l'application : faiblesse d'abord, adaptée à la phase, sans répéter les blocs précédents."""
    preferences = _PREFERENCES[bloc["phase"]]
    candidats = []
    for sport in ctx.prioritaires:
        for qualite in qualites_sport(sport):
            if not ctx.qualite_permise(bloc, sport, qualite) or _themes_de_suite(choisis, sport, qualite) >= MAX_BLOCS_MEME_THEME:
                continue
            proche = bool(ctx.evenement(bloc, sport).get("proche"))
            deja = sum(1 for b in choisis if (b["sport"], b["qualite"]) == (sport, qualite))
            meme_sport = bool(choisis) and choisis[-1]["sport"] == sport
            candidats.append((
                _POIDS_NIVEAU[ctx.niveaux.get((sport, qualite), "inconnu")] + 2 * deja + 2 * meme_sport - 3 * proche
                + (2 if sport == "natation" else 0)
                - (sport == "velo" and ctx.principal["genre"].startswith("tri")),  # la natation progresse par la technique
                preferences.index(qualite) if qualite in preferences else 9, ctx.prioritaires.index(sport), sport, qualite,
            ))
    if candidats:
        *_, sport, qualite = min(candidats)
        return sport, qualite
    sport = ctx.prioritaires[0]
    return sport, next((q for q in qualites_sport(sport) if ctx.qualite_permise(bloc, sport, q)), "endurance")


def _types_valides(ctx: _Contexte, bloc: dict, sport: str, qualite: str, demandes: list[str]) -> list[str]:
    """Deux types au plus : au moins un de la qualité du bloc, l'autre de la même famille et adapté à la phase."""
    evenement = ctx.evenement(bloc, sport)
    propres = types_pour(sport, qualite, evenement)
    voisins = [
        t for q in QUALITES_VOISINES[qualite] if ctx.qualite_permise(bloc, sport, q)
        for t in types_pour(sport, q, evenement) if ctx.niveaux.get((sport, q)) != "fort"
    ]
    gardes = list(dict.fromkeys(t for t in demandes if t in propres or t in voisins))[:2]
    if any(t in propres for t in gardes):
        return gardes
    non_entretien = [t for t in propres if not TYPES_SEANCES[t]["entretien"]] or propres
    if gardes:
        return [non_entretien[0], gardes[0]]
    # Choix de l'application : une séance dans la semaine et une dans la sortie longue si la qualité s'y prête
    autres = [t for t in propres if t != non_entretien[0]]
    return [non_entretien[0], *sorted(autres, key=lambda t: (
        TYPES_SEANCES[t]["sortie_longue"] == TYPES_SEANCES[non_entretien[0]]["sortie_longue"], TYPES_SEANCES[t]["entretien"]
    ))[:1]]


def _entretiens_possibles(ctx: _Contexte, bloc: dict, sport: str) -> list[str]:
    """
    Séances d'entretien d'un sport non prioritaire, jamais intenses. À partir de la phase spécifique, l'allure de
    l'objectif en fait partie (dans la sortie longue au pic) : la course approche, aucun sport ne doit la découvrir.
    """
    allures = []
    if bloc["phase"] in ("spe", "pic", "aff"):
        evenement = ctx.evenement(bloc, sport)
        allures = [
            t for t in types_pour(sport, "allure", evenement)
            if not allure_est_dure(t, evenement, {"allure_seuil_cap_sec": 285}) and not (TYPES_SEANCES[t]["sortie_longue"] and bloc["phase"] != "pic")
        ]
        allures.sort(key=lambda t: not TYPES_SEANCES[t]["sortie_longue"])
    if bloc["phase"] in ("pic", "aff"):
        return [*allures, *types_entretien(sport)]
    return [*types_entretien(sport), *allures]


def _entretien_valide(ctx: _Contexte, bloc: dict, sport: str, demande: str, utilises: list[str]) -> str:
    """Entretien demandé par l'IA s'il est possible, sinon celui de l'application : le moins utilisé jusqu'ici."""
    possibles = _entretiens_possibles(ctx, bloc, sport)
    if demande in possibles:
        return demande
    if bloc["phase"] in ("pic", "aff"):
        return possibles[0]
    return min(_ENTRETIEN_DEFAUT[sport], key=lambda t: utilises.count(t))


def _valider_bloc(ctx: _Contexte, bloc: dict, propose: dict[str, Any], choisis: list[dict]) -> dict[str, Any]:
    corrections: list[str] = []
    if not propose.get("sport_prioritaire"):
        propose = {}
    sport = str(propose.get("sport_prioritaire") or "").strip().lower()
    sport = sport if sport in SPORTS else canoniser_discipline(sport)
    qualite = sans_accents(propose.get("qualite"))
    motif = ""
    if propose:
        if sport not in ctx.prioritaires:
            motif = "sport absent de l'objectif ou des quotas"
        elif qualite not in qualites_sport(sport):
            motif = "qualité inconnue pour ce sport"
        elif not ctx.qualite_permise(bloc, sport, qualite):
            motif = f"{QUALITES[qualite].lower()} peu adaptée à la phase de {LIBELLES_PHASE[bloc['phase']]}"
        elif _themes_de_suite(choisis, sport, qualite) >= MAX_BLOCS_MEME_THEME and bloc["phase"] not in ("pic", "aff"):
            motif = f"même priorité plus de {MAX_BLOCS_MEME_THEME} blocs de suite"
        elif (
            ctx.niveaux.get((sport, qualite)) == "fort" and bloc["phase"] in ("base", "dev")
            and any(n == "faible" and s in ctx.prioritaires for (s, _), n in ctx.niveaux.items())
        ):
            motif = "déjà un point fort, alors que d'autres qualités sont à travailler"
    impose = not propose or bool(motif)
    if impose:
        ancien = f"{SPORTS[sport]} — {QUALITES[qualite]}" if sport in SPORTS and qualite in QUALITES else "choix de l'IA"
        sport, qualite = _choix_application(ctx, bloc, choisis)
        if motif:
            corrections.append(f"{ancien} remplacé par {SPORTS[sport]} — {QUALITES[qualite]} : {motif}.")
    demandes = [] if impose else [str(t) for t in propose.get("seances_cles") or []]
    types = _types_valides(ctx, bloc, sport, qualite, demandes)
    if demandes and set(types) != set(demandes):
        corrections.append("Séances clés ajustées pour rester dans le thème du bloc.")

    entretien = {}
    for autre in ctx.sports:
        if autre != sport:
            demande = str((propose.get("entretien") or {}).get(autre) or "") if isinstance(propose.get("entretien"), dict) else ""
            entretien[autre] = _entretien_valide(ctx, bloc, autre, demande, [b["entretien"].get(autre) for b in choisis])
    evenement = ctx.evenement(bloc, sport)
    justification = "" if impose else " ".join(str(propose.get("justification") or "").split())[:400]
    if not justification:
        niveau = ctx.niveaux.get((sport, qualite))
        justification = (
            f"Allure de « {evenement['nom']} »." if qualite == "allure"
            else ("Point à travailler d'après tes séances." if niveau == "faible" else "Qualité adaptée à cette phase.")
        )
    return {
        **{k: v for k, v in bloc.items() if not k.startswith("_")},
        "sport": sport, "qualite": qualite, "libelle": f"{SPORTS[sport]} — {QUALITES[qualite]}", "types": types,
        "entretien": entretien, "evenements": {s: ctx.evenement(bloc, s) for s in ctx.sports}, "justification": justification,
        "fil_conducteur": "" if impose else " ".join(str(propose.get("fil_conducteur") or "").split())[:300],
        "choix": "application" if impose else "ia", "corrections": corrections,
    }


def _seuil_a_mesurer(ctx: _Contexte, sport: str, testes: list[tuple[int, str]]) -> bool:
    """Seuil inconnu ou démenti par la montre, pas encore testé dans ce plan."""
    if any(s == sport for _, s in testes):
        return False
    return (
        ctx.niveaux.get((sport, "seuil"), "inconnu") == "inconnu"
        or bool((ctx.evaluation.get("estimations") or {}).get(sport, {}).get("a_verifier"))
    )


def _test_possible(ctx: _Contexte, bloc: dict, lundi: str) -> bool:
    """Un test demande de la fraîcheur : en semaine allégée, loin de toute course, hors pic et affûtage."""
    if bloc["phase"] in ("pic", "aff"):
        return False
    jour = date.fromisoformat(lundi)
    return not any(-7 <= (date.fromisoformat(c["date"]) - jour).days <= 20 for c in ctx.courses)


# ---------------------------------------------------------------------------------------- séance clé de chaque semaine
def _programmer_semaines(ctx: _Contexte, blocs_valides: list[dict], tests: dict[int, bool | None]) -> None:
    """
    Séances imposées de chaque semaine. Deux types clés alternent (A1, B1, A2) ; si l'un d'eux se place dans la sortie
    longue, les deux ont lieu chaque semaine. Un type repris dans un bloc suivant repart d'où il en était, ou un peu plus
    bas s'il est près de son dernier niveau : il monte ainsi à chaque semaine du bloc au lieu de se répéter à l'identique.
    """
    atteint: dict[str, int] = {}
    testes: list[tuple[int, str]] = []

    def monter(type_id: str) -> int:
        atteint[type_id] = min(nombre_niveaux(type_id), atteint.get(type_id, 0) + 1)
        return atteint[type_id]

    def repartir(type_id: str, fois: int) -> None:
        atteint[type_id] = max(0, min(atteint.get(type_id, 0), nombre_niveaux(type_id) - fois))

    semaines_course = {
        (date.fromisoformat(c["date"]) - timedelta(days=date.fromisoformat(c["date"]).weekday())).isoformat(): c
        for c in ctx.courses if c["niveau"] >= 2
    }
    for source, bloc in zip(ctx.blocs, blocs_valides):
        types = bloc["types"]
        ensemble = len(types) == 2 and TYPES_SEANCES[types[0]]["sortie_longue"] != TYPES_SEANCES[types[1]]["sortie_longue"]
        rang = 0
        bloc["semaines"] = []
        montees = sum(s["type"] in TYPES_SEMAINE_CHARGE and s["lundi"] not in semaines_course for s in source["_semaines"])
        for k, t in enumerate(types):
            repartir(t, montees if ensemble else len(range(k, montees, len(types))))
        for t in bloc["entretien"].values():
            repartir(t, montees)
        for s in source["_semaines"]:
            seances: list[dict[str, Any]] = []
            course = semaines_course.get(s["lundi"])
            charge = s["type"] in TYPES_SEMAINE_CHARGE
            if s["type"] in ("course", "apres_course") or (course and bloc["sport"] not in sports_evenement(course["evenement"])):
                pass  # l'effort intense de la semaine est la course
            elif charge and not course:
                for t in types if ensemble else [types[rang % len(types)]]:
                    seances.append({"type": t, "niveau": monter(t), "rappel": False, "role": "cle"})
                rang += 1
            else:  # semaine allégée, affûtage ou semaine d'une course intermédiaire : rappel court, sans sortie longue dure
                demande = tests.get(bloc["bloc"])
                a_tester = demande if demande is not None else _seuil_a_mesurer(ctx, bloc["sport"], testes)
                a_tester = a_tester and (not testes or testes[-1][0] < bloc["bloc"] - 1)  # pas deux blocs testés de suite
                if s["type"] == "allegee" and a_tester and not course and _test_possible(ctx, bloc, s["lundi"]):
                    testes.append((bloc["bloc"], bloc["sport"]))
                    seances.append({"type": TEST_PAR_SPORT[bloc["sport"]], "niveau": 1, "rappel": False, "role": "test"})
                else:
                    courts = [t for t in types if not TYPES_SEANCES[t]["sortie_longue"]]
                    if not courts and s["type"] == "affutage":
                        courts = [t for t in types_pour(bloc["sport"], "allure") if not TYPES_SEANCES[t]["sortie_longue"]]
                    if courts:
                        seances.append({"type": courts[-1], "niveau": max(1, atteint.get(courts[-1], 1) - 1), "rappel": True,
                                        "role": "cle"})
            if s["type"] not in ("course", "apres_course"):
                for sport, t in bloc["entretien"].items():
                    niveau = monter(t) if charge and not course else max(1, atteint.get(t, 1) - 1)
                    seances.append({"type": t, "niveau": niveau, "rappel": not charge or bool(course), "role": "entretien"})
            bloc["semaines"].append({
                "semaine": s["semaine"], "lundi": s["lundi"], "type": s["type"],
                "course": course["nom"] if course else "", "seances": seances,
            })


def construire_strategie(
    blocs: list[dict], profil: dict[str, Any], evaluation: dict[str, Any], reponse: dict[str, Any] | None
) -> dict[str, Any]:
    """Stratégie vérifiée à partir de la réponse de l'IA ; sans réponse exploitable, l'application choisit elle-même."""
    ctx = _Contexte(blocs, profil, evaluation)
    proposes: dict[int, dict] = {}
    for k, b in enumerate((reponse or {}).get("blocs") or []):
        if isinstance(b, dict):
            proposes.setdefault(parse_int_tolerant(b.get("bloc"), 0) or k + 1, b)
    valides: list[dict] = []
    tests: dict[int, bool | None] = {}
    for bloc in blocs:
        propose = proposes.get(bloc["bloc"]) or {}
        if isinstance(propose.get("entretien"), list):  # liste de types : rangée par sport
            propose = {**propose, "entretien": {
                TYPES_SEANCES[t]["sport"]: t for t in map(str, propose["entretien"]) if t in TYPES_SEANCES}}
        tests[bloc["bloc"]] = parse_bool_tolerant(propose["test_fin_bloc"]) if "test_fin_bloc" in propose else None
        valides.append(_valider_bloc(ctx, bloc, propose, valides))
    _programmer_semaines(ctx, valides, tests)
    return {
        "vision": " ".join(str((reponse or {}).get("vision") or "").split())[:800],
        "source": "ia" if any(b["choix"] == "ia" for b in valides) else "application",
        "evaluation": evaluation,
        "blocs": valides,
    }


# --------------------------------------------------------------------------------------------------- demande à l'IA
def schema_strategie(nb_blocs: int, sports: list[str]) -> Any:
    types = [t for t, d in TYPES_SEANCES.items() if d["sport"] in sports and d["qualite"] != "test"]
    qualites = [q for q in QUALITES if any(q in qualites_sport(s) for s in sports)]
    return schema_objet({
        "vision": schema_texte("Fil de la saison en 2 ou 3 phrases simples"),
        "blocs": schema_liste(schema_objet({
            "bloc": schema_entier("Numéro du bloc"),
            "sport_prioritaire": schema_texte(enum=sports),
            "qualite": schema_texte(enum=qualites),
            "seances_cles": schema_liste(schema_texte(enum=types)),
            "entretien": schema_liste(schema_texte(enum=types)),
            "test_fin_bloc": schema_booleen("Test court en semaine allégée pour mesurer les progrès"),
            "fil_conducteur": schema_texte("Comment les semaines du bloc se suivent"),
            "justification": schema_texte("Donnée du profil, de la montre ou date de course qui justifie ce thème"),
        }), min_items=nb_blocs, max_items=nb_blocs),
    })


def _prompt_strategie(ctx: _Contexte, cadre: str, seuils: dict[str, Any]) -> str:
    lignes_blocs = []
    for b in ctx.blocs:
        courses = [c for c in ctx.courses if b["lundi_debut"] <= c["date"] <= b["dimanche_fin"]]
        permis = ", ".join(
            f"{s} ({', '.join(q for q in qualites_sport(s) if ctx.qualite_permise(b, s, q))})" for s in ctx.prioritaires
            if any(ctx.qualite_permise(b, s, q) for q in qualites_sport(s))
        )
        lignes_blocs.append(
            f"- Bloc {b['bloc']} : S{b['semaine_debut']:02d} à S{b['semaine_fin']:02d} (du {b['lundi_debut']} au "
            f"{b['dimanche_fin']}), phase {LIBELLES_PHASE[b['phase']]}"
            + "".join(f", COURSE le {c['date']} : {c['nom']} ({c['distance'] or c['sport']}, niveau {c['niveau']})" for c in courses)
            + f". Priorités possibles : {permis}."
        )
    catalogue = []
    for sport in ctx.sports:
        catalogue.append(f"{SPORTS[sport]} (sport « {sport} ») :")
        for cle, t in TYPES_SEANCES.items():
            if t["sport"] == sport and t["qualite"] != "test":
                nature = "entretien possible" if t["entretien"] else ("intense" if t["dur"] else "non intense")
                longue = ", dans la sortie longue" if t["sortie_longue"] else ""
                catalogue.append(f"  - {cle} [{t['qualite']}] {t['nom']} : {t['but']} ({nature}{longue})")
    return (
        "Tu es un entraîneur expert en sports d'endurance. Tu fixes le thème de chaque bloc d'une préparation, avant que les "
        "semaines soient écrites. Réponds UNIQUEMENT en JSON valide.\n\n"
        f"{cadre}\n\n"
        f"SEUILS : allure seuil {seuils.get('allure_seuil_cap')}/km, FTP {seuils.get('ftp_velo_w')} W, CSS "
        f"{seuils.get('css_natation')}/100m.\n\n"
        "FORCES ET FAIBLESSES DE L'ATHLÈTE (12 dernières semaines de montre, ou avis de l'athlète) :\n"
        f"{formater_evaluation(ctx.evaluation, ctx.sports)}\n\n"
        "BLOCS DU PLAN (3 semaines de charge + 1 allégée en général) :\n" + "\n".join(lignes_blocs) + "\n\n"
        "TYPES DE SÉANCES DISPONIBLES :\n" + "\n".join(catalogue) + "\n\n"
        "RÈGLES :\n"
        f"1. `blocs` contient exactement {len(ctx.blocs)} éléments, dans l'ordre.\n"
        "2. Une seule priorité par bloc : un sport et une qualité, choisis parmi les priorités possibles du bloc.\n"
        "3. La saison doit former un tout : chaque bloc prépare le suivant, de plus en plus proche des exigences de "
        "l'objectif. Change de thème quand cela sert la progression, jamais pour varier.\n"
        "4. Travaille d'abord ce qui limite l'athlète sur son objectif. Un point fort s'entretient, il ne devient pas une "
        f"priorité. Pas plus de {MAX_BLOCS_MEME_THEME} blocs de suite avec la même priorité.\n"
        "5. `seances_cles` : 1 ou 2 types du sport prioritaire, de la même famille que la qualité choisie. Ils reviennent "
        "de semaine en semaine avec un niveau de plus. Deux types qui se complètent (un dans la semaine, un dans la sortie "
        "longue) ont lieu toutes les semaines ; sinon ils alternent.\n"
        "6. `entretien` : un type « entretien possible » pour chacun des autres sports pratiqués "
        f"({', '.join(ctx.sports)}), rien pour le sport prioritaire. En phase spécifique, au pic et à l'affûtage, les séances "
        "[allure] non intenses conviennent aussi.\n"
        "7. `test_fin_bloc` : true quand il faut mesurer ou mettre à jour un seuil, au plus un bloc sur deux.\n"
        "8. `justification` : une phrase simple adressée à l'athlète (« tu »), qui cite une donnée ci-dessus. Pas de jargon."
    )


def choisir_strategie(
    semaines: list[dict[str, Any]],
    profil_entrainement: dict[str, Any],
    evaluation: dict[str, Any],
    cadre: str,
    seuils: dict[str, Any],
    suivi: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """
    Thèmes des blocs du plan : demandés à l'IA puis vérifiés. Une réponse inutilisable ou une IA indisponible ne bloque
    pas le plan : l'application choisit alors les thèmes (la demande des semaines, elle, signalera la panne).
    None quand aucun sport d'endurance n'est pratiqué.
    """
    if not semaines or not sports_du_plan(profil_entrainement):
        return None
    blocs = decouper_blocs(semaines)
    ctx = _Contexte(blocs, profil_entrainement, evaluation)
    reponse = None
    try:
        reponse = appeler_ia_json(
            prompt=_prompt_strategie(ctx, cadre, seuils),
            etiquette="Thèmes des blocs",
            temperature=0.2,
            schema=schema_strategie(len(blocs), ctx.sports),
            usage="macro",
            suivi=suivi,
        )
    except RuntimeError as exc:
        print(f"[Macro] Thèmes des blocs choisis par l'application, l'IA n'a pas répondu : {exc}", flush=True)
    strategie = construire_strategie(blocs, profil_entrainement, evaluation, reponse)
    for b in strategie["blocs"]:
        print(f"[Macro] Bloc {b['bloc']} (S{b['semaine_debut']:02d}-S{b['semaine_fin']:02d}) : {b['libelle']}, "
              f"séances {' + '.join(b['types'])}.", *b["corrections"], flush=True)
    return strategie


# ------------------------------------------------------------------------------------------------- lecture d'une semaine
def semaine_strategie(strategie: dict[str, Any] | None, lundi: str) -> tuple[dict, dict] | None:
    """(bloc, semaine) de la stratégie pour un lundi donné."""
    for bloc in (strategie or {}).get("blocs") or []:
        for semaine in bloc.get("semaines") or []:
            if semaine["lundi"] == lundi:
                return bloc, semaine
    return None


def seances_attendues(bloc: dict, semaine: dict, profil_athlete: dict[str, Any], durees: dict[str, int] | None = None) -> list[dict]:
    """Séances imposées d'une semaine, écrites avec les seuils du moment."""
    return [
        {**rendre_seance(s["type"], s["niveau"], profil_athlete, _evenement_seance(bloc, s["type"]), s["rappel"],
                         (durees or {}).get(s["type"], 0)), "role": s["role"]}
        for s in semaine["seances"] if s["type"] in TYPES_SEANCES
    ]


def _evenement_seance(bloc: dict, type_id: str) -> dict | None:
    t = TYPES_SEANCES[type_id]
    return (bloc.get("evenements") or {}).get(t["sport"]) if t["qualite"] == "allure" else None


def types_de_periode(strategie: dict[str, Any], lundis: list[str]) -> list[str]:
    types: dict[str, None] = {}
    for lundi in lundis:
        trouve = semaine_strategie(strategie, lundi)
        for s in trouve[1]["seances"] if trouve else []:
            types[s["type"]] = None
    return list(types)


def texte_themes(strategie: dict[str, Any], lundis: list[str], profil_athlete: dict[str, Any]) -> str:
    """Thème du bloc et séances imposées de chaque semaine demandée, pour les demandes de plan."""
    lignes: list[str] = []
    bloc_precedent = None
    for lundi in lundis:
        trouve = semaine_strategie(strategie, lundi)
        if not trouve:
            continue
        bloc, semaine = trouve
        if bloc["bloc"] != bloc_precedent:
            bloc_precedent = bloc["bloc"]
            lignes.append(f"   BLOC {bloc['bloc']} — priorité : {bloc['libelle']}. {bloc['justification']} {bloc['fil_conducteur']}".rstrip())
        roles = {"cle": "séance clé", "test": "test", "entretien": "entretien"}
        details = [
            f"{roles[s['role']]}{' courte' if s['rappel'] and s['role'] == 'cle' else ''} {SPORTS[s['sport']]} "
            f"`{s['type_seance']}` = {s['corps']}"
            + (", dans la sortie longue" if s["sortie_longue"] else "") + f" ({s['duree_min']} min au moins)"
            for s in seances_attendues(bloc, semaine, profil_athlete)
        ]
        if semaine["course"]:
            details.append(f"la course « {semaine['course']} » est l'effort intense de la semaine")
        lignes.append(f"   - S{semaine['semaine']:02d} : " + (" ; ".join(details) if details else "aucune séance clé, suis la phase"))
    return "\n".join(lignes)


# ------------------------------------------------------------------------------------------- application aux séances
# Effort soutenu non intense (tempo, Z3, allure course) : dans une semaine à thème, il n'a lieu que dans les séances prévues
_RE_SOUTENU = re.compile(r"\bz(?:one)?\s?3\b|tempo|allure (?:course|cible|specifique|objectif|marathon|semi)")


def _soutenue(seance: dict[str, Any]) -> bool:
    texte = sans_accents(f"{seance.get('intensite') or ''} | {seance.get('cible_cardio_allure') or ''}")
    return _seance_dure(seance) or bool(_RE_SOUTENU.search(texte))


def _canon(seance: dict[str, Any]) -> str:
    return canoniser_discipline(str(seance.get("discipline") or ""))


def _duree(seance: dict[str, Any]) -> int:
    return parse_int_tolerant(seance.get("duree_min"), 0)


def _poser(seance: dict[str, Any], attendue: dict, bloc: dict, profil_athlete: dict[str, Any]) -> None:
    """Remplace le contenu d'une séance de l'IA par celui de la bibliothèque ; jour, moment et nutrition sont gardés."""
    rendu = rendre_seance(attendue["type_seance"], attendue["niveau"], profil_athlete,
                          _evenement_seance(bloc, attendue["type_seance"]), attendue["rappel"], _duree(seance))
    etiquette = {"cle": "Séance clé", "test": "Test"}.get(attendue["role"], "Entretien")
    if attendue["role"] == "cle" and attendue["rappel"]:
        etiquette = "Séance clé, version courte"
    entete = f"[{etiquette} — {rendu['nom']}] "

    def rendre(duree: int) -> tuple[str, list[dict]]:
        autre = rendre_seance(attendue["type_seance"], attendue["niveau"], profil_athlete,
                              _evenement_seance(bloc, attendue["type_seance"]), attendue["rappel"], duree)
        return entete + autre["consignes"], autre["etapes_garmin"]

    seance.update(
        _rendre=rendre, _duree_mini=attendue["duree_min"],
        type_seance=rendu["type_seance"], duree_min=rendu["duree_min"], distance_km=rendu["distance_km"], volume="",
        intensite=rendu["intensite"], cible_cardio_allure=rendu["cible_cardio_allure"], etapes_garmin=rendu["etapes_garmin"],
    )
    seance["contenu" if "contenu" in seance and "consignes" not in seance else "consignes"] = entete + rendu["consignes"]


def _adoucir(seance: dict[str, Any], profil_athlete: dict[str, Any]) -> None:
    """Séance intense ou soutenue hors thème : endurance facile de même durée."""
    zones = (profil_athlete or {}).get("zones_calculees") or {}
    cible = {
        "velo": (zones.get("zones_velo_watts") or {}).get("Z2_endurance", ""),
        "course": (zones.get("zones_course_allure") or {}).get("Z2_endurance_fondamentale", ""),
    }.get(_canon(seance), "")
    champ = "contenu" if "contenu" in seance and "consignes" not in seance else "consignes"
    copie = {**seance, "duree_min": _duree(seance)}
    _rendre_seance_facile(copie, "Hors thème du bloc", cible or "Z2")
    seance.update(intensite=copie["intensite"], cible_cardio_allure=copie["cible_cardio_allure"], volume="",
                  etapes_garmin=copie["etapes_garmin"], type_seance="libre")
    seance[champ] = copie["consignes"]


def appliquer_theme(
    seances: list[dict[str, Any]],
    bloc: dict[str, Any],
    semaine: dict[str, Any],
    profil_entrainement: dict[str, Any],
    profil_athlete: dict[str, Any],
    jours_interdits: set[str] | None = None,
    imposer: bool = True,
) -> list[str]:
    """
    Met les séances proposées par l'IA pour une semaine dans le thème du bloc (modifiées sur place) et renvoie les
    corrections en clair :
    - séance clé, test et entretien (si une séance est assez longue) écrits par la bibliothèque ; l'emplacement est celui choisi par l'IA s'il convient,
      sinon une autre séance du même sport (jamais la veille d'une sortie longue ni `jours_interdits` : course et sa veille) ;
    - toute autre séance intense ou soutenue (tempo) de vélo ou de course devient de l'endurance facile ; une sortie longue
      garde son allure soutenue si elle n'est pas intense.
    `imposer` False (coach hebdomadaire) : une séance clé que l'IA n'a pas programmée, par exemple parce que l'athlète est
    fatigué, n'est pas ajoutée de force.
    """
    notes: list[str] = []
    interdits = set(jours_interdits or ())
    ordre = {j: i for i, j in enumerate(JOURS_SEMAINE_ORDRE)}
    reelles = [s for s in seances if _duree(s) > 0 and not _est_seance_course(s)]
    attendues = seances_attendues(bloc, semaine, profil_athlete)
    posees: set[int] = set()

    longues: dict[str, dict] = {}
    for sport in ("velo", "course"):
        du_sport = [s for s in reelles if _canon(s) == sport]
        if du_sport:
            plus_longue = max(du_sport, key=_duree)
            if len(du_sport) > 1 or _duree(plus_longue) >= DUREE_SORTIE_LONGUE_MIN[sport]:
                longues[sport] = plus_longue
    veilles = {
        JOURS_SEMAINE_ORDRE[ordre[s["jour"]] - 1]
        for sport, s in longues.items() if ordre.get(s.get("jour"), 0) > 0 and _duree(s) >= DUREE_SORTIE_LONGUE_MIN[sport]
    } if "pas_intense_veille_sortie_longue" in (profil_entrainement.get("regles_agencement") or []) else set()
    fixes = _jours_fixes_par_discipline(profil_entrainement)
    repos = {str(j) for j in profil_entrainement.get("jours_repos") or []}

    for a in sorted(attendues, key=lambda a: (a["role"] == "entretien", not a["sortie_longue"])):
        sport = a["sport"]
        candidates = [s for s in reelles if _canon(s) == sport and id(s) not in posees]
        declaree = [s for s in candidates if s.get("type_seance") == a["type_seance"]]
        if not imposer:
            candidates = declaree or [s for s in candidates if _seance_dure(s)]
            if not candidates:
                if a["role"] != "entretien":
                    notes.append(f"Séance clé du bloc ({a['nom']}) non programmée cette semaine par le coach.")
                continue
        elif a["role"] == "entretien":
            # Une séance trop courte pour ce travail reste ce qu'elle est (footing, décrassage)
            candidates = declaree or [s for s in candidates if _seance_dure(s) or _duree(s) >= 0.8 * a["duree_min"]]
        if a["sortie_longue"]:
            cible = longues.get(sport) or (max(candidates, key=_duree) if candidates else None)
            if cible is None or id(cible) in posees or cible["jour"] in interdits:
                continue
        else:
            hors_longue = [s for s in candidates if s is not longues.get(sport)]
            if not hors_longue:
                if a["role"] != "entretien":
                    notes.append(f"Séance clé du bloc ({a['nom']}) non placée : aucune séance courte de {SPORTS[sport].lower()}.")
                continue
            cible = min(hors_longue, key=lambda s: (
                s["jour"] in interdits, a["dur"] and s["jour"] in veilles, s["jour"] in repos,
                s.get("type_seance") != a["type_seance"], not _seance_dure(s), not _soutenue(s), _duree(s) < 0.7 * a["duree_min"], s["jour"] not in fixes.get(sport, [s["jour"]]),
                ordre.get(s["jour"], 9),
            ))
            if cible["jour"] in interdits:
                continue
        _poser(cible, a, bloc, profil_athlete)
        posees.add(id(cible))

    for s in reelles:
        sport = _canon(s)
        if id(s) in posees or sport not in ("velo", "course"):
            continue
        # Semaine de course : les rappels d'allure du coach restent, rien d'autre ne les remplace
        soutenue = _soutenue(s) and s is not longues.get(sport) and bool(attendues)
        if not (_seance_dure(s) or soutenue):
            continue
        ancien = str(s.get("intensite") or "intense").strip()
        _adoucir(s, profil_athlete)
        notes.append(f"{s['jour']} — {s['discipline']} « {ancien} » remplacée par « {s['intensite']} » : "
                     f"la priorité du bloc est {bloc['libelle']}.")
    return notes


def jours_de_course(profil_entrainement: dict[str, Any], lundi: date) -> set[str]:
    """Jours de course de la semaine, avec la veille et le lendemain : aucune séance clé n'y est posée."""
    dates = {str(profil_entrainement.get("date_competition") or "")[:10]} | {
        o["date"] for o in _normaliser_objectifs_intermediaires(profil_entrainement.get("objectifs_intermediaires")) if o["niveau"] >= 2
    }
    jours = set()
    for texte in dates:
        try:
            ecart = (date.fromisoformat(texte) - lundi).days
        except ValueError:
            continue
        jours |= {JOURS_SEMAINE_ORDRE[i] for i in (ecart - 1, ecart, ecart + 1) if 0 <= i <= 6}
    return jours


# ----------------------------------------------------------------------------------------------------- enregistrement
def enregistrer_strategie(strategie: dict[str, Any] | None) -> None:
    """Thèmes du plan qui vient d'être importé, relus par le coach hebdomadaire et la page du planning."""
    with get_connection() as conn:
        conn.execute("DELETE FROM strategie_blocs")
        if strategie:
            conn.execute(
                "INSERT INTO strategie_blocs (id, date_maj, contenu_json) VALUES (1, ?, ?)",
                (datetime.now().strftime("%Y-%m-%d %H:%M"), json.dumps(strategie, ensure_ascii=False)),
            )


def lire_strategie(conn: sqlite3.Connection) -> dict[str, Any] | None:
    ligne = conn.execute("SELECT contenu_json FROM strategie_blocs WHERE id = 1").fetchone()
    try:
        contenu = json.loads(ligne[0]) if ligne else None
    except (TypeError, ValueError):
        return None
    return contenu if isinstance(contenu, dict) and contenu.get("blocs") else None


def strategie_affichee(strategie: dict[str, Any] | None, profil_athlete: dict[str, Any], jour: date) -> dict[str, Any]:
    """Thèmes des blocs pour l'interface : séances de chaque semaine en clair, bloc en cours repéré."""
    if not strategie:
        return {"actif": False, "blocs": []}
    blocs = []
    for b in strategie["blocs"]:
        blocs.append({
            "bloc": b["bloc"], "semaine_debut": b["semaine_debut"], "semaine_fin": b["semaine_fin"],
            "lundi_debut": b["lundi_debut"], "dimanche_fin": b["dimanche_fin"], "phase": LIBELLES_PHASE[b["phase"]],
            "sport": b["sport"], "libelle": b["libelle"], "justification": b["justification"],
            "fil_conducteur": b["fil_conducteur"], "choix": b["choix"], "corrections": b["corrections"],
            "en_cours": b["lundi_debut"] <= jour.isoformat() <= b["dimanche_fin"],
            "types": [TYPES_SEANCES[t]["nom"] for t in b["types"] if t in TYPES_SEANCES],
            "entretien": [f"{SPORTS[s]} : {TYPES_SEANCES[t]['nom'].lower()}" for s, t in b["entretien"].items() if t in TYPES_SEANCES],
            "semaines": [
                {"semaine": s["semaine"], "lundi": s["lundi"], "type": s["type"], "course": s["course"],
                 "seances": [{"role": x["role"], "nom": x["nom"], "rappel": x["rappel"], "corps": x["corps"],
                              "sortie_longue": x["sortie_longue"]}
                             for x in seances_attendues(b, s, profil_athlete) if x["role"] != "entretien"]}
                for s in b["semaines"]
            ],
        })
    return {"actif": True, "vision": strategie.get("vision", ""), "source": strategie.get("source", "ia"), "blocs": blocs}
