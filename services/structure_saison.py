"""
Structure de saison calculée par l'application : volume total visé (renfo compris) et nature de chaque semaine du
plan, sans appel Gemini. Elle est construite à rebours depuis la course principale :
- semaine de course et affûtage : 3 semaines pour un Ironman (-20 %, -35 %, puis -60 % la semaine de course, par
  rapport au pic), 2 semaines pour un 70.3 ou moins (-35 % puis -60 %) ;
- bloc de pic de 3 semaines juste avant l'affûtage, soit 4 à 5 semaines avant la course ;
- avant, cycles de 3 semaines de charge + 1 semaine allégée (-30 % de la semaine de charge qui la précède), alignés sur
  la course : les semaines allégées tombent aux mêmes dates quel que soit le jour de la génération. Seul le premier
  cycle tient compte des semaines de charge réelles enchaînées juste avant S01 ;
- montée depuis le repère de départ (dernière semaine de charge réelle), jamais plus de +8 % d'une semaine de charge à
  la suivante, selon le réglage du profil : « régulière » (même hausse à chaque semaine de charge pour atteindre le
  volume cible au début du pic) ou « au plus vite » (+8 % jusqu'au volume cible, tenu ensuite jusqu'au pic). Si le
  temps manque, le pic reste sous le volume cible plutôt que de forcer la hausse ;
- semaine d'un objectif intermédiaire « performance maximale » : allégée de 30 %, sans décaler le pic ni l'affûtage.
Sans date de course : le cycle de l'athlète se poursuit (semaine allégée après 3 semaines de charge) et la montée va
jusqu'à la dernière semaine de charge du plan.
"""
from datetime import date, timedelta
from typing import Any

from core.database import (
    MONTEE_RAPIDE,
    MONTEE_REGULIERE,
    _normaliser_montee_volume,
    _normaliser_objectifs_intermediaires,
    calculer_echeance_et_phase,
)
from core.utils import parse_float_tolerant, parse_int_tolerant, sans_accents
from services.coach_unifier import extraire_flags_profil

LIBELLES_MONTEE = {MONTEE_REGULIERE: "régulière", MONTEE_RAPIDE: "au plus vite"}
HAUSSE_MAX_SEMAINE_CHARGE_PCT = 8  # hausse maximale du volume d'une semaine de charge à la suivante
BAISSE_SEMAINE_ALLEGEE_PCT = 30  # semaine allégée : -30 % de la semaine de charge qui la précède
SEMAINES_PAR_CYCLE = 4  # 3 semaines de charge + 1 semaine allégée
NB_SEMAINES_PIC = 3  # semaines au volume du pic, juste avant l'affûtage
AFFUTAGE_IRONMAN = (0.80, 0.65, 0.40)  # part du volume du pic : S-2, S-1, semaine de course
AFFUTAGE_COURT = (0.65, 0.40)  # 70.3 ou moins : S-1, semaine de course
PART_APRES_COURSE = 0.50  # semaines après la course : transition
DUREE_RENFO_DEFAUT_MIN = 45  # séance de renfo comptée quand l'historique n'en montre aucune

LIBELLES_TYPE = {
    "charge": "semaine de charge",
    "pic": "pic de volume",
    "allegee": "semaine allégée",
    "affutage": "affûtage",
    "course": "semaine de course",
    "apres_course": "récupération après la course",
}
TYPES_CHARGE = {"charge", "pic"}
# Semaines marquées « Assimilation » dans l'Excel (la semaine de course a son propre marquage)
TYPES_RECUPERATION = {"allegee", "affutage", "apres_course"}


def est_format_ironman(format_epreuve: str | None) -> bool:
    """Ironman complet (affûtage de 3 semaines), reconnu comme pour la semaine de course du garde-fou."""
    texte = sans_accents(format_epreuve)
    return "ironman" in texte and "half" not in texte and "70.3" not in texte and "70,3" not in texte


def formater_duree(minutes: Any) -> str:
    m = max(0, int(minutes or 0))
    return f"{m // 60}h{m % 60:02d}" if m >= 60 else f"{m} min"


def _arrondi_5(minutes: float) -> int:
    return int(round(minutes / 5.0)) * 5


def _charges_enchainees(semaines_reelles: list[dict[str, Any]] | None) -> int:
    """Semaines de charge réelles enchaînées juste avant S01 (`semaines_reelles` : la plus récente d'abord)."""
    n = 0
    for semaine in semaines_reelles or []:
        if semaine.get("allegee"):
            break
        n += 1
    return n


def _types_semaines(
    total: int, idx_course: int | None, nb_affutage: int, semaines_reelles: list[dict[str, Any]] | None
) -> list[str]:
    """Nature de chaque semaine : construite à rebours depuis la course, sinon cycle de l'athlète poursuivi."""
    enchainees = _charges_enchainees(semaines_reelles)
    if idx_course is None:
        premiere = max(0, SEMAINES_PAR_CYCLE - 1 - enchainees)
        return [
            "allegee" if i >= premiere and (i - premiere) % SEMAINES_PAR_CYCLE == 0 else "charge" for i in range(total)
        ]
    debut_affutage = idx_course - nb_affutage + 1
    debut_pic = debut_affutage - NB_SEMAINES_PIC
    types = []
    for i in range(total):
        if i > idx_course:
            types.append("apres_course")
        elif i == idx_course:
            types.append("course")
        elif i >= debut_affutage:
            types.append("affutage")
        elif i >= debut_pic:
            types.append("pic")
        else:
            types.append("allegee" if (debut_pic - 1 - i) % SEMAINES_PAR_CYCLE == 0 else "charge")
    # Premier cycle selon les semaines de charge réelles enchaînées avant S01 : S01 allégée seulement si l'athlète en
    # sort d'au moins 2 (pas deux semaines allégées rapprochées), et avancée en S01 après 3 semaines de charge réelles
    # si la semaine allégée prévue est encore à 2 semaines ou plus (pas 5 ou 6 semaines de charge d'affilée)
    premiere = next((i for i, t in enumerate(types) if t == "allegee"), None)
    if premiere == 0 and enchainees < 2:
        types[0] = "charge"
    elif premiere is not None and premiere >= 2 and enchainees >= 3:
        types[0] = "allegee"
    return types


def _phase_semaine(type_semaine: str, lundi: date, date_course: date | None, objectif: str) -> str:
    """Phase affichée et lue par le garde-fou (phases légères : 2 séances intenses au plus)."""
    if type_semaine == "allegee":
        return "Assimilation" + (f" — objectif « {objectif} »" if objectif else "")
    if type_semaine == "pic":
        return "Spécifique — pic de volume"
    if type_semaine == "affutage":
        return "Affûtage (Taper)"
    if type_semaine == "course":
        return "Compétition — semaine de course"
    if type_semaine == "apres_course":
        return "Transition / Récupération post-objectif"
    phase = calculer_echeance_et_phase(date_course.isoformat() if date_course else None, lundi)["phase_periodisation"]
    # « Spécifique Compétition » marquerait la semaine comme semaine de course dans l'Excel
    return "Spécifique" if any(m in sans_accents(phase) for m in ("specifique", "affutage")) else phase


def construire_structure_saison(
    lundi_depart: date,
    nb_semaines: int,
    volume_depart_min: int,
    volume_cible_min: int,
    renfo_min: int = 0,
    mode_montee: str | None = MONTEE_REGULIERE,
    date_course: date | None = None,
    format_epreuve: str | None = "",
    semaines_reelles: list[dict[str, Any]] | None = None,
    objectifs_allegement: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """
    Structure des `nb_semaines` semaines du plan (S01 = `lundi_depart`) : type, phase, volume total visé renfo compris
    et sa part d'endurance (natation + vélo + course). `volume_depart_min` : volume total de la dernière semaine de
    charge réelle ; `volume_cible_min` : volume cible du profil, atteint au pic ; `renfo_min` : renfo hebdomadaire
    compté dans ces totaux ; `semaines_reelles` : dernières semaines complètes (la plus récente d'abord, clé
    « allegee ») ; `objectifs_allegement` : objectifs intermédiaires « performance maximale » (clés « date », « nom »).
    None sans volume de départ ou sans volume cible.
    """
    nb = max(1, int(nb_semaines))
    cible = max(0, int(volume_cible_min or 0))
    depart = min(max(0, int(volume_depart_min or 0)), cible)
    if depart <= 0 or cible <= 0:
        return None
    mode = _normaliser_montee_volume(mode_montee)
    idx_course = None
    if date_course is not None and date_course >= lundi_depart:
        idx_course = (date_course - lundi_depart).days // 7
    total = max(nb, idx_course + 1) if idx_course is not None else nb
    affutage = AFFUTAGE_IRONMAN if est_format_ironman(format_epreuve) else AFFUTAGE_COURT
    debut_affutage = idx_course - len(affutage) + 1 if idx_course is not None else total
    types = _types_semaines(total, idx_course, len(affutage), semaines_reelles)

    objectifs_semaine: dict[int, str] = {}
    for objectif in objectifs_allegement or []:
        try:
            jour = date.fromisoformat(str(objectif.get("date") or "")[:10])
        except ValueError:
            continue
        i = (jour - lundi_depart).days // 7
        if jour >= lundi_depart and i < total and types[i] in TYPES_CHARGE | {"allegee"}:
            types[i] = "allegee"
            objectifs_semaine[i] = str(objectif.get("nom") or "objectif intermédiaire")

    # Montée des semaines de charge
    hausse_max = 1 + HAUSSE_MAX_SEMAINE_CHARGE_PCT / 100
    charges = [i for i, t in enumerate(types) if t in TYPES_CHARGE]
    volumes = [0.0] * total
    if mode == MONTEE_RAPIDE:
        hausse = hausse_max
        for k, i in enumerate(charges):
            volumes[i] = min(cible, depart * hausse**k)
    else:
        i_pic = next((i for i in charges if types[i] == "pic"), charges[-1] if charges else None)
        k_pic = charges.index(i_pic) if i_pic is not None else 0
        hausse = min(hausse_max, (cible / depart) ** (1 / k_pic)) if k_pic > 0 else 1.0
        for k, i in enumerate(charges):
            volumes[i] = depart * hausse ** min(k, k_pic)
    volume_pic = max((volumes[i] for i in charges), default=float(depart))

    # Semaines allégées, affûtage, course et après-course
    precedente = float(depart)
    for i, t in enumerate(types):
        if t in TYPES_CHARGE:
            precedente = volumes[i]
        elif t == "allegee":
            volumes[i] = precedente * (1 - BAISSE_SEMAINE_ALLEGEE_PCT / 100)
        elif t in ("affutage", "course"):
            volumes[i] = volume_pic * affutage[i - debut_affutage]
        else:
            volumes[i] = volume_pic * PART_APRES_COURSE

    renfo = max(0, int(renfo_min or 0))
    semaines = []
    for i in range(nb):
        t = types[i]
        lundi = lundi_depart + timedelta(days=7 * i)
        total_min = _arrondi_5(volumes[i])
        renfo_semaine = 0 if t == "course" else min(renfo, total_min)
        semaines.append({
            "semaine": i + 1,
            "lundi": lundi.isoformat(),
            "type": t,
            "libelle": LIBELLES_TYPE[t],
            "phase": _phase_semaine(t, lundi, date_course, objectifs_semaine.get(i, "")),
            "is_recovery_week": t in TYPES_RECUPERATION,
            "volume_total_min": total_min,
            "renfo_min": renfo_semaine,
            "endurance_min": total_min - renfo_semaine,
            "objectif": objectifs_semaine.get(i, ""),
        })
    atteinte = next((i + 1 for i in charges if volumes[i] >= cible - 2.5), None)
    return {
        "mode_montee": mode,
        "volume_depart_min": depart,
        "volume_cible_min": cible,
        "volume_pic_min": _arrondi_5(volume_pic),
        "pic_sous_cible": volume_pic < cible - 2.5,
        "hausse_semaine_charge_pct": round((hausse - 1) * 100, 1),
        "semaine_volume_cible": atteinte,
        "renfo_min": renfo,
        "semaine_course": idx_course + 1 if idx_course is not None else None,
        "ironman": est_format_ironman(format_epreuve),
        "semaines": semaines,
    }


def renfo_hebdo_min(profil_entrainement: dict[str, Any], reference: dict[str, Any]) -> int:
    """
    Renfo compté dans le volume total : celui de la dernière semaine de charge réelle ; sans renfo enregistré,
    45 min par séance du quota fixe ; 0 si le quota fixe est nul.
    """
    flags = extraire_flags_profil(profil_entrainement)
    if not flags["q_renfo_auto"] and flags["nb_renfo"] == 0:
        return 0
    reel = max(0, parse_int_tolerant(reference.get("renfo_min"), 0))
    if reel > 0 or flags["q_renfo_auto"]:
        return reel
    return flags["nb_renfo"] * DUREE_RENFO_DEFAUT_MIN


def calculer_structure_saison(
    lundi_depart: date,
    nb_semaines: int,
    reference: dict[str, Any] | None,
    profil_entrainement: dict[str, Any],
    date_course: str | None = None,
) -> dict[str, Any] | None:
    """
    Structure de saison d'un macro-plan : départ = repère de la dernière semaine de charge réelle (natation + vélo +
    course visés en S01, plus le renfo), pic au volume cible du profil (renfo compris), montée choisie dans le profil,
    objectifs intermédiaires « performance maximale » allégés. None sans repère de départ ou sans volume cible.
    """
    if not reference:
        return None
    try:
        jour_course = date.fromisoformat(str(date_course)[:10]) if date_course else None
    except ValueError:
        jour_course = None
    renfo = renfo_hebdo_min(profil_entrainement, reference)
    principale = str(profil_entrainement.get("date_competition") or "")[:10]
    objectifs = [
        o
        for o in _normaliser_objectifs_intermediaires(profil_entrainement.get("objectifs_intermediaires"))
        if o["niveau"] >= 3 and o["date"] != principale
    ]
    return construire_structure_saison(
        lundi_depart,
        nb_semaines,
        volume_depart_min=parse_int_tolerant(reference.get("cible_s01_endurance_min"), 0) + renfo,
        volume_cible_min=int(round(parse_float_tolerant(profil_entrainement.get("volume_hebdo_cible_h"), 0.0) * 60)),
        renfo_min=renfo,
        mode_montee=profil_entrainement.get("montee_volume"),
        date_course=jour_course,
        format_epreuve=profil_entrainement.get("format_epreuve"),
        semaines_reelles=reference.get("semaines"),
        objectifs_allegement=objectifs,
    )


def _plages(numeros: list[int]) -> str:
    """[4, 8, 17, 18, 19] -> « S04, S08, S17-S19 »."""
    morceaux: list[str] = []
    debut = precedent = None
    for n in sorted(numeros) + [None]:
        if debut is not None and (n is None or n != precedent + 1):
            morceaux.append(f"S{debut:02d}" if debut == precedent else f"S{debut:02d}-S{precedent:02d}")
            debut = None
        if n is not None and debut is None:
            debut = n
        precedent = n
    return ", ".join(morceaux)


def resume_structure(structure: dict[str, Any]) -> dict[str, str]:
    """Textes courts de la structure : montée, pic, semaines allégées, affûtage et course (prompt, Excel)."""
    semaines = structure["semaines"]

    def numeros(*types: str) -> list[int]:
        return [s["semaine"] for s in semaines if s["type"] in types]

    hausse = f"{structure['hausse_semaine_charge_pct']:g}".replace(".", ",")
    pic = numeros("pic")
    premiere_charge = next((s for s in semaines if s["type"] in TYPES_CHARGE), None)
    depart = premiere_charge["volume_total_min"] if premiere_charge else _arrondi_5(structure["volume_depart_min"])
    if structure["volume_depart_min"] >= structure["volume_cible_min"]:
        progression = ", volume cible dès la première semaine de charge"
    elif structure["mode_montee"] == MONTEE_REGULIERE:
        progression = f", +{hausse} % par semaine de charge"
    else:
        progression = f", +{HAUSSE_MAX_SEMAINE_CHARGE_PCT} % par semaine de charge jusqu'au volume cible" + (
            f" (atteint en S{structure['semaine_volume_cible']:02d})" if structure["semaine_volume_cible"] else ""
        )
    montee = (
        f"montée {LIBELLES_MONTEE[structure['mode_montee']]} : {formater_duree(depart)} pour "
        f"la première semaine de charge, {formater_duree(structure['volume_pic_min'])} au pic"
        + (f" ({_plages(pic)})" if pic else "")
        + progression
    )
    if structure["pic_sous_cible"]:
        montee += (
            f" ; volume cible ({formater_duree(structure['volume_cible_min'])}) hors d'atteinte sans dépasser "
            f"+{HAUSSE_MAX_SEMAINE_CHARGE_PCT} % par semaine de charge"
        )
    reperes = []
    if numeros("allegee"):
        reperes.append(f"semaines allégées (-{BAISSE_SEMAINE_ALLEGEE_PCT} %) : {_plages(numeros('allegee'))}")
    if numeros("affutage"):
        reperes.append(f"affûtage : {_plages(numeros('affutage'))}")
    if numeros("course"):
        reperes.append(f"course : {_plages(numeros('course'))}")
    if numeros("apres_course"):
        reperes.append(f"récupération après la course : {_plages(numeros('apres_course'))}")
    return {"montee": montee, "reperes": " ; ".join(reperes)}


def volume_semaine_txt(semaine: dict[str, Any]) -> str:
    """« 10h45 au total, renfo compris (natation + vélo + course à pied ≈ 9h45, renfo ≈ 1h00) »."""
    if semaine["type"] == "course":
        return f"environ {formater_duree(semaine['volume_total_min'])} hors course, sans renfo"
    detail = f"natation + vélo + course à pied ≈ {formater_duree(semaine['endurance_min'])}"
    if semaine["renfo_min"]:
        detail += f", renfo ≈ {formater_duree(semaine['renfo_min'])}"
    return f"{formater_duree(semaine['volume_total_min'])} au total, renfo compris ({detail})"


def ligne_semaine(semaine: dict[str, Any]) -> str:
    """« S05 (lundi 2027-01-04) Développement (Build) — semaine de charge : 10h45 au total, renfo compris (...) »."""
    entete = f"S{semaine['semaine']:02d} (lundi {semaine['lundi']}) {semaine['phase']}"
    if semaine["type"] in ("charge", "allegee"):
        entete += f" — {semaine['libelle']}"
    return f"{entete} : {volume_semaine_txt(semaine)}"
