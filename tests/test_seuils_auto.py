"""
Seuils calculés automatiquement (services/seuils_auto.py) : allure seuil en course, FTP à vélo et CSS en natation, lus
dans les séances de la montre ; seuls les efforts prouvés durs comptent, une valeur sans preuve est gardée, une case
décochée laisse la valeur de l'athlète. Routes, migration d'une ancienne base. Données fabriquées, aucun réseau.
"""
import json
import sqlite3
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("seuils_auto")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

donnees_exemple.creer_base(avec_historique=False)

import routers.profile as r_profil  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repo_profils import get_profil_athlete  # noqa: E402
from services.seuils_auto import appliquer_seuils_auto, estimer_seuils_auto  # noqa: E402

verifier, egal = banc.verifier, banc.egal
AUJ = date.today()
N = 0


def ajouter(sport, il_y_a, minutes, laps=None, courbe=None, bpm_max=0):
    global N
    N += 1
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO activites (activity_id, date_act, sport, nom_seance, distance_km, duree_min, bpm_moy, bpm_max,"
            " laps_json, courbe_json) VALUES (?, ?, ?, ?, 0, ?, 0, ?, ?, ?)",
            (f"a{N}", f"{(AUJ - timedelta(days=il_y_a)).isoformat()} 08:00:00", sport, f"séance {N}", minutes, bpm_max,
             json.dumps(laps or []), json.dumps(courbe or [])))


def tours(*liste):
    """(km, allure « m:ss », FC) -> laps de la montre."""
    return [{"distance_km": km, "duree_min": km * (int(a.split(":")[0]) * 60 + int(a.split(":")[1])) / 60, "bpm_moy": fc}
            for km, a, fc in liste]


def courbe(segments, fc=None):
    """segments : (minutes, watts, FC) ; un point toutes les 30 s."""
    pts, t = [], 0.0
    for minutes, watts, bpm in segments:
        for _ in range(int(minutes * 2)):
            pts.append({"t": round(t, 2), "pwr": watts, "hr": bpm if fc is None else fc})
            t += 0.5
    return pts


def estimations():
    with get_connection() as conn:
        return estimer_seuils_auto(conn)


# ------------------------------------------------------------------------------------------------ sans séances
banc.titre("T1 - Sans séances : rien n'est calculé")
e = estimations()
egal("aucune valeur", [e[s]["valeur"] for s in ("course", "velo", "natation")], [None, None, None])
verifier(all(e[s]["motif"] for s in e), "chaque seuil dit pourquoi", e)

# FC max 190 (deux séances la confirment) : effort dur en course dès 167, à vélo dès 152
for jours in (60, 61):
    ajouter("running", jours, 30, courbe=courbe([(15, 0, 186), (1, 0, 190)]), bpm_max=190)

# --------------------------------------------------------------------------------------------------- course à pied
banc.titre("T2 - Course à pied")
ajouter("running", 10, 60, tours(*[(1.0, "5:40", 140)] * 10))  # footing : rien sur le seuil
egal("un footing ne donne pas de seuil", estimations()["course"]["valeur"], None)
ajouter("running", 5, 60, tours(*[(1.0, "3:50", 0)] * 12))  # rapide mais sans cardio : effort non prouvé
egal("une séance sans cardio ne compte pas", estimations()["course"]["valeur"], None)
ajouter("running", 3, 45, tours((2.0, "5:30", 140), *[(1.0, "4:20", 172)] * 4, (1.0, "5:50", 150)))
attendu = round(260 * (60 / (4 * 260 / 60)) ** 0.06)
e = estimations()["course"]
egal("tempo de 4 km à 4:20 et FC 172 : seuil par Riegel", e["valeur"], attendu)
verifier("4:20/km" in e["preuve"] and "FC jusqu'à 172" in e["preuve"], "la preuve est donnée", e)

# --------------------------------------------------------------------------------------------------------- vélo
banc.titre("T3 - Vélo")
ajouter("cycling", 8, 90, courbe=courbe([(10, 150, 0), (20, 300, 0), (10, 150, 0)]))  # puissance sans cardio
egal("puissance sans cardio : pas de FTP", estimations()["velo"]["valeur"], None)
ajouter("cycling", 4, 70, courbe=courbe([(15, 160, 125), (20, 250, 158), (15, 160, 135)]))
e = estimations()["velo"]
egal("20 min à 250 W et FC 158 : FTP = 95 %", e["valeur"], round(250 * 0.95))
ajouter("cycling", 2, 60, courbe=courbe([(15, 160, 125), (8, 310, 165), (20, 150, 130)]))
egal("8 min à 310 W plus probants : FTP = 90 %", estimations()["velo"]["valeur"], round(310 * 0.90))
ajouter("cycling", 1, 60, courbe=courbe([(10, 160, 120), (25, 260, 140), (10, 160, 120)]))
egal("effort trop facile pour la FC : ignoré", estimations()["velo"]["valeur"], round(310 * 0.90))

# ------------------------------------------------------------------------------------------------------ natation
banc.titre("T4 - Natation")
ajouter("lap_swimming", 9, 50, [{"distance_km": 0.4, "duree_min": 7.4}, {"distance_km": 0.2, "duree_min": 3.65}])
egal("400 m et 200 m à la même allure : pas un test", estimations()["natation"]["valeur"], None)
ajouter("lap_swimming", 7, 50, [{"distance_km": 0.4, "duree_min": 4.4}, {"distance_km": 0.2, "duree_min": 2.0}])
egal("distances impossibles (1:06/100 m) : séance écartée", estimations()["natation"]["valeur"], None)
ajouter("lap_swimming", 6, 50, [{"distance_km": 0.2, "duree_min": 4.0}, {"distance_km": 0.4, "duree_min": 400 / 60},
                                {"distance_km": 0.05, "duree_min": 1.5}, {"distance_km": 0.2, "duree_min": 190 / 60}])
e = estimations()["natation"]
egal("test 400 m en 6:40 et 200 m en 3:10 : CSS 1:45", (e["valeur"], e["texte"]), (105, "1:45/100 m"))

# ------------------------------------------------------------------------------------------------ cases « Auto »
banc.titre("T5 - Cases « Auto »")
SAISIE = {"poids_kg": 72, "ftp_velo_w": 200, "allure_seuil_cap": "5:30", "css_natation": "2:10", "plafond_z2_bpm": 148}


def enregistrer(**auto):
    return r_profil.mettre_a_jour_profil(r_profil.ProfilAthleteInput(**SAISIE, **auto))


rep = enregistrer()
egal("sans case cochée : les valeurs saisies restent", (rep["profil"]["ftp_velo_w"], rep["profil"]["allure_seuil_cap"],
     rep["profil"]["css_natation"]), (200, "5:30", "2:10"))
rep = enregistrer(seuil_cap_auto=True, ftp_auto=True)
p = rep["profil"]
egal("seuil CAP et FTP calculés, CSS saisie", (p["allure_seuil_cap_sec"], p["ftp_velo_w"], p["css_natation"]),
     (attendu, round(310 * 0.90), "2:10"))
egal("cases enregistrées", (p["seuil_cap_auto"], p["ftp_auto"], p["css_auto"]), (True, True, False))
egal("ce qui a changé est signalé", sorted(rep["seuils_auto"]["modifies"]), ["course", "velo"])
egal("zones recalculées avec le nouveau seuil", p["zones_calculees"]["zones_course_allure"] is not None, True)

with get_connection() as conn:
    conn.execute("DELETE FROM activites WHERE sport = 'cycling'")
    garde = appliquer_seuils_auto(conn)
    ftp = get_profil_athlete(conn)["ftp_velo_w"]
egal("plus de preuve : la FTP calculée est gardée", (ftp, garde["modifies"]), (round(310 * 0.90), {}))

rep = enregistrer(seuil_cap_auto=False, ftp_auto=True, css_auto=True)
egal("case décochée : l'athlète reprend la main", rep["profil"]["allure_seuil_cap"], "5:30")
egal("CSS calculée une fois cochée", rep["profil"]["css_natation"], "1:45")
egal("FTP sans preuve : la valeur du formulaire est gardée", rep["profil"]["ftp_velo_w"], 200)

banc.titre("T6 - Routes et ancienne base")
egal("GET /profil/seuils-auto", r_profil.lire_seuils_auto()["natation"]["valeur"], 105)
rep = r_profil.recalculer_z2_auto_endpoint()
verifier("seuils_auto" in rep and rep["profil"]["css_natation"] == "1:45", "le bouton Recalculer met aussi les seuils à jour")

ancienne = DOSSIER / "ancienne.db"
with sqlite3.connect(ancienne) as c:
    c.execute("CREATE TABLE profil_athlete (id INTEGER PRIMARY KEY CHECK (id = 1), poids_kg REAL DEFAULT 75.0, "
              "ftp_velo_w INTEGER DEFAULT 240, allure_seuil_cap_sec INTEGER DEFAULT 285, css_natation_sec INTEGER "
              "DEFAULT 105, plafond_z2_bpm INTEGER DEFAULT 149, date_maj TEXT)")
    c.execute("INSERT INTO profil_athlete (id) VALUES (1)")
import core.database as bdd  # noqa: E402

vraie, bdd.DB_PATH = bdd.DB_PATH, str(ancienne)
try:
    bdd.init_db()
finally:
    bdd.DB_PATH = vraie
c = sqlite3.connect(ancienne)
colonnes = {r[1] for r in c.execute("PRAGMA table_info(profil_athlete)")}
valeurs = c.execute("SELECT seuil_cap_auto, ftp_auto, css_auto FROM profil_athlete").fetchone()
c.close()
egal("ancienne base : colonnes ajoutées, cases décochées", ({"seuil_cap_auto", "ftp_auto", "css_auto"} <= colonnes, valeurs),
     (True, (0, 0, 0)))
verifier(config.DB_PATH != str(ancienne), "la base de test reste celle du banc")

banc.terminer()
