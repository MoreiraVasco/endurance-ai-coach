"""
Objectifs intermédiaires (courses pendant la préparation) : libellés et consignes par niveau, estimation de la
durée de course, section du prompt, séance posée le jour J et encadrement de la veille et du lendemain.
Règles : README, section « Objectifs intermédiaires ».
"""
import re
from datetime import date
from typing import Any

from core.database import JOURS_SEMAINE_ORDRE, NIVEAUX_OBJECTIF, SPORTS_OBJECTIF, _normaliser_objectifs_intermediaires
from core.formats_epreuve import est_triathlon_longue_distance, est_triathlon_mi_distance
from core.utils import canoniser_discipline, parse_float_tolerant, sans_accents
from services.regles_profil import QUOTAS_DISCIPLINES
from services.seances_outils import _formater_duree_humaine, _mettre_a_l_echelle_etapes


# --------------------------------------------------------------------------- objectifs intermédiaires
CONSIGNES_NIVEAU_OBJECTIF = {
    1: (
        "course d'entraînement, sans affûtage ni récupération spécifique : elle remplace une séance de sa "
        "discipline (idéalement la séance de qualité de la semaine) et le volume de la semaine reste celui "
        "de la prépa principale."
    ),
    2: (
        "mini-affûtage : aucune séance intense ni longue les 2 jours précédents, veille légère (une séance "
        "d'activation de 45 min au plus), lendemain en récupération active (une séance facile d'une heure "
        "au plus) ; le reste de la semaine suit la prépa principale."
    ),
    3: (
        "affûtage court : volume de la semaine réduit d'environ 30 %, dernière séance intense 3 à 4 jours "
        "avant, veille très légère (30 min au plus), repos complet le lendemain puis 2 à 3 jours faciles "
        "(davantage après une longue distance) ; signale l'impact sur la prépa principale."
    ),
}
_CONSIGNES_JOUR_J_OBJECTIF = {
    1: "Course d'entraînement : allure contrôlée, au ressenti, sans se mettre dans le rouge.",
    2: "Échauffement de 15 à 20 min avec quelques accélérations, départ prudent puis course à l'objectif.",
    3: "Échauffement complet, départ maîtrisé puis engagement total jusqu'à l'arrivée.",
}
# Libellés contrôlés (jamais le nom libre de la course) : la discipline canonique reste celle du sport
DISCIPLINE_SEANCE_OBJECTIF = {
    "course": "Course à pied — Objectif",
    "velo": "Vélo — Objectif",
    "natation": "Natation — Objectif",
    "triathlon": "Compétition — Objectif intermédiaire",
}
_RE_DISTANCE_OBJECTIF = re.compile(r"(\d[\d ]*(?:[.,]\d+)?)\s*(km|k|m)\b")
# Indices d'une séance intense (texte sans accents) : à adoucir la veille ou le lendemain d'un objectif
_RE_SEANCE_INTENSE = re.compile(
    r"\bz(?:one)?\s?[3-5]\b|seuil|vma|fraction|interval|tempo|\bpma\b|sprint|allure (?:specifique|objectif|course)"
    r"|\d+\s*[x×]\s*\d"
)


def libelle_objectif_intermediaire(objectif: dict[str, Any]) -> str:
    """« 10 km de Paris (Course à pied, 10 km, objectif « 40 min ») — niveau 2 « Bien performer » »."""
    details = [SPORTS_OBJECTIF.get(objectif["sport"], objectif["sport"])]
    if objectif.get("distance"):
        details.append(objectif["distance"])
    if objectif.get("objectif"):
        details.append(f"objectif « {objectif['objectif']} »")
    niveau = objectif["niveau"]
    return f"{objectif['nom']} ({', '.join(details)}) — niveau {niveau} « {NIVEAUX_OBJECTIF[niveau]} »"


def _chrono_objectif_min(texte: str | None) -> int:
    """Chrono visé lu dans un texte libre (« 1h45 », « sub 3h », « 1:45:00 », « 39:30 », « sous 40 min ») ; 0 si absent."""
    t = sans_accents(texte)
    m = re.search(r"(\d{1,2})\s*h\s*(\d{1,2})?", t)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2) or 0)
    m = re.search(r"(\d{1,2}):(\d{2}):(\d{2})", t)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.search(r"(\d{1,3}):(\d{2})", t)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d{1,3})\s*(?:min|mn|')", t)
    return int(m.group(1)) if m else 0


def _distance_objectif_km(objectif: dict[str, Any]) -> float:
    """Distance lue dans le champ libre « distance » (« 10 km », « 10k », « 1 500 m », « semi », « marathon »)."""
    t = sans_accents(objectif.get("distance"))
    m = _RE_DISTANCE_OBJECTIF.search(t)
    if m:
        valeur = parse_float_tolerant(m.group(1).replace(" ", ""), 0.0)
        return round(valeur / 1000.0, 2) if m.group(2) == "m" else valeur
    if objectif.get("sport") == "course":
        if "semi" in t:
            return 21.1
        if "marathon" in t:
            return 42.2
    return 0.0


def _format_triathlon_objectif(objectif: dict[str, Any]) -> tuple[int, float]:
    """Durée (min) et distance totale (km) typiques d'un triathlon d'après son format (XS, S, M, mi-distance, longue distance)."""
    t = sans_accents(f"{objectif.get('distance')} {objectif.get('nom')}")
    mots = set(re.split(r"[\s/(),]+", t))
    if est_triathlon_mi_distance(t) or "l" in mots:
        return 330, 113.0
    if est_triathlon_longue_distance(t):
        return 720, 226.0
    if any(k in t for k in ("olymp", "51,5", "51.5")) or mots & {"m", "cd"}:
        return 150, 51.5
    if "xs" in mots or "decouverte" in t:
        return 50, 12.9
    if "sprint" in t or "s" in mots:
        return 80, 25.75
    return 120, 0.0


def estimer_duree_objectif(objectif: dict[str, Any], profil_athlete: dict[str, Any] | None = None) -> tuple[int, float]:
    """Durée (min, arrondie à 5) et distance (km) d'une course objectif : chrono visé, sinon seuils de l'athlète."""
    pa = profil_athlete or {}
    sport = objectif.get("sport")
    if sport == "triathlon":
        duree, km = _format_triathlon_objectif(objectif)
    else:
        km = _distance_objectif_km(objectif)
        if sport == "course":
            allure_sec = parse_float_tolerant(pa.get("allure_seuil_cap_sec"), 0.0) or 300.0
            texte = sans_accents(f"{objectif.get('distance')} {objectif.get('nom')}")
            if "trail" in texte or km > 42.2:
                facteur = 1.5
            elif km <= 10:
                facteur = 1.03
            elif km <= 21.1:
                facteur = 1.08
            else:
                facteur = 1.15
            duree = km * allure_sec * facteur / 60.0 if km else 60
        elif sport == "velo":
            duree = km / 28.0 * 60.0 if km else 150
        else:
            css_sec = parse_float_tolerant(pa.get("css_natation_sec"), 0.0) or 120.0
            duree = km * 10.0 * css_sec * 1.05 / 60.0 if km else 45
    chrono = _chrono_objectif_min(objectif.get("objectif"))
    if chrono:
        duree = chrono
    return max(10, int(round(duree / 5.0)) * 5), round(km, 2)


def formater_objectifs_intermediaires(profil_entrainement: dict[str, Any], date_ref: date | None = None) -> str:
    """Section du cadre unifié : objectifs intermédiaires à venir (ou courus depuis moins de 14 jours) et règles par niveau."""
    ref = date_ref or date.today()
    date_principale = (profil_entrainement.get("date_competition") or "").strip()[:10]
    objectifs = [
        o
        for o in _normaliser_objectifs_intermediaires(profil_entrainement.get("objectifs_intermediaires"))
        if o["date"] != date_principale and (date.fromisoformat(o["date"]) - ref).days >= -14
    ]
    if not objectifs:
        return ""
    lignes = ["5. OBJECTIFS INTERMÉDIAIRES PENDANT LA PRÉPARATION (la compétition principale reste prioritaire) :"]
    for o in objectifs:
        ecart = (date.fromisoformat(o["date"]) - ref).days
        quand = f"J-{ecart}" if ecart >= 0 else f"courue il y a {-ecart} jour(s)"
        lignes.append(f"   - {o['date']} ({quand}) : {libelle_objectif_intermediaire(o)}")
    lignes.append("   Règles selon le niveau d'envie de performer :")
    for niveau in sorted({o["niveau"] for o in objectifs}):
        lignes.append(f"   - Niveau {niveau} « {NIVEAUX_OBJECTIF[niveau]} » : {CONSIGNES_NIVEAU_OBJECTIF[niveau]}")
    lignes.append(
        "   - Le jour J, la course est posée automatiquement à sa date (veille et lendemain encadrés selon le niveau) "
        "et compte comme une séance de sa discipline dans les quotas. Ne décale jamais l'affûtage ni le pic de forme "
        "de la compétition principale pour ces objectifs."
    )
    return "\n".join(lignes)


def _jour_semaine_ou_none(index: int) -> str | None:
    return JOURS_SEMAINE_ORDRE[index] if 0 <= index <= 6 else None


def _objectifs_intermediaires_semaine(
    profil_entrainement: dict[str, Any],
    lundi_semaine: date | None,
    a_eviter: set[str],
    exclus: set[str],
    notes: list[str],
    motif_eviction: str,
) -> list[dict[str, Any]]:
    """
    Objectifs intermédiaires dont le jour J, la veille ou le lendemain tombe dans la semaine.
    Une course d'une discipline à éviter (ex. blessure déclarée) n'est pas programmée.
    """
    if not lundi_semaine:
        return []
    date_principale = (profil_entrainement.get("date_competition") or "").strip()[:10]
    resultat: list[dict[str, Any]] = []
    for o in _normaliser_objectifs_intermediaires(profil_entrainement.get("objectifs_intermediaires")):
        if o["date"] == date_principale:
            continue
        ecart = (date.fromisoformat(o["date"]) - lundi_semaine).days
        if ecart < -1 or ecart > 7:
            continue
        jour = _jour_semaine_ou_none(ecart)
        sport_canon = o["sport"] if o["sport"] in QUOTAS_DISCIPLINES else None
        if ({sport_canon} if sport_canon else {"natation", "velo", "course"}) & a_eviter:
            if jour and jour not in exclus:
                notes.append(f"Objectif « {o['nom']} » du {jour} non programmé : {motif_eviction}.")
            continue
        # Séance du coach reconnue comme la course (fusionnée si elle la mentionne) ; séances en conflit le jour J
        canons_base = {sport_canon, "competition", "autre"} if sport_canon else {"competition", "autre", "brick"}
        resultat.append({
            **o,
            "jour": jour,
            "veille": _jour_semaine_ou_none(ecart - 1),
            "lendemain": _jour_semaine_ou_none(ecart + 1),
            "sport_canon": sport_canon,
            "exclusif": o["niveau"] >= 2 or sport_canon is None,
            "canons_base": canons_base,
            "canons_conflit": canons_base | ({"brick"} if sport_canon in ("velo", "course") else set()),
            "base": None,
        })
    return resultat


def _seance_objectif_intermediaire(objectif: dict[str, Any], profil_athlete: dict[str, Any]) -> dict[str, Any]:
    """Séance de course du jour J ; les consignes, la nutrition et les étapes proposées par le coach sont conservées."""
    base = objectif.get("base") or {}
    duree, km = estimer_duree_objectif(objectif, profil_athlete)
    niveau = objectif["niveau"]
    sport_txt = SPORTS_OBJECTIF.get(objectif["sport"], objectif["sport"])
    precisions_coach = str(base.get("consignes") or base.get("contenu") or "").strip()
    entete = (
        f"JOUR J — {objectif['nom']} ({', '.join(x for x in (sport_txt, objectif['distance']) if x)}), "
        f"objectif intermédiaire de niveau {niveau} « {NIVEAUX_OBJECTIF[niveau]} »."
    )
    return {
        "jour": objectif["jour"],
        "discipline": DISCIPLINE_SEANCE_OBJECTIF[objectif["sport"]],
        "duree_min": duree,
        "distance_km": km,
        "distance_cible": objectif["distance"] or (f"{km:g} km" if km else "-"),
        "volume": f"{objectif['distance']} (~{_formater_duree_humaine(duree)})"
        if objectif["distance"]
        else f"~{_formater_duree_humaine(duree)}",
        "intensite": f"Compétition — {NIVEAUX_OBJECTIF[niveau]}",
        "cible_cardio_allure": objectif["objectif"]
        or str(base.get("cible_cardio_allure") or "").strip()
        or ("Au ressenti" if niveau == 1 else "Allure course"),
        "consignes": " ".join(x for x in (entete, _CONSIGNES_JOUR_J_OBJECTIF[niveau], precisions_coach) if x),
        "nutrition": str(base.get("nutrition") or base.get("nutrition_consigne") or "").strip()
        or "Repas digeste 3 h avant, hydratation régulière ; glucides en course si l'effort dépasse 1 h.",
        "justification_ecart_excel": f"Objectif intermédiaire du profil (niveau {niveau} « {NIVEAUX_OBJECTIF[niveau]} »).",
        "etapes_garmin": base.get("etapes_garmin") if isinstance(base.get("etapes_garmin"), list) else [],
    }


def _encadrer_veille_lendemain(
    seances: list[dict[str, Any]],
    regles: dict[str, dict[str, Any]],
    notes: list[str],
    cibles_faciles: dict[str, dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """
    Veille et lendemain d'un objectif : `regles[jour]` = {"type": "veille" | "lendemain", "max": durée max
    (0 = repos complet), "motif", "sport", "intensite", "consigne"}. Une seule séance est gardée (de préférence
    du sport de la course, sinon la plus courte), plafonnée et facile. Une séance d'endurance raccourcie ou
    intense décrivait une autre séance : ses consignes sont remplacées, et si elle était intense, sa cible
    (`cibles_faciles[type][discipline]`) et ses étapes Garmin aussi. Un renforcement garde ses exercices, en léger.
    """
    par_jour: dict[str, list[dict[str, Any]]] = {}
    for s in seances:
        par_jour.setdefault(s["jour"], []).append(s)
    resultat: list[dict[str, Any]] = []
    for jour, liste in par_jour.items():
        regle = regles.get(jour)
        if not regle:
            resultat.extend(liste)
            continue
        if regle["max"] <= 0:
            for s in liste:
                notes.append(f"{s['discipline']} du {jour} retirée : {regle['motif']} (repos complet).")
            continue
        garde = min(
            liste,
            key=lambda s: (canoniser_discipline(s["discipline"]) != regle["sport"], int(s["duree_min"] or 0)),
        )
        for s in liste:
            if s is not garde:
                notes.append(f"{s['discipline']} du {jour} retirée : {regle['motif']} (une seule séance courte).")
        garde = dict(garde)
        canon = canoniser_discipline(garde["discipline"])
        renfo = canon == "renfo"
        duree = int(garde["duree_min"] or 0)
        raccourcie = duree > regle["max"]
        intense = not renfo and bool(_RE_SEANCE_INTENSE.search(sans_accents(
            f"{garde.get('intensite') or ''} {garde.get('cible_cardio_allure') or ''} {garde.get('consignes') or ''}"
        )))
        if raccourcie:
            ratio = regle["max"] / duree
            notes.append(
                f"{jour} — {garde['discipline']} ramenée de {_formater_duree_humaine(duree)} à "
                f"{_formater_duree_humaine(regle['max'])} ({regle['motif']})."
            )
            garde["duree_min"] = regle["max"]
            garde["distance_km"] = round(float(garde.get("distance_km") or 0.0) * ratio, 2)
            if garde["distance_km"] > 0:
                if canon == "natation":
                    metres = int(round(garde["distance_km"] * 10.0)) * 100
                    garde["distance_cible"] = f"{metres:,}".replace(",", " ") + " m"
                else:
                    garde["distance_cible"] = f"{garde['distance_km']:g} km"
            garde["volume"] = f"{_formater_duree_humaine(regle['max'])} (allégée)"
            garde["etapes_garmin"] = _mettre_a_l_echelle_etapes(garde.get("etapes_garmin") or [], ratio)
        elif intense:
            notes.append(f"{jour} — {garde['discipline']} rendue facile ({regle['motif']}).")
        motif = f"[{regle['motif'][0].upper()}{regle['motif'][1:]}]"
        if renfo:
            garde["intensite"] = "Léger — mobilité et gainage"
            garde["consignes"] = (
                f"{motif} Renforcement léger : mobilité et gainage, sans charge lourde. {garde.get('consignes') or ''}"
            ).strip()
        else:
            garde["intensite"] = regle["intensite"]
            garde["consignes"] = (
                f"{motif} {regle['consigne']}"
                if raccourcie or intense
                else f"{motif} {regle['consigne']} {garde.get('consignes') or ''}".strip()
            )
        if intense:
            cibles = (cibles_faciles or {}).get(regle.get("type") or "", {})
            garde["cible_cardio_allure"] = cibles.get(canon) or cibles.get("autre") or ""
            etape = {"type_etape": "corps", "description": regle["consigne"], "cible_type": "aucune",
                     "distance_m": None, "duree_sec": int(garde["duree_min"]) * 60}
            if canon == "natation" and float(garde.get("distance_km") or 0.0) > 0:
                etape.update(distance_m=int(round(float(garde["distance_km"]) * 10.0)) * 100, duree_sec=None)
            garde["etapes_garmin"] = [etape]
        resultat.append(garde)
    return resultat
