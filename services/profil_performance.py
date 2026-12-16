"""
Forces et faiblesses de l'athlète, par sport et par qualité (vitesse, VMA, seuil, endurance...), lues dans les séances de
la montre des 12 dernières semaines, sans IA. Une qualité que la montre ne permet pas de juger (vélo sans capteur de
puissance, distances de piscine incohérentes) est dite « inconnue » au lieu d'être devinée. L'athlète peut imposer son
propre avis sur chaque qualité : il passe avant la mesure.

Les repères comparent l'athlète à lui-même (ex. ses 400 m par rapport à son allure seuil), jamais à d'autres.
"""
import json
import sqlite3
from datetime import date, timedelta
from statistics import median
from typing import Any

from core.database import _normaliser_objectifs_intermediaires, sec_to_pace
from core.repo_profils import get_profil_athlete
from core.utils import canoniser_discipline, parse_float_tolerant
from services.bibliotheque_seances import (
    QUALITES,
    SPORTS,
    evenement_intermediaire,
    evenement_principal,
    predire_allure_course,
    qualites_sport,
)
from services.metrics_service import calculer_decouplage_isole

FENETRE_JOURS = 84
NIVEAUX = ("fort", "moyen", "faible", "inconnu")
NIVEAUX_ATHLETE = ("fort", "moyen", "faible")
LIBELLES_NIVEAUX = {"fort": "point fort", "moyen": "correct", "faible": "à travailler", "inconnu": "non mesuré"}
ECART_SEUIL_SIGNALE = 0.03  # seuil estimé à plus de 3 % du seuil enregistré : signalé, jamais appliqué tout seul


def qualites_evaluees(sport: str) -> list[str]:
    """Qualités jugées pour un sport : celles d'un bloc, sauf l'allure de course (propre à l'épreuve)."""
    return [q for q in qualites_sport(sport) if q != "allure"]


# --------------------------------------------------------------------------------------------- avis de l'athlète
def lire_avis_athlete(conn: sqlite3.Connection) -> dict[str, str]:
    """Avis enregistrés : {"course.vma": "fort", ...}."""
    ligne = conn.execute("SELECT forces_faiblesses FROM profil_athlete WHERE id = 1").fetchone()
    try:
        avis = json.loads(ligne[0]) if ligne and ligne[0] else {}
    except (TypeError, ValueError):
        avis = {}
    return normaliser_avis(avis)


def normaliser_avis(avis: Any) -> dict[str, str]:
    valides = {f"{sport}.{q}" for sport in SPORTS for q in qualites_evaluees(sport)}
    return {k: v for k, v in (avis if isinstance(avis, dict) else {}).items() if k in valides and v in NIVEAUX_ATHLETE}


def enregistrer_avis_athlete(conn: sqlite3.Connection, avis: dict[str, str]) -> dict[str, str]:
    propres = normaliser_avis(avis)
    conn.execute("UPDATE profil_athlete SET forces_faiblesses = ? WHERE id = 1", (json.dumps(propres),))
    return propres


# ---------------------------------------------------------------------------------------------- lecture des tours
def _liste_json(texte: Any) -> list[dict]:
    try:
        valeur = json.loads(texte) if texte else []
    except (TypeError, ValueError):
        return []
    return [v for v in valeur if isinstance(v, dict)] if isinstance(valeur, list) else []


def _tours_course(laps: list[dict]) -> list[dict[str, float]]:
    """Tours de course lisibles, dans l'ordre ; un tour illisible devient une coupure (km = 0)."""
    tours = []
    for lap in laps:
        km, minutes = parse_float_tolerant(lap.get("distance_km"), 0.0), parse_float_tolerant(lap.get("duree_min"), 0.0)
        allure = minutes * 60.0 / km if km > 0 else 0.0
        valide = km >= 0.15 and 140 <= allure <= 540
        tours.append({"km": km if valide else 0.0, "min": minutes, "allure": allure,
                      "bpm": parse_float_tolerant(lap.get("bpm_moy"), 0.0)})
    return tours


def _meilleur_effort(tours: list[dict], mini: float, maxi: float) -> tuple[float, float, float] | None:
    """
    (allure seuil équivalente en s/km, minutes, allure) du meilleur effort continu de `mini` à `maxi` minutes fait de tours
    qui se suivent. L'allure tenable une heure est déduite par la formule de Riegel.
    """
    meilleur = None
    for i in range(len(tours)):
        km = minutes = 0.0
        for tour in tours[i:]:
            if tour["km"] <= 0:
                break
            km, minutes = km + tour["km"], minutes + tour["min"]
            if minutes > maxi:
                break
            if minutes >= mini:
                allure = minutes * 60.0 / km
                seuil = allure * (60.0 / minutes) ** 0.06
                if meilleur is None or seuil < meilleur[0]:
                    meilleur = (seuil, minutes, allure)
    return meilleur


def _meilleure_puissance(courbe: list[dict], minutes: float) -> float:
    """Meilleure puissance moyenne tenue `minutes` minutes, sans enjamber un trou de plus d'une minute."""
    pts = [(parse_float_tolerant(p.get("t"), -1.0), parse_float_tolerant(p.get("pwr"), 0.0)) for p in courbe]
    meilleure, debut = 0.0, 0
    cumul = [0.0]
    for i in range(1, len(pts)):
        cumul.append(cumul[-1] + max(0.0, pts[i][0] - pts[i - 1][0]) * pts[i][1])
    for fin in range(1, len(pts)):
        if pts[fin][0] - pts[fin - 1][0] > 1.0:
            debut = fin
        while debut < fin and pts[fin][0] - pts[debut + 1][0] >= minutes:
            debut += 1
        duree = pts[fin][0] - pts[debut][0]
        if duree >= minutes:
            meilleure = max(meilleure, (cumul[fin] - cumul[debut]) / duree)
    return meilleure


def _niveau(valeur: float, fort: float, faible: float) -> str:
    """Niveau d'une valeur où plus haut = meilleur si fort > faible, l'inverse sinon."""
    if fort > faible:
        return "fort" if valeur >= fort else ("faible" if valeur <= faible else "moyen")
    return "fort" if valeur <= fort else ("faible" if valeur >= faible else "moyen")


def _jour(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}"


# ---------------------------------------------------------------------------------------------- course à pied
def _evaluer_course(seances: list[dict], profil: dict[str, Any]) -> tuple[dict[str, tuple[str, str]], dict | None]:
    seuil_enregistre = float(profil.get("allure_seuil_cap_sec") or 300)
    plafond = float(profil.get("plafond_z2_bpm") or 149)
    if not seances:
        return {q: ("inconnu", "aucune séance de course sur 12 semaines") for q in qualites_evaluees("course")}, None

    seuil, estimation = seuil_enregistre, None
    for mini, confiance in ((12.0, "bonne"), (8.0, "moyenne"), (3.5, "faible")):
        efforts = [(m, s["date"]) for s in seances if (m := _meilleur_effort(s["tours"], mini, 45.0))]
        if efforts:
            (seuil_estime, minutes, allure), jour = min(efforts)
            # Un footing donne un « meilleur effort » lent : il ne dit rien du seuil
            if seuil_estime <= seuil_enregistre * 1.03:
                estimation = {
                    "allure_sec": int(round(seuil_estime)), "allure": sec_to_pace(seuil_estime), "confiance": confiance,
                    "preuve": f"{minutes:.0f} min à {sec_to_pace(allure)}/km le {_jour(jour)}",
                }
                seuil = min(seuil_estime, seuil_enregistre)
                break
    ref = f"pour un seuil à {sec_to_pace(seuil)}/km"

    def rapides(km_min: float, km_max: float, nb: int) -> float | None:
        allures = sorted(t["allure"] for s in seances for t in s["tours"] if km_min <= t["km"] <= km_max)[:nb]
        return median(allures) if len(allures) >= nb else None

    resultat: dict[str, tuple[str, str]] = {}
    courts = rapides(0.15, 0.30, 4)
    if courts:
        resultat["vitesse"] = (_niveau(seuil / courts, 1.40, 1.25), f"200 m vers {sec_to_pace(courts)}/km {ref}")
    ratio_vma = None
    for km_min, km_max, fort, faible, nom in ((0.35, 0.65, 1.27, 1.10, "400-600 m"), (0.65, 1.2, 1.16, 1.06, "800-1 000 m")):
        moyens = rapides(km_min, km_max, 3)
        if moyens and seuil / moyens > 1.02:
            ratio_vma = (seuil / moyens - faible) / (fort - faible)  # 0 = à travailler, 1 = point fort
            resultat["vma"] = (_niveau(seuil / moyens, fort, faible), f"{nom} vers {sec_to_pace(moyens)}/km {ref}")
            break
    if estimation:
        # Le seuil se juge face à la VMA : une VMA très au-dessus du seuil veut dire que le seuil est la limite
        if ratio_vma is not None and ratio_vma >= 1.0:
            resultat["seuil"] = ("faible", f"{estimation['preuve']} : loin derrière tes allures courtes")
        elif ratio_vma is not None and ratio_vma <= 0.0:
            resultat["seuil"] = ("fort", f"{estimation['preuve']} : proche de tes allures courtes")
        else:
            resultat["seuil"] = ("moyen", estimation["preuve"])

    faciles = [t["allure"] for s in seances for t in s["tours"] if t["km"] >= 0.9 and plafond - 12 <= t["bpm"] <= plafond + 1]
    longues = [s["decouplage"] for s in seances if s["minutes"] >= 70 and s["decouplage"] is not None]
    indices = []
    if len(faciles) >= 6:
        allure_z2 = median(faciles)
        indices.append((_niveau(allure_z2 / seuil, 1.17, 1.27), f"footing en haut de Z2 vers {sec_to_pace(allure_z2)}/km {ref}"))
    if len(longues) >= 2:
        derive = median(longues)
        indices.append((_niveau(derive, 4.0, 8.0), f"dérive cardiaque de {derive:.1f} %".replace(".", ",") + f" sur {len(longues)} sorties de plus de 1h10"))
    if indices:
        niveaux = [n for n, _ in indices]
        niveau = "faible" if "faible" in niveaux else ("fort" if all(n == "fort" for n in niveaux) else "moyen")
        resultat["endurance"] = (niveau, " ; ".join(p for _, p in indices))
    for q in qualites_evaluees("course"):
        defaut = "la montre ne la mesure pas" if q == "force" else "pas assez de séances de ce type pour la juger"
        resultat.setdefault(q, ("inconnu", defaut))
    return resultat, estimation


# ------------------------------------------------------------------------------------------------ vélo et natation
def _evaluer_velo(seances: list[dict], profil: dict[str, Any]) -> tuple[dict[str, tuple[str, str]], dict | None]:
    qualites = qualites_evaluees("velo")
    if not seances:
        return {q: ("inconnu", "aucune séance de vélo sur 12 semaines") for q in qualites}, None
    avec_watts = [
        s for s in seances
        if len(s["courbe"]) >= 20 and sum(1 for p in s["courbe"] if parse_float_tolerant(p.get("pwr"), 0.0) > 0) >= len(s["courbe"]) / 2
    ]
    if not avec_watts:
        return {q: ("inconnu", "aucune puissance enregistrée : capteur ou home-trainer connecté nécessaire") for q in qualites}, None
    ftp = float(profil.get("ftp_velo_w") or 200)
    p20, jour = max((_meilleure_puissance(s["courbe"], 20.0), s["date"]) for s in avec_watts)
    p4 = max(_meilleure_puissance(s["courbe"], 4.0) for s in avec_watts)
    estimation = None
    resultat: dict[str, tuple[str, str]] = {}
    if p20 * 0.95 >= ftp * 0.9:
        estimation = {"watts": int(round(p20 * 0.95)), "confiance": "moyenne", "preuve": f"{p20:.0f} W sur 20 min le {_jour(jour)}"}
        ratio = p4 / (p20 * 0.95)
        resultat["pma"] = (_niveau(ratio, 1.22, 1.10), f"{p4:.0f} W sur 4 min pour une FTP estimée à {p20 * 0.95:.0f} W")
        seuil = "faible" if ratio >= 1.30 else ("fort" if ratio <= 1.10 else "moyen")
        resultat["seuil"] = (seuil, estimation["preuve"])
    derives = [s["decouplage"] for s in avec_watts if s["minutes"] >= 120 and s["decouplage"] is not None]
    if len(derives) >= 2:
        d = median(derives)
        resultat["endurance"] = (_niveau(d, 4.0, 8.0), f"dérive cardiaque de {d:.1f} %".replace(".", ",") + f" sur {len(derives)} sorties de plus de 2 h")
    for q in qualites:
        resultat.setdefault(q, ("inconnu", "la montre ne la mesure pas" if q == "force" else "pas assez d'efforts mesurés"))
    return resultat, estimation


def _evaluer_natation(seances: list[dict], profil: dict[str, Any]) -> tuple[dict[str, tuple[str, str]], dict | None]:
    qualites = qualites_evaluees("natation")
    if not seances:
        return {q: ("inconnu", "aucune séance de natation sur 12 semaines") for q in qualites}, None
    css = float(profil.get("css_natation_sec") or 120)
    allures = [
        (minutes * 6.0 / km, km) for s in seances for lap in s["laps"]
        if (km := parse_float_tolerant(lap.get("distance_km"), 0.0)) >= 0.1
        and (minutes := parse_float_tolerant(lap.get("duree_min"), 0.0)) > 0
    ]
    impossibles = sum(1 for a, _ in allures if a < css * 0.82)
    if len(allures) < 6:
        return {q: ("inconnu", "pas assez de longueurs enregistrées") for q in qualites}, None
    if impossibles:
        motif = "distances de la montre incohérentes en piscine : un test 400 m + 200 m le dira"
        return {q: ("inconnu", motif) for q in qualites}, None
    courts = sorted(a for a, km in allures if km <= 0.2)[:5]
    longs = sorted(a for a, km in allures if km >= 0.4)[:3]
    resultat: dict[str, tuple[str, str]] = {}
    if len(courts) >= 5 and len(longs) >= 3:
        ecart = median(longs) - median(courts)
        texte = f"{sec_to_pace(median(courts))} aux 100 m sur les courts, {sec_to_pace(median(longs))} sur 400 m et plus"
        resultat["endurance"] = (_niveau(ecart, 5.0, 12.0), texte)
        resultat["vitesse"] = (_niveau(ecart, 12.0, 5.0), texte)
    for q in qualites:
        resultat.setdefault(q, ("inconnu", "la montre ne la mesure pas" if q in ("force", "technique") else "un test 400 m + 200 m le dira"))
    return resultat, None


# ------------------------------------------------------------------------------------------------- évaluation complète
def charger_seances(conn: sqlite3.Connection, jour: date, plafond_z2_bpm: int) -> dict[str, list[dict]]:
    """Séances de la montre des 12 semaines avant `jour`, par sport : tours, laps, courbe, dérive cardiaque."""
    seances: dict[str, list[dict]] = {sport: [] for sport in SPORTS}
    for date_act, sport, minutes, laps_json, courbe_json in conn.execute(
        "SELECT substr(date_act, 1, 10), sport, duree_min, laps_json, courbe_json FROM activites "
        "WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) <= ? ORDER BY date_act",
        ((jour - timedelta(days=FENETRE_JOURS)).isoformat(), jour.isoformat()),
    ).fetchall():
        discipline = canoniser_discipline(sport)
        if discipline not in seances:
            continue
        laps, courbe = _liste_json(laps_json), _liste_json(courbe_json)
        tours = _tours_course(laps) if discipline == "course" else []
        # La dérive cardiaque n'a de sens que sur un effort régulier : les fractionnés sont écartés
        allures = [t["allure"] for t in tours if t["km"] >= 0.9]
        rapides = sum(1 for t in tours if 0 < t["km"] < 0.9 and allures and t["allure"] < median(allures) * 0.9)
        regulier = discipline != "course" or (len(allures) >= 5 and rapides < 3)
        decouplage = calculer_decouplage_isole(courbe, sport, plafond_z2_bpm) if regulier else {}
        seances[discipline].append({
            "date": date_act, "minutes": float(minutes or 0.0), "laps": laps, "courbe": courbe, "tours": tours,
            "decouplage": decouplage.get("decouplage_isole_pct") if decouplage.get("disponible") else None,
        })
    return seances


def evaluer_athlete(conn: sqlite3.Connection, profil_entrainement: dict[str, Any] | None = None,
                    aujourd_hui: date | None = None) -> dict[str, Any]:
    """
    Forces et faiblesses par sport, seuils estimés par la montre et réalisme des chronos visés :
    {"sports": {sport: [{qualite, libelle, niveau, niveau_montre, source, preuve}]}, "estimations": {...}, "avis_chronos"}.
    """
    profil = get_profil_athlete(conn)
    avis = lire_avis_athlete(conn)
    jour = aujourd_hui or date.today()
    seances = charger_seances(conn, jour, int(profil["plafond_z2_bpm"]))

    sports, estimations = {}, {}
    for sport, evaluer in (("course", _evaluer_course), ("velo", _evaluer_velo), ("natation", _evaluer_natation)):
        mesures, estimation = evaluer(seances[sport], profil)
        if estimation:
            estimations[sport] = estimation
        sports[sport] = []
        for q in qualites_evaluees(sport):
            niveau, preuve = mesures[q]
            choisi = avis.get(f"{sport}.{q}")
            sports[sport].append({
                "qualite": q, "libelle": QUALITES[q], "niveau": choisi or niveau, "niveau_montre": niveau,
                "source": "athlete" if choisi else ("montre" if niveau != "inconnu" else "aucune"), "preuve": preuve,
            })
    if "course" in estimations:
        estimations["course"]["ecart_pct"] = round((estimations["course"]["allure_sec"] / profil["allure_seuil_cap_sec"] - 1) * 100, 1)
        estimations["course"]["a_verifier"] = abs(estimations["course"]["ecart_pct"]) >= ECART_SEUIL_SIGNALE * 100
    if "velo" in estimations:
        estimations["velo"]["ecart_pct"] = round((estimations["velo"]["watts"] / profil["ftp_velo_w"] - 1) * 100, 1)
        estimations["velo"]["a_verifier"] = abs(estimations["velo"]["ecart_pct"]) >= ECART_SEUIL_SIGNALE * 100
    return {
        "fenetre_jours": FENETRE_JOURS,
        "sports": sports,
        "estimations": estimations,
        "avis_chronos": _avis_chronos(profil_entrainement or {}, profil, estimations, jour),
    }


def _avis_chronos(profil_entrainement: dict[str, Any], profil: dict[str, Any], estimations: dict, jour: date) -> list[dict]:
    """Chronos de course à pied visés, comparés à ce que les données actuelles permettent d'attendre."""
    seuil = float(min(profil["allure_seuil_cap_sec"], (estimations.get("course") or {}).get("allure_sec") or 9999))
    evenements = [evenement_principal(profil_entrainement)] + [
        evenement_intermediaire(o)
        for o in _normaliser_objectifs_intermediaires(profil_entrainement.get("objectifs_intermediaires"))
        if o["date"] >= jour.isoformat()
    ]
    resultat = []
    for e in evenements:
        if e["genre"] != "course" or not e["km"] or not e["chrono_min"]:
            continue
        prevu = predire_allure_course(seuil, e["km"]) * e["km"] / 60.0
        ecart = round((prevu / e["chrono_min"] - 1) * 100)
        resultat.append({"nom": e["nom"], "vise_min": e["chrono_min"], "estime_min": round(prevu), "ecart_pct": ecart,
                         "realiste": ecart <= 4})
    return resultat


def niveaux_par_qualite(evaluation: dict[str, Any]) -> dict[tuple[str, str], str]:
    return {(sport, q["qualite"]): q["niveau"] for sport, liste in evaluation["sports"].items() for q in liste}


def formater_evaluation(evaluation: dict[str, Any], sports: list[str] | None = None) -> str:
    """Forces et faiblesses en clair pour les demandes faites à l'IA."""
    lignes = []
    for sport in sports or list(SPORTS):
        details = []
        for q in evaluation["sports"][sport]:
            origine = "avis de l'athlète" if q["source"] == "athlete" else q["preuve"]
            details.append(f"{q['libelle']} = {LIBELLES_NIVEAUX[q['niveau']]} ({origine})")
        if details and all(q["niveau"] == "inconnu" for q in evaluation["sports"][sport]):
            lignes.append(f"- {SPORTS[sport]} : non mesuré ({evaluation['sports'][sport][0]['preuve']})")
        else:
            lignes.append(f"- {SPORTS[sport]} : " + " ; ".join(details))
    for e in evaluation.get("avis_chronos") or []:
        if not e["realiste"]:
            lignes.append(
                f"- Chrono visé sur « {e['nom']} » : {e['vise_min']} min, alors que les données actuelles donnent environ "
                f"{e['estime_min']} min. Construis la préparation sur le niveau actuel."
            )
    return "\n".join(lignes)
