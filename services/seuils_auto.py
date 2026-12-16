"""
Seuils calculés automatiquement, comme le plafond Z2 : allure seuil en course à pied, FTP à vélo et CSS en natation,
d'après les séances de la montre des 12 dernières semaines. Chaque seuil a sa case « auto » dans « Seuils & Zones » :
décochée, l'athlète saisit sa valeur et l'application n'y touche plus.

Seuls comptent les efforts qui prouvent le niveau :
- course à pied : le meilleur effort continu (12 à 45 min de préférence, sinon 8 ou 3,5 min), ramené à une heure par la
  formule de Riegel, si la fréquence cardiaque a atteint 88 % de la FC max pendant l'effort ou juste après ;
- vélo : 95 % de la meilleure puissance sur 20 min, ou 90 % sur 8 min, avec une FC moyenne d'au moins 80 % de la FC max
  (une sortie sans cardio ne dit pas si l'effort était à fond) ;
- natation : la FC au poignet est peu fiable dans l'eau, il faut une séance de type test, avec un 400 m et un 200 m nagé
  plus vite : CSS = (temps du 400 m - temps du 200 m) / 2. Une séance aux distances impossibles est écartée.
Sans effort probant, la valeur enregistrée est gardée, et l'application dit pourquoi.
"""
import sqlite3
from datetime import date, datetime
from typing import Any

from core.database import sec_to_pace
from core.repo_profils import get_profil_athlete
from core.utils import parse_float_tolerant
from services.metrics_service import estimer_fc_max
from services.profil_performance import _jour, charger_seances

PART_FC_MAX_COURSE = 0.88
PART_FC_MAX_VELO = 0.80
NATATION_PLUS_RAPIDE_S_100M = 70  # plus rapide que 1:10/100 m : distance mal mesurée par la montre
ECART_200_400 = 0.97  # le 200 m d'un test est nagé au moins 3 % plus vite que le 400 m

# Colonne du profil, case « auto » et bornes acceptées par sport
SEUILS = {
    "course": ("allure_seuil_cap_sec", "seuil_cap_auto", 150, 540),
    "velo": ("ftp_velo_w", "ftp_auto", 50, 600),
    "natation": ("css_natation_sec", "css_auto", 60, 240),
}


def _course(seances: list[dict], fc_max: int) -> dict[str, Any]:
    plancher = PART_FC_MAX_COURSE * fc_max
    candidats: dict[float, list] = {12.0: [], 8.0: [], 3.5: []}
    for s in seances:
        tours = s["tours"]
        for i in range(len(tours)):
            km = minutes = 0.0
            for j in range(i, len(tours)):
                if tours[j]["km"] <= 0:
                    break
                km, minutes = km + tours[j]["km"], minutes + tours[j]["min"]
                if minutes > 45.0:
                    break
                mini = next((m for m in candidats if minutes >= m), None)
                # La FC monte avec retard : le tour qui suit l'effort compte aussi
                fc = max((t["bpm"] for t in tours[i:j + 2]), default=0.0)
                if mini is None or fc < plancher:
                    continue
                allure = minutes * 60.0 / km
                candidats[mini].append((allure * (60.0 / minutes) ** 0.06, minutes, allure, int(fc), s["date"]))
    for efforts in candidats.values():
        if efforts:
            seuil, minutes, allure, fc, jour = min(efforts)
            return {"valeur": int(round(seuil)), "texte": f"{sec_to_pace(seuil)}/km",
                    "preuve": f"{minutes:.0f} min à {sec_to_pace(allure)}/km le {_jour(jour)}, FC jusqu'à {fc}"}
    return {"valeur": None, "motif": f"aucun effort assez dur (FC à {int(plancher)} ou plus) sur 12 semaines"}


def _meilleure_fenetre(courbe: list[dict], minutes: float, fc_mini: float) -> tuple[float, float] | None:
    """(puissance, FC moyennes) de la meilleure fenêtre de `minutes` min dont la FC moyenne atteint `fc_mini`."""
    pts = [
        (parse_float_tolerant(p.get("t"), -1.0), parse_float_tolerant(p.get("pwr"), 0.0), parse_float_tolerant(p.get("hr"), 0.0))
        for p in courbe
    ]
    meilleure = None
    for i in range(len(pts) - 1):
        travail = battements = 0.0
        for j in range(i + 1, len(pts)):
            dt = pts[j][0] - pts[j - 1][0]
            if dt <= 0 or dt > 1.0:  # trou de plus d'une minute : la fenêtre s'arrête
                break
            travail, battements = travail + dt * pts[j][1], battements + dt * pts[j][2]
            duree = pts[j][0] - pts[i][0]
            if duree >= minutes:
                puissance, fc = travail / duree, battements / duree
                if fc >= fc_mini and (meilleure is None or puissance > meilleure[0]):
                    meilleure = (puissance, fc)
                break
    return meilleure


def _velo(seances: list[dict], fc_max: int) -> dict[str, Any]:
    plancher = PART_FC_MAX_VELO * fc_max
    avec_watts = [s for s in seances if sum(1 for p in s["courbe"] if parse_float_tolerant(p.get("pwr"), 0.0) > 0) >= 20]
    if not avec_watts:
        return {"valeur": None, "motif": "aucune sortie avec puissance (capteur ou home-trainer) sur 12 semaines"}
    estimations = []
    for s in avec_watts:
        for minutes, part in ((20.0, 0.95), (8.0, 0.90)):
            fenetre = _meilleure_fenetre(s["courbe"], minutes, plancher)
            if fenetre:
                puissance, fc = fenetre
                estimations.append((puissance * part, puissance, minutes, int(fc), s["date"]))
    if not estimations:
        return {"valeur": None, "motif": f"aucun effort de 8 ou 20 min avec puissance et cardio à {int(plancher)} ou plus"}
    ftp, puissance, minutes, fc, jour = max(estimations)
    return {"valeur": int(round(ftp)), "texte": f"{ftp:.0f} W",
            "preuve": f"{puissance:.0f} W sur {minutes:.0f} min le {_jour(jour)}, FC moyenne {fc}"}


def _natation(seances: list[dict]) -> dict[str, Any]:
    tests = []
    for s in seances:
        laps = [
            (km, minutes * 60.0)
            for lap in s["laps"]
            if (km := parse_float_tolerant(lap.get("distance_km"), 0.0)) > 0
            and (minutes := parse_float_tolerant(lap.get("duree_min"), 0.0)) > 0
        ]
        if not laps or min(sec / (km * 10) for km, sec in laps) < NATATION_PLUS_RAPIDE_S_100M:
            continue
        t400 = min((sec * 0.4 / km for km, sec in laps if 0.38 <= km <= 0.42), default=None)
        t200 = min((sec * 0.2 / km for km, sec in laps if 0.18 <= km <= 0.22), default=None)
        if t400 and t200 and t200 / 2 <= t400 / 4 * ECART_200_400:
            tests.append((s["date"], (t400 - t200) / 2, t400, t200))
    if not tests:
        return {"valeur": None,
                "motif": "aucune séance avec un 400 m et un 200 m nagé plus vite (test CSS) aux distances cohérentes"}
    jour, css, t400, t200 = max(tests)  # le test le plus récent
    return {"valeur": int(round(css)), "texte": f"{sec_to_pace(css)}/100 m",
            "preuve": f"400 m en {sec_to_pace(t400)} et 200 m en {sec_to_pace(t200)} le {_jour(jour)}"}


def estimer_seuils_auto(conn: sqlite3.Connection, aujourd_hui: date | None = None) -> dict[str, dict[str, Any]]:
    """Seuils que donneraient les séances : {sport: {"valeur", "texte", "preuve"} ou {"valeur": None, "motif"}}."""
    jour = aujourd_hui or date.today()
    profil = get_profil_athlete(conn)
    seances = charger_seances(conn, jour, int(profil["plafond_z2_bpm"]))
    fc_max = estimer_fc_max(conn, jour.isoformat())["fc_max_bpm"]
    resultat = {"course": _course(seances["course"], fc_max), "velo": _velo(seances["velo"], fc_max),
                "natation": _natation(seances["natation"])}
    for sport, (_, _, mini, maxi) in SEUILS.items():
        valeur = resultat[sport]["valeur"]
        if valeur is not None and not mini <= valeur <= maxi:
            resultat[sport] = {"valeur": None, "motif": f"valeur calculée hors limites ({valeur})"}
    return resultat


def lire_choix_auto(conn: sqlite3.Connection) -> dict[str, bool]:
    ligne = conn.execute("SELECT seuil_cap_auto, ftp_auto, css_auto FROM profil_athlete WHERE id = 1").fetchone()
    return {sport: bool(ligne and ligne[i]) for i, sport in enumerate(SEUILS)}


def appliquer_seuils_auto(conn: sqlite3.Connection, aujourd_hui: date | None = None) -> dict[str, Any]:
    """
    Met à jour les seuils dont le calcul automatique est coché. Renvoie {"estimations", "auto", "modifies"} ; un seuil
    sans effort probant garde sa valeur.
    """
    estimations = estimer_seuils_auto(conn, aujourd_hui)
    auto = lire_choix_auto(conn)
    modifies = {}
    for sport, (colonne, _, _, _) in SEUILS.items():
        valeur = estimations[sport]["valeur"]
        if not auto[sport] or valeur is None:
            continue
        ancienne = conn.execute(f"SELECT {colonne} FROM profil_athlete WHERE id = 1").fetchone()
        if ancienne is None or int(ancienne[0] or 0) != valeur:
            conn.execute(f"UPDATE profil_athlete SET {colonne} = ?, date_maj = ? WHERE id = 1",
                         (valeur, datetime.now().strftime("%Y-%m-%d %H:%M")))
            modifies[sport] = {"avant": int(ancienne[0] or 0) if ancienne else None, "apres": valeur}
    return {"estimations": estimations, "auto": auto, "modifies": modifies}
