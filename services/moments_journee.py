"""
Moment de la journée des séances planifiées. Une journée à plusieurs séances dit toujours comment les placer : matin,
midi, soir, ou « à la suite » d'une autre séance du même moment. Valeurs de la colonne `moment` : « matin », « midi »,
« soir », « matin (à la suite) »..., ou vide (séance seule dans sa journée, moment libre).

Priorité : moment du jour fixe choisi dans le profil, puis proposition du coach, puis consignes qui décrivent un
enchaînement, sinon répartition dans la journée (matin et soir d'abord, midi pour une troisième séance).
"""
import re
from typing import Any

from core.database import MOMENTS_JOURNEE
from core.utils import canoniser_discipline, sans_accents

A_LA_SUITE = "à la suite"
MOMENTS_PROPOSES = [*MOMENTS_JOURNEE, "a_la_suite", "libre"]  # valeurs demandées à Gemini
CONSIGNE_MOMENT = (
    "`moment` : pour chaque jour qui compte plusieurs séances, dis quand faire CHACUNE d'elles : `matin`, `midi`, `soir`, "
    "ou `a_la_suite` si elle s'enchaîne directement après la séance précédente de la liste (ex. vélo puis course à pied, "
    "footing puis renforcement). Deux séances du même jour sans enchaînement ont deux moments différents, avec le plus de "
    "récupération possible entre deux séances exigeantes. Respecte les moments imposés par le profil, et écris des "
    "`{champ}` cohérentes avec ce choix. Jour à une seule séance : `libre`."
)

Imposes = dict[tuple[str, str], str]  # (discipline canonique, jour) -> moment choisi dans le profil

_ORDRE_ENCHAINEMENT = {"natation": 0, "velo": 1, "course": 2}
_RE_ENCHAINEMENT = re.compile(r"enchain|a la suite|dans la foulee|(?:juste|directement|immediatement) apres")
_RE_NEGATION = re.compile(r"\b(?:pas|sans|aucun|eviter|jamais)\W+(?:\w+\W+){0,2}(?:enchain\w*|brick)")
_MOTS_DISCIPLINE = {
    "natation": re.compile(r"\b(?:natation|nage|piscine)"),
    "velo": re.compile(r"\b(?:velo|cycl)"),
    "course": re.compile(r"\b(?:course|cap\b|courir|footing)"),
    "renfo": re.compile(r"\b(?:renfo|muscu|gainage)"),
}


def lire_moment(valeur: Any) -> tuple[str, bool]:
    """(moment, à la suite) d'une valeur du coach, d'Excel ou de la base : « Matin (à la suite) » -> ("matin", True)."""
    texte = sans_accents(str(valeur or "")).strip()
    return next((m for m in MOMENTS_JOURNEE if texte.startswith(m)), ""), "suite" in texte or "enchain" in texte


def normaliser_moment_seance(valeur: Any) -> str:
    """Valeur enregistrée dans la colonne `moment` ; vide si elle n'est pas reconnue."""
    moment, suite = lire_moment(valeur)
    if suite:
        return f"{moment} ({A_LA_SUITE})" if moment else A_LA_SUITE
    return moment


def _discipline(seance: dict[str, Any]) -> str:
    return canoniser_discipline(str(seance.get("discipline") or ""))


def _a_placer(seance: dict[str, Any]) -> bool:
    """Faux pour un repos, et pour une course : son horaire est celui de l'organisateur."""
    return _discipline(seance) not in ("repos", "competition") and not sans_accents(
        str(seance.get("intensite") or "")
    ).startswith("competition")


def _consignes_enchainees(precedente: dict[str, Any], seance: dict[str, Any]) -> bool:
    """Les consignes de l'une des deux séances disent dans une même phrase qu'elle s'enchaîne avec l'autre."""
    for s, autre in ((precedente, seance), (seance, precedente)):
        mots_autre = _MOTS_DISCIPLINE.get(_discipline(autre))
        texte = sans_accents(f"{s.get('intensite') or ''}. {s.get('consignes') or s.get('contenu') or ''}")
        for phrase in re.split(r"[.;:\n•]", _RE_NEGATION.sub(" ", texte)):
            if mots_autre and mots_autre.search(phrase) and (_RE_ENCHAINEMENT.search(phrase) or "brick" in phrase):
                return True
    return False


def completer_moments_journee(seances: list[dict[str, Any]], imposes: Imposes | None = None) -> list[dict[str, Any]]:
    """
    Séances d'une même journée, `moment` complété, dans l'ordre où les faire. Les moments déjà posés sont gardés ; deux
    séances du même moment se font à la suite, dans l'ordre natation, vélo, course à pied. Une séance seule n'en reçoit pas.
    """
    a_placer = [s for s in seances if _a_placer(s)]
    if len(a_placer) < 2:
        for s in a_placer:
            s["moment"] = lire_moment(s.get("moment"))[0]
        return list(seances)

    creneaux: list[tuple[str, list[dict[str, Any]]]] = []  # (moment ou vide, séances enchaînées)
    for s in a_placer:
        moment, suite = lire_moment(s.get("moment"))
        if not moment and not suite:
            moment = (imposes or {}).get((_discipline(s), str(s.get("jour") or "")), "")
            suite = not moment and bool(creneaux) and _consignes_enchainees(creneaux[-1][1][-1], s)
        if suite and not moment and creneaux:
            creneaux[-1][1].append(s)
        else:
            creneaux.append((moment, [s]))

    pris = {moment for moment, _ in creneaux}
    nb_libres = sum(1 for moment, _ in creneaux if not moment)
    libres = [m for m in ("matin", "soir", "midi") if m not in pris][:nb_libres]
    libres.sort(key=MOMENTS_JOURNEE.index)
    par_moment: dict[str, list[dict[str, Any]]] = {m: [] for m in MOMENTS_JOURNEE}
    for moment, enchainees in creneaux:
        # Plus de séances que de moments : les dernières se font à la suite, le soir
        par_moment[moment or (libres.pop(0) if libres else "soir")].extend(enchainees)

    for moment, enchainees in par_moment.items():
        rangs = [i for i, s in enumerate(enchainees) if _discipline(s) in _ORDRE_ENCHAINEMENT]
        tries = sorted((enchainees[i] for i in rangs), key=lambda s: _ORDRE_ENCHAINEMENT[_discipline(s)])
        for i, s in zip(rangs, tries):
            enchainees[i] = s
        for i, s in enumerate(enchainees):
            s["moment"] = f"{moment} ({A_LA_SUITE})" if i else moment
    autres = [s for s in seances if not _a_placer(s)]
    return par_moment["matin"] + autres + par_moment["midi"] + par_moment["soir"]


def poser_moments_journee(seances: list[dict[str, Any]], jour: str, imposes: Imposes) -> list[dict[str, Any]]:
    """
    Moments d'une journée générée par un coach. `_moment_propose` (retiré ici) = (moment proposé, jour proposé, discipline
    de la séance qui la précédait). Le profil prime ; la proposition est oubliée si la séance a changé de jour, si celle
    qu'elle devait suivre n'est plus là, ou si elle tombe par hasard sur le moment qu'impose le profil à une autre.
    """
    propositions: list[tuple[str, bool]] = []
    for i, s in enumerate(seances):
        valeur, jour_propose, precedente = s.pop("_moment_propose", ("", jour, ""))
        moment, suite = lire_moment(valeur)
        perdue = jour_propose != jour or (suite and (i == 0 or _discipline(seances[i - 1]) != precedente))
        propositions.append(("", False) if perdue else (moment, suite))

    fixes = [imposes.get((_discipline(s), jour), "") if _a_placer(s) else "" for s in seances]
    seule = sum(1 for s in seances if _a_placer(s)) < 2
    for s, fixe, (moment, suite) in zip(seances, fixes, propositions):
        collision = moment and any(f == moment and p != (moment, False) and not p[1] for f, p in zip(fixes, propositions))
        if not _a_placer(s):
            s["moment"] = ""
        elif fixe or seule or collision:
            s["moment"] = fixe
        else:
            s["moment"] = A_LA_SUITE if suite else moment
    return completer_moments_journee(seances, imposes)
