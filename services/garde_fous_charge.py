"""
Contrôles de charge de la semaine, communs aux deux coachs : séances dures (jours consécutifs, plafond par phase,
règles d'agencement), volume d'endurance (raccourcir au-delà de +10 %, allonger les semaines trop légères du
macro-planning) et enveloppe de volume de la semaine. Règles : README, section « Garde-fous communs ».
"""
import re
from datetime import date
from typing import Any

from core.database import JOURS_SEMAINE_ORDRE, calculer_echeance_et_phase
from core.utils import canoniser_discipline, parse_float_tolerant, parse_int_tolerant, sans_accents
from services.objectifs_intermediaires import DISCIPLINE_SEANCE_OBJECTIF
from services.seances_outils import _formater_duree_humaine, _mettre_a_l_echelle_etapes


# --------------------------------------------------------------------------- contrôles de charge de la semaine
# Séance « dure » (nombre de séances intenses, jours consécutifs, veille de sortie longue) : lue dans l'intensité et
# la cible seulement. Les consignes ne comptent pas : une série « 10x100 m aérobie » ou un « sans seuil » y
# tromperaient la détection. Le tempo (Z3) et l'allure longue distance ne sont pas des séances dures. Seuls le vélo et la
# course à pied (enchaînements et courses compris) comptent dans les contrôles : la natation intense, peu
# traumatisante, n'est regardée que par la règle cochée « natation et course à pied intenses le même jour ».
_RE_SEANCE_DURE = re.compile(
    r"\bz(?:one)?\s?[45]\b|seuil|vma|vo2|\bpma\b|fractionn|sprint|lactique|anaerobi|sweet spot|haute intensite"
    r"|allure (?:5|10)\s?k"
)
# Fragments niés retirés avant la détection : « sans seuil », « pas de VMA », « jamais en Z4 », « sous le seuil »...
_RE_NEGATION_INTENSITE = re.compile(
    r"\b(?:sans|pas de|aucune?|jamais|eviter|interdit\w*|sous(?: le)?|en dessous du|inferieure? au)\b[^,;:|/()+.]*"
)
TOLERANCE_VOLUME_SEMAINE = 0.10  # volume d'endurance toléré jusqu'à +10 % au-dessus du volume prévu
ECART_SIGNALEMENT_VOLUME_BAS = 0.10  # programme signalé s'il est à plus de 10 % sous le volume prévu
DUREE_MIN_SEANCE_RACCOURCIE = 30  # une séance raccourcie ne descend jamais sous 30 min...
PART_MAX_RACCOURCIE = 0.25  # ... ni ne perd plus du quart de sa durée
# Macro-planning avec structure de saison : semaine complétée si elle est à plus de 5 % sous son volume visé, en
# allongeant ses séances faciles d'endurance d'un quart au plus chacune
ECART_ALLONGEMENT_VOLUME_BAS = 0.05
PART_MAX_ALLONGEE = 0.25
PART_MAX_ALLONGEE_COURSE = 0.15  # course à pied : 15 % au plus (impacts)
DISCIPLINES_VOLUME_ENDURANCE = {"natation", "velo", "course", "brick", "competition"}
# Séances intenses de vélo / course par semaine : 2 dans les phases légères (base, reprise, récupération, assimilation,
# affûtage, semaine de course), 3 dans toutes les autres (développement, seuil, endurance, spécifique, pic...)
MAX_SEANCES_DURES = {"legere": 2, "construction": 3}
_RE_PHASE_LEGERE = re.compile(
    r"\bbase\b|foncier|preparation generale|reprise|recup|assimilation|decharge|allege|transition|affutage|taper"
    r"|semaine (?:de )?course|race week"
)
DUREE_SORTIE_LONGUE_MIN = {"velo": 150, "brick": 150, "course": 75}


def _est_seance_course(s: dict[str, Any]) -> bool:
    """Course du jour J (objectif intermédiaire ou compétition principale) : jamais adoucie ni raccourcie."""
    discipline = s.get("discipline")
    return discipline in DISCIPLINE_SEANCE_OBJECTIF.values() or canoniser_discipline(discipline) == "competition"


def _seance_dure(s: dict[str, Any]) -> bool:
    """Séance intense (seuil, VMA, Z4-Z5...) d'après son intensité et sa cible ; une course compte comme intense."""
    if _est_seance_course(s):
        return True
    if canoniser_discipline(s.get("discipline")) == "renfo":
        return False
    texte = sans_accents(f"{s.get('intensite') or ''} | {s.get('cible_cardio_allure') or ''}")
    return bool(_RE_SEANCE_DURE.search(_RE_NEGATION_INTENSITE.sub(" ", texte)))


def _raccourcir_seance(s: dict[str, Any], duree: int) -> None:
    """Ramène une séance normalisée à `duree` minutes (plus courte ou plus longue) : distance, volume affiché et
    étapes Garmin suivent."""
    ratio = duree / int(s["duree_min"])
    canon = canoniser_discipline(s["discipline"])
    s["duree_min"] = duree
    km = float(s.get("distance_km") or 0.0) * ratio
    if km > 0 and canon == "natation":
        metres = int(round(km * 10.0)) * 100
        s["distance_km"] = round(metres / 1000.0, 2)
        s["distance_cible"] = f"{metres:,}".replace(",", " ") + " m"
        s["volume"] = f"{s['distance_cible']} (~{duree} min)"
    elif km > 0 and canon in ("velo", "course", "brick"):
        s["distance_km"] = round(km, 1)
        s["distance_cible"] = f"{s['distance_km']:g} km"
        s["volume"] = (
            f"{s['distance_km']:g} km ({_formater_duree_humaine(duree)})"
            if canon == "course"
            else f"{_formater_duree_humaine(duree)} • {s['distance_cible']}"
        )
    else:
        s["distance_km"] = round(km, 2)
        s["volume"] = _formater_duree_humaine(duree)
    if callable(s.get("_rendre")):  # séance de la bibliothèque : réécrite à sa nouvelle durée
        s["consignes"], s["etapes_garmin"] = s["_rendre"](duree)
    else:
        s["etapes_garmin"] = _mettre_a_l_echelle_etapes(s.get("etapes_garmin") or [], ratio)


def _rendre_seance_facile(s: dict[str, Any], etiquette: str, cible: str) -> None:
    """Séance intense ramenée en endurance facile, même durée : intensité, cible, consignes et étapes Garmin remplacées."""
    natation = canoniser_discipline(s["discipline"]) == "natation"
    consigne = (
        "Nage continue facile en endurance, avec éducatifs techniques, sans série rapide."
        if natation
        else "Endurance continue facile en Z2, sans bloc intense."
    )
    s["intensite"] = "Facile — endurance Z2"
    s["cible_cardio_allure"] = cible
    s["consignes"] = f"[{etiquette}] {consigne}"
    etape = {"type_etape": "corps", "description": consigne, "cible_type": "aucune",
             "distance_m": None, "duree_sec": int(s["duree_min"]) * 60}
    if natation and float(s.get("distance_km") or 0.0) > 0:
        etape.update(distance_m=int(round(float(s["distance_km"]) * 10.0)) * 100, duree_sec=None)
    s["etapes_garmin"] = [etape]


def _duree_max_allongee(s: dict[str, Any], enveloppe: dict[str, Any]) -> int:
    """
    Durée maximale d'une séance allongée : un quart de plus au plus (15 % pour la course à pied), sans dépasser les
    plafonds de sortie longue du profil qui ne sont pas en IA auto (`enveloppe["plafond_velo_min"]`,
    `enveloppe["plafond_course_km"]`).
    """
    duree = int(s["duree_min"] or 0)
    canon = canoniser_discipline(s["discipline"])
    maxi = int(duree * (1 + (PART_MAX_ALLONGEE_COURSE if canon == "course" else PART_MAX_ALLONGEE)))
    plafond_velo = int(enveloppe.get("plafond_velo_min") or 0)
    if canon in ("velo", "brick") and plafond_velo > 0:
        maxi = min(maxi, max(duree, plafond_velo))
    plafond_km = float(enveloppe.get("plafond_course_km") or 0.0)
    km = float(s.get("distance_km") or 0.0)
    if canon == "course" and plafond_km > 0 and km > 0:
        maxi = min(maxi, max(duree, int(duree * plafond_km / km)))
    return maxi


def _allonger_seances(candidates: list[dict[str, Any]], a_ajouter: int, enveloppe: dict[str, Any]) -> list[str]:
    """
    Ajoute environ `a_ajouter` minutes aux séances `candidates` (séances faciles d'endurance, la plus longue d'abord),
    au prorata de leur durée puis par tranches de 5 min, chacune dans sa durée maximale (_duree_max_allongee).
    Séances modifiées sur place (distance, volume affiché et étapes Garmin suivent) ; renvoie les allongements.
    """
    ajouts = {id(s): 0 for s in candidates}

    def marge(s: dict[str, Any]) -> int:
        return (_duree_max_allongee(s, enveloppe) - int(s["duree_min"]) - ajouts[id(s)]) // 5 * 5

    reste = a_ajouter
    ouvertes = [s for s in candidates if marge(s) >= 5]
    base = sum(int(s["duree_min"]) for s in ouvertes)
    if base > 0:
        for s in ouvertes:
            ajout = min(marge(s), int(a_ajouter * int(s["duree_min"]) / base) // 5 * 5)
            ajouts[id(s)] += ajout
            reste -= ajout
    progres = True
    while reste >= 5 and progres:
        progres = False
        for s in candidates:
            if reste >= 5 and marge(s) >= 5:
                ajouts[id(s)] += 5
                reste -= 5
                progres = True
    allongees = []
    for s in candidates:
        ajout = ajouts[id(s)]
        if ajout <= 0:
            continue
        duree = int(s["duree_min"])
        avant, apres = _formater_duree_humaine(duree), _formater_duree_humaine(duree + ajout)
        _raccourcir_seance(s, duree + ajout)
        s["consignes"] = (
            f"[Volume de la semaine] Séance allongée de {avant} à {apres} pour atteindre le volume prévu. "
            f"{s.get('consignes') or ''}"
        ).strip()
        allongees.append(f"{s['jour']} — {s['discipline']} de {avant} à {apres}")
    return allongees


def _sorties_longues(seances: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Plus longue séance de vélo (enchaînement compris) et de course à pied, si elle atteint le seuil de sortie longue."""
    longues: dict[str, dict[str, Any]] = {}
    for s in seances:
        canon = canoniser_discipline(s["discipline"])
        if canon not in DUREE_SORTIE_LONGUE_MIN or _est_seance_course(s):
            continue
        duree = int(s["duree_min"] or 0)
        cle = "course" if canon == "course" else "velo"
        if duree >= DUREE_SORTIE_LONGUE_MIN[canon] and (cle not in longues or duree > int(longues[cle]["duree_min"])):
            longues[cle] = s
    return longues


def _controler_charge_semaine(
    seances: list[dict[str, Any]],
    enveloppe: dict[str, Any],
    regles: set[str],
    jours_proteges: set[str],
    jours_bloques: set[str],
    fixes: dict[str, list[str]],
    cibles_faciles: dict[str, str],
    notes: list[str],
) -> None:
    """
    Contrôles de charge de la semaine (séances modifiées sur place, chaque correction notée). Séances intenses
    suivies : vélo et course à pied, enchaînements et courses compris ; la natation intense ne compte que pour la
    règle « natation et course à pied intenses le même jour » :
    - règles d'agencement cochées dans le profil : natation et course à pied intenses le même jour (natation adoucie),
      sorties longues vélo et course le même jour du week-end (l'une passe sur l'autre jour), séance intense la veille
      d'une sortie longue (adoucie) ;
    - jamais deux jours intenses de suite (le second est adouci, sauf jour de course : la veille l'est), au plus
      2 séances intenses par semaine dans les phases légères (base, reprise, assimilation, affûtage...), 3 dans les
      autres : les dernières de la semaine sont adoucies ;
    - volume d'endurance (natation, vélo, course, courses comprises, déjà réalisé compris) au plus 10 % au-dessus
      de `enveloppe["volume_min"]` : les séances d'endurance les plus longues sont raccourcies (jamais une course,
      une séance intense ou une séance de `jours_proteges`, d'un quart au plus et jamais sous 30 min) ; plus de 5 %
      en dessous avec `enveloppe["allonger_sous"]` (macro-planning et sa structure de saison), les séances faciles
      d'endurance sont allongées d'un quart au plus (15 % en course à pied), plafonds de sortie longue du profil
      respectés (mêmes exclusions) ;
      sinon, nettement en dessous, simple signalement si `enveloppe["signaler_sous"]`.
    Une séance adoucie garde sa durée. `jours_proteges` : veille / lendemain d'objectif (déjà faciles) et jours
    reconstruits autour de la compétition principale ; `jours_bloques` : jours où aucune séance n'est déplacée.
    """
    ordre = {j: i for i, j in enumerate(JOURS_SEMAINE_ORDRE)}
    courses = {id(s) for s in seances if _est_seance_course(s)}
    intenses = {id(s) for s in seances if s["jour"] not in jours_proteges and _seance_dure(s)}
    # Natation intense (course de natation comprise) suivie à part : hors plafond, jours consécutifs et veille de
    # sortie longue ; une course de natation reste une course dans `dures`
    nat_dures = {id(s) for s in seances if id(s) in intenses and canoniser_discipline(s["discipline"]) == "natation"}
    dures = intenses - (nat_dures - courses)

    def du_jour(jour: str) -> list[dict[str, Any]]:
        return [s for s in seances if s["jour"] == jour]

    def adoucir(s: dict[str, Any], etiquette: str, raison: str, suivies: set[int] | None = None) -> bool:
        suivies = dures if suivies is None else suivies
        if id(s) not in suivies or id(s) in courses:
            return False
        canon = canoniser_discipline(s["discipline"])
        _rendre_seance_facile(s, etiquette, cibles_faciles.get(canon) or cibles_faciles.get("autre", ""))
        suivies.discard(id(s))
        notes.append(f"{s['jour']} — {s['discipline']} rendue facile ({raison}).")
        return True

    if "pas_enchainement_nat_cap_intense" in regles:
        raison = "natation et course à pied intenses le même jour"
        etiquette = "Natation et course intenses le même jour"
        for jour in JOURS_SEMAINE_ORDRE:
            nat = [s for s in du_jour(jour) if id(s) in nat_dures]
            cap = [s for s in du_jour(jour) if id(s) in dures and canoniser_discipline(s["discipline"]) == "course"]
            if nat and cap and not any([adoucir(s, etiquette, raison, nat_dures) for s in nat]):
                for s in cap:
                    adoucir(s, etiquette, raison)

    if "separer_sorties_longues_weekend" in regles:
        longues = _sorties_longues(seances)
        velo, cap = longues.get("velo"), longues.get("course")
        if velo and cap and velo["jour"] == cap["jour"]:
            jour = cap["jour"]
            autre = {"Samedi": "Dimanche", "Dimanche": "Samedi"}.get(jour)
            a_deplacer = None
            if autre and autre not in jours_bloques:
                a_deplacer = next(
                    (s for s in (cap, velo) if jour not in fixes.get(canoniser_discipline(s["discipline"]), [])), None
                )
            if a_deplacer:
                notes.append(
                    f"{a_deplacer['discipline']} (sortie longue) déplacée du {jour} au {autre} : "
                    "sorties longues vélo et course à pied séparées sur le week-end."
                )
                a_deplacer["jour"] = autre
            else:
                notes.append(
                    f"Sorties longues vélo et course à pied toutes deux le {jour} : "
                    "aucun autre jour du week-end disponible pour les séparer."
                )

    if "pas_intense_veille_sortie_longue" in regles:
        for cle, longue in _sorties_longues(seances).items():
            if ordre[longue["jour"]] == 0:
                continue
            veille = JOURS_SEMAINE_ORDRE[ordre[longue["jour"]] - 1]
            libelle = "vélo" if cle == "velo" else "course à pied"
            for s in du_jour(veille):
                adoucir(s, "Veille de sortie longue", f"veille de la sortie longue {libelle} du {longue['jour']}")

    for idx in range(1, len(JOURS_SEMAINE_ORDRE)):
        jour, veille = JOURS_SEMAINE_ORDRE[idx], JOURS_SEMAINE_ORDRE[idx - 1]
        dures_jour = [s for s in du_jour(jour) if id(s) in dures]
        dures_veille = [s for s in du_jour(veille) if id(s) in dures]
        if not dures_jour or not dures_veille:
            continue
        if any(id(s) in courses for s in dures_jour):
            for s in dures_veille:
                adoucir(s, "Deux jours intenses de suite", f"deux jours intenses de suite : course le {jour}")
        else:
            for s in dures_jour:
                adoucir(s, "Deux jours intenses de suite", f"deux jours intenses de suite : déjà intense le {veille}")

    phase = str(enveloppe.get("phase") or "").strip()
    maxi = MAX_SEANCES_DURES["legere" if _RE_PHASE_LEGERE.search(sans_accents(phase)) else "construction"]
    restantes = sorted((s for s in seances if id(s) in dures), key=lambda s: ordre[s["jour"]])
    nb_courses = sum(1 for s in restantes if id(s) in courses)
    raison = f"au plus {maxi} séances intenses de vélo ou de course à pied par semaine" + (
        f" en phase « {phase} »" if phase else ""
    )
    for s in [s for s in restantes if id(s) not in courses][max(0, maxi - nb_courses):]:
        adoucir(s, "Séances intenses de la semaine", raison)

    prevu = int(enveloppe.get("volume_min") or 0)
    if prevu <= 0:
        return
    deja = max(0, int(enveloppe.get("deja_realise_min") or 0))
    source = enveloppe.get("source") or "volume prévu"

    def endurance(s: dict[str, Any]) -> bool:
        return canoniser_discipline(s["discipline"]) in DISCIPLINES_VOLUME_ENDURANCE

    total = deja + sum(int(s["duree_min"] or 0) for s in seances if endurance(s))
    detail = (
        f"Volume d'endurance de la semaine : {_formater_duree_humaine(total)}"
        + (f" dont {_formater_duree_humaine(deja)} déjà réalisées" if deja else "")
        + f" pour {_formater_duree_humaine(prevu)} prévues ({source})"
    )
    limite = int(prevu * (1 + TOLERANCE_VOLUME_SEMAINE))
    if total > limite:
        a_retirer = -(-(total - limite) // 5) * 5
        candidates = sorted(
            (
                s for s in seances
                if endurance(s) and id(s) not in courses and id(s) not in dures and id(s) not in nat_dures
                and s["jour"] not in jours_proteges and int(s["duree_min"] or 0) > DUREE_MIN_SEANCE_RACCOURCIE
            ),
            key=lambda s: (-int(s["duree_min"]), ordre[s["jour"]]),
        )
        raccourcies = []
        for s in candidates:
            if a_retirer <= 0:
                break
            duree = int(s["duree_min"])
            # Séance de la bibliothèque : jamais sous la durée de son contenu, seule sa partie facile diminue
            plancher = max(DUREE_MIN_SEANCE_RACCOURCIE, int(s.get("_duree_mini") or 0))
            coupe = min(a_retirer, int(min(duree - plancher, duree * PART_MAX_RACCOURCIE)) // 5 * 5)
            if coupe <= 0:
                continue
            avant, apres = _formater_duree_humaine(duree), _formater_duree_humaine(duree - coupe)
            _raccourcir_seance(s, duree - coupe)
            s["consignes"] = (
                f"[Volume de la semaine] Séance raccourcie de {avant} à {apres} pour rester dans le volume prévu. "
                f"{s.get('consignes') or ''}"
            ).strip()
            raccourcies.append(f"{s['jour']} — {s['discipline']} de {avant} à {apres}")
            a_retirer -= coupe
        message = f"{detail}, au-delà des +10 % tolérés"
        if raccourcies:
            message += " — séance(s) raccourcie(s) : " + ", ".join(raccourcies)
        if a_retirer > 0:
            message += (
                f" — encore environ {_formater_duree_humaine(a_retirer)} de trop : les courses, les séances intenses "
                "et les séances courtes ne sont pas raccourcies"
            )
        notes.append(f"{message}.")
    elif enveloppe.get("allonger_sous") and total < prevu * (1 - ECART_ALLONGEMENT_VOLUME_BAS):
        candidates = sorted(
            (
                s for s in seances
                if endurance(s) and id(s) not in courses and id(s) not in dures and id(s) not in nat_dures
                and s["jour"] not in jours_proteges and int(s["duree_min"] or 0) > 0
            ),
            key=lambda s: (-int(s["duree_min"]), ordre[s["jour"]]),
        )
        allongees = _allonger_seances(candidates, prevu - total, enveloppe)
        apres = deja + sum(int(s["duree_min"] or 0) for s in seances if endurance(s))
        message = f"{detail}, plus de 5 % en dessous"
        if allongees:
            message += " — séance(s) allongée(s) : " + ", ".join(allongees)
        if apres < prevu * (1 - ECART_ALLONGEMENT_VOLUME_BAS):
            message += (
                f" — encore environ {_formater_duree_humaine(prevu - apres)} de moins : les courses, les séances "
                "intenses et les séances déjà allongées au maximum ne sont pas allongées davantage"
            )
        notes.append(f"{message}.")
    elif enveloppe.get("signaler_sous") and total < prevu * (1 - ECART_SIGNALEMENT_VOLUME_BAS):
        notes.append(f"{detail}, soit {round((1 - total / prevu) * 100)} % de moins.")


def enveloppe_volume_semaine(
    profil_entrainement: dict[str, Any],
    planning_macro: dict[str, Any] | None,
    lundi_semaine: date,
    deja_realise_min: int = 0,
) -> dict[str, Any]:
    """
    Enveloppe des contrôles de charge du garde-fou : volume d'endurance prévu (natation + vélo + course, en min) et
    phase. Source : la semaine du macro-planning actif qui contient ce lundi, avec son volume d'origine figé à
    l'import (le coach hebdo réécrit volume_total_min à chaque génération) ; sinon le volume cible du profil, sans
    signalement d'un programme plus léger (le volume cible est celui du pic de la préparation).
    """
    macro = planning_macro or {}
    semaine = macro.get("semaine_a_planifier") if macro.get("actif") else None
    lundi_iso = lundi_semaine.isoformat()
    if semaine and str(semaine.get("date_debut") or "")[:10] <= lundi_iso <= str(semaine.get("date_fin") or "")[:10]:
        volume = parse_int_tolerant(semaine.get("volume_endurance_initial_min"), 0) or max(
            0, parse_int_tolerant(semaine.get("volume_total_min"), 0) - parse_int_tolerant(semaine.get("min_muscu"), 0)
        )
        if volume > 0:
            return {
                "volume_min": volume,
                "phase": str(semaine.get("phase") or ""),
                "source": f"semaine {semaine.get('semaine_code')} du macro-planning",
                "signaler_sous": True,
                "deja_realise_min": deja_realise_min,
            }
    echeance = calculer_echeance_et_phase((profil_entrainement or {}).get("date_competition"), lundi_semaine)
    return {
        "volume_min": int(round(parse_float_tolerant((profil_entrainement or {}).get("volume_hebdo_cible_h"), 0.0) * 60)),
        "phase": echeance.get("phase_periodisation", ""),
        "source": "volume cible du profil",
        "signaler_sous": False,
        "deja_realise_min": deja_realise_min,
    }
