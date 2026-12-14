"""
Règles du profil d'entraînement partagées par les coachs et les garde-fous : jours de la semaine, quotas de séances
par discipline, jours fixes, règles d'agencement cochées, options « l'IA décide ».
"""
import re
from datetime import date
from typing import Any

from core.database import JOURS_SEMAINE_ORDRE, normaliser_moment
from core.utils import canoniser_discipline, index_jour_fr, parse_float_tolerant, parse_int_tolerant, sans_accents


LIBELLES_REGLES_AGENCEMENT = {
    "separer_sorties_longues_weekend": (
        "Séparer la sortie longue vélo et la sortie longue course à pied sur deux jours distincts du week-end "
        "(sauf enchaînement / brick court explicitement prévu en phase spécifique)."
    ),
    "pas_intense_veille_sortie_longue": (
        "Ne placer aucune séance à haute intensité (seuil, VMA, force lourde) la veille d'une sortie longue."
    ),
    "cap_en_kilometres": (
        "Exprimer systématiquement le volume de course à pied en kilomètres (jamais uniquement en minutes)."
    ),
    "z2_strict_endurance": (
        "Maintenir toutes les séances d'endurance fondamentale strictement sous le plafond cardiaque Z2 (<= plafond_z2_bpm)."
    ),
    "pas_enchainement_nat_cap_intense": (
        "Éviter de cumuler une séance intense de natation et une séance intense de course à pied le même jour."
    ),
}
LIBELLES_DISCIPLINES_FIXES = {
    "natation": "Natation",
    "velo": "Vélo",
    "course": "Course à pied",
    "cap": "Course à pied",
    "renfo": "Renforcement / Musculation",
    "musculation": "Renforcement / Musculation",
}
_sans_accents = sans_accents  # alias conservé pour compatibilité (canoniser_discipline vit dans core.utils)


def normaliser_jour_fr(val: str) -> str:
    txt = _sans_accents(val)
    for j in JOURS_SEMAINE_ORDRE:
        if txt.startswith(j.lower()[:3]):
            return j
    return "Lundi"


_RE_NATATION_VOULUE = re.compile(r"\bnatation|\bnage|\bpiscine|eau libre")


def sports_hors_objectif(profil_entrainement: dict[str, Any]) -> set[str]:
    """Sports d'endurance absents de l'épreuve principale et des courses à venir ; vide si l'épreuve n'est pas reconnue."""
    # Import tardif : la bibliothèque de séances dépend (par les objectifs intermédiaires) de ce module
    from core.database import _normaliser_objectifs_intermediaires
    from services.bibliotheque_seances import SPORTS, evenement_intermediaire, evenement_principal, sports_evenement

    utiles = sports_evenement(evenement_principal(profil_entrainement))
    aujourdhui = date.today().isoformat()
    for o in _normaliser_objectifs_intermediaires(profil_entrainement.get("objectifs_intermediaires")):
        if o["date"] >= aujourdhui:
            utiles = utiles | sports_evenement(evenement_intermediaire(o))
    return set(SPORTS) - utiles


def extraire_flags_profil(profil_entrainement: dict[str, Any]) -> dict[str, Any]:
    """Résout de façon identique les modes IA Auto vs Fixes par discipline pour les deux coaches."""
    p = profil_entrainement or {}
    has_per_disc_q = any(
        k in p
        for k in (
            "quotas_ia_auto_natation",
            "quotas_ia_auto_velo",
            "quotas_ia_auto_course",
            "quotas_ia_auto_renfo",
        )
    )
    if has_per_disc_q:
        q_nat = bool(p.get("quotas_ia_auto_natation"))
        q_velo = bool(p.get("quotas_ia_auto_velo"))
        q_cap = bool(p.get("quotas_ia_auto_course"))
        q_renfo = bool(p.get("quotas_ia_auto_renfo"))
    else:
        q_nat = q_velo = q_cap = q_renfo = bool(p.get("quotas_ia_auto"))

    has_per_disc_sl = any(
        k in p for k in ("sortie_longue_ia_auto_velo", "sortie_longue_ia_auto_course")
    )
    if has_per_disc_sl:
        sl_velo = bool(p.get("sortie_longue_ia_auto_velo"))
        sl_cap = bool(p.get("sortie_longue_ia_auto_course"))
    else:
        sl_velo = sl_cap = bool(p.get("sortie_longue_ia_auto"))

    # « IA auto » sur un sport que l'épreuve ne demande pas : pas de natation (sauf si l'athlète en parle dans son objectif
    # ou ses consignes), les autres restent un complément facultatif
    hors = sports_hors_objectif(p) if (q_nat or q_velo or q_cap) else set()
    nb_nat = max(0, parse_int_tolerant(p.get("nb_natation"), 0))
    textes = sans_accents(f"{p.get('consignes_specifiques') or ''} {p.get('objectif_principal') or ''}")
    nat_ecartee = q_nat and "natation" in hors and not _RE_NATATION_VOULUE.search(textes)
    if nat_ecartee:
        q_nat, nb_nat = False, 0
    autos = {"natation": q_nat, "velo": q_velo, "course": q_cap}

    return {
        "natation_ecartee": nat_ecartee,
        "facultatifs": {s for s in hors if autos[s]},
        "q_nat_auto": q_nat,
        "q_velo_auto": q_velo,
        "q_cap_auto": q_cap,
        "q_renfo_auto": q_renfo,
        "nb_natation": nb_nat,
        "nb_velo": max(0, parse_int_tolerant(p.get("nb_velo"), 0)),
        "nb_course": max(0, parse_int_tolerant(p.get("nb_course"), 0)),
        "nb_renfo": max(0, parse_int_tolerant(p.get("nb_renfo"), 0)),
        "sl_velo_auto": sl_velo,
        "sl_cap_auto": sl_cap,
        "max_velo_min": parse_int_tolerant(p.get("duree_max_sortie_longue_velo"), 0) or 240,
        "max_cap_km": parse_float_tolerant(p.get("distance_max_sortie_longue_cap"), 0.0) or 24.0,
    }


# Correspondance discipline canonique -> (clé du flag IA auto, clé du quota fixe, libellé)
QUOTAS_DISCIPLINES = {
    "natation": ("q_nat_auto", "nb_natation", "Natation"),
    "velo": ("q_velo_auto", "nb_velo", "Vélo"),
    "course": ("q_cap_auto", "nb_course", "Course à pied"),
    "renfo": ("q_renfo_auto", "nb_renfo", "Renforcement"),
}


def _ligne_quota(flags: dict[str, Any], discipline: str) -> str:
    cle_auto, cle_nb, libelle = QUOTAS_DISCIPLINES[discipline]
    if discipline in flags["facultatifs"]:
        return (
            f"     * {libelle} : IA AUTO, sport FACULTATIF car absent de l'objectif. 0 séance est un choix normal ; sinon quelques "
            "séances faciles, seulement pour compléter le volume sans ajouter de fatigue. Les séances du sport de l'objectif passent avant"
        )
    if flags[cle_auto]:
        return f"     * {libelle} : IA AUTO (optimisation libre)"
    nb = flags[cle_nb]
    if discipline == "natation" and flags["natation_ecartee"]:
        return f"     * {libelle} : AUCUNE séance (sport absent de l'objectif)"
    if nb == 0:
        return f"     * {libelle} : AUCUNE séance (quota fixe = 0)"
    return f"     * {libelle} : {nb} séance(s) strictement attendue(s)"


def texte_quota(flags: dict[str, Any], discipline: str, auto: str = "IA Auto") -> str | int:
    """Quota tel qu'il est vraiment appliqué, pour l'affichage : « IA Auto » ou le nombre de séances."""
    cle_auto, cle_nb, _ = QUOTAS_DISCIPLINES[discipline]
    return auto if flags[cle_auto] else flags[cle_nb]


def _disciplines_sans_seance(profil_entrainement: dict[str, Any]) -> set[str]:
    """Disciplines sans aucune séance (quota à 0) : leurs jours fixes ne s'appliquent pas."""
    flags = extraire_flags_profil(profil_entrainement)
    return {
        d for d, (cle_auto, cle_nb, _) in QUOTAS_DISCIPLINES.items()
        if not flags[cle_auto] and flags[cle_nb] == 0 and profil_entrainement.get(cle_nb) is not None
    }


def _jours_fixes_par_discipline(profil_entrainement: dict[str, Any]) -> dict[str, list[str]]:
    """Jours fixes du profil indexés par discipline canonique : {'natation': ['Lundi', 'Jeudi'], ...}."""
    resultat: dict[str, list[str]] = {}
    absentes = _disciplines_sans_seance(profil_entrainement)
    for cle, jours in (profil_entrainement.get("jours_fixes") or {}).items():
        dc = canoniser_discipline(str(cle))
        if dc not in QUOTAS_DISCIPLINES or dc in absentes or not isinstance(jours, list):
            continue
        for j in jours:
            if index_jour_fr(str(j)) is None:
                continue
            jour = normaliser_jour_fr(str(j))
            if jour not in resultat.setdefault(dc, []):
                resultat[dc].append(jour)
    return resultat


def moments_jours_fixes(profil_entrainement: dict[str, Any]) -> dict[tuple[str, str], str]:
    """Moment de la journée choisi pour un jour fixe : {('natation', 'Lundi'): 'matin', ...}."""
    resultat: dict[tuple[str, str], str] = {}
    for cle, moments in (profil_entrainement.get("moments_fixes") or {}).items():
        for jour, valeur in (moments or {}).items():
            moment = normaliser_moment(valeur)
            if moment and index_jour_fr(str(jour)) is not None:
                resultat[(canoniser_discipline(str(cle)), normaliser_jour_fr(str(jour)))] = moment
    return resultat


def lignes_jours_fixes(profil_entrainement: dict[str, Any]) -> list[str]:
    """Jours fixes en clair, une ligne par discipline : « Natation : Lundi (matin), Jeudi »."""
    moments = moments_jours_fixes(profil_entrainement)
    absentes = _disciplines_sans_seance(profil_entrainement)
    lignes = []
    for cle, jours in (profil_entrainement.get("jours_fixes") or {}).items():
        dc = canoniser_discipline(str(cle))
        if not jours or dc in absentes:
            continue
        textes = [f"{j} ({moments[(dc, j)]})" if (dc, j) in moments else j for j in jours]
        lignes.append(f"{LIBELLES_DISCIPLINES_FIXES.get(cle.lower(), cle.capitalize())} : {', '.join(textes)}")
    return lignes
