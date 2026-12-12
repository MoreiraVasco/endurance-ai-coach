"""
Moment de la journée (matin, midi, soir) des jours fixes du profil : migration, API, garde-fous communs des coachs,
prompt, plan hebdo reporté dans le macro-planning, trame et réimport Excel. Aucun appel réseau.
"""
import io
import json
import sqlite3
from datetime import date

import banc

DOSSIER = banc.preparer("moments_journee")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

import openpyxl  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as appli  # noqa: E402
import core.database as bdd  # noqa: E402
from core.repo_profils import get_profil_entrainement_par_id  # noqa: E402
from core.repositories import sauvegarder_rapport_coach  # noqa: E402
from core.utils import lundi_semaine_cible  # noqa: E402
from services.coach_unifier import formater_cadre_profil_unifie, synchroniser_plan_hebdo_vers_macro  # noqa: E402
from services.excel_service import charger_planning_excel, importer_fichier_excel  # noqa: E402
from services.excel_trame import generer_classeur_excel_profil  # noqa: E402
from services.garde_fous import normaliser_et_valider_seances_semaine  # noqa: E402
from services.moments_journee import completer_moments_journee, normaliser_moment_seance  # noqa: E402
from services.prompts import COACH_BASE_SYSTEM_PROMPT, nettoyer_et_valider_json  # noqa: E402

egal = banc.egal


def verifier(nom, condition, detail=""):
    banc.verifier(condition, nom, detail)


# ------------------------------------------------------------------ migration d'une base sans les colonnes
ancienne = DOSSIER / "ancienne.db"
with sqlite3.connect(config.DB_PATH) as src, sqlite3.connect(ancienne) as dst:
    src.backup(dst)
c = sqlite3.connect(ancienne)
c.execute("ALTER TABLE profils_entrainement DROP COLUMN moments_fixes")
c.execute("ALTER TABLE planning_macro_seances DROP COLUMN moment")
c.commit()
c.close()
vraie, bdd.DB_PATH = bdd.DB_PATH, str(ancienne)
try:
    bdd.init_db()
finally:
    bdd.DB_PATH = vraie
c = sqlite3.connect(ancienne)
egal("migration : profils existants sans moment",
     {r[0] for r in c.execute("SELECT moments_fixes FROM profils_entrainement")}, {"{}"})
verifier("migration : colonne moment des séances du macro-planning",
         "moment" in {r[1] for r in c.execute("PRAGMA table_info(planning_macro_seances)")})
c.close()

# ------------------------------------------------------------------ API
JOURS = {"natation": ["Lundi", "Jeudi"], "course": ["Lundi"], "velo": ["Samedi"]}
MOMENTS = {"natation": {"Lundi": "soir", "Jeudi": "midi"}, "course": {"Lundi": "matin"}}
with TestClient(appli.app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
    actif = client.get("/api/profils").json()["profil_actif"]
    pid = actif["id"]
    corps = {k: v for k, v in actif.items() if k not in ("id", "est_actif", "echeance", "moments_fixes")}
    corps.update(jours_fixes=JOURS, jours_repos=["Vendredi"])
    url = f"/api/profils/{pid}"

    r = client.put(url, json={**corps, "moments_fixes": MOMENTS})
    egal("API : moments enregistrés", r.json().get("profil", {}).get("moments_fixes"), MOMENTS)
    r = client.put(url, json=corps)
    egal("API : champ absent (ancien client), moments conservés", r.json()["profil"]["moments_fixes"], MOMENTS)
    r = client.put(url, json={**corps, "jours_fixes": {**JOURS, "natation": ["Jeudi"]}})
    egal("API : jour fixe retiré, son moment disparaît", r.json()["profil"]["moments_fixes"],
         {"natation": {"Jeudi": "midi"}, "course": {"Lundi": "matin"}})
    r = client.put(url, json={**corps, "moments_fixes": {"natation": {"Mardi": "soir"}}})
    egal("API : moment d'un jour non fixe ignoré", r.json()["profil"]["moments_fixes"], {})
    r = client.put(url, json={**corps, "moments_fixes": {"natation": {"Lundi": "minuit"}}})
    egal("API : moment inconnu refusé", r.status_code, 422)
    r = client.post("/api/profils", json={**corps, "nom_profil": "Copie", "moments_fixes": MOMENTS, "activer": False})
    egal("API : création avec moments", r.json()["profil"]["moments_fixes"], MOMENTS)
    r = client.put(url, json={**corps, "moments_fixes": MOMENTS})
    egal("API : moments remis", r.status_code, 200)

with bdd.get_connection() as conn:
    PROFIL = get_profil_entrainement_par_id(conn, pid)
LIBRE = {**PROFIL, "date_competition": "", "objectifs_intermediaires": [], "regles_agencement": [],
         **{f"quotas_ia_auto_{d}": True for d in ("natation", "velo", "course", "renfo")}}
ATHLETE = {"plafond_z2_bpm": 150, "zones_calculees": {}}
LUNDI = date(2026, 12, 14)


def s(jour, disc, duree=45):
    return {"jour": jour, "discipline": disc, "duree_min": duree, "intensite": "Z2", "consignes": disc}


def essai(seances, profil=LIBRE):
    res = normaliser_et_valider_seances_semaine(seances, profil, ATHLETE, lundi_semaine=LUNDI)
    return [(x["jour"], x["discipline"], x["moment"]) for x in res if x["discipline"] != "Repos"], res


# ------------------------------------------------------------------ garde-fous
res, complet = essai([s("Lundi", "Natation"), s("Lundi", "Renforcement"), s("Lundi", "Course à pied"),
                      s("Jeudi", "Natation"), s("Samedi", "Vélo")])
egal("garde-fou : moments posés, journée triée du matin au soir", res, [
    ("Lundi", "Course à pied", "matin"), ("Lundi", "Renforcement", "midi"), ("Lundi", "Natation", "soir"),
    ("Jeudi", "Natation", "midi"), ("Samedi", "Vélo", "")])
verifier("garde-fou : chaque ligne a un moment, repos compris", all("moment" in x for x in complet))
res, _ = essai([s("Mardi", "Course à pied")])
egal("garde-fou : séance ramenée sur le jour fixe, avec son moment", res, [("Lundi", "Course à pied", "matin")])
res, _ = essai([s("Lundi", "Natation"), s("Lundi", "Course à pied")], {**LIBRE, "moments_fixes": {}})
egal("garde-fou : deux séances sans indication, matin et soir dans l'ordre du coach", res,
     [("Lundi", "Natation", "matin"), ("Lundi", "Course à pied", "soir")])
course = {"nom": "10 km", "date": LUNDI.isoformat(), "sport": "course", "distance": "10 km", "niveau": 1, "objectif": ""}
res, _ = essai([s("Samedi", "Vélo")], {**LIBRE, "objectifs_intermediaires": [course]})
egal("garde-fou : une course objectif ne prend pas le moment du profil", [x[2] for x in res if x[0] == "Lundi"], [""])

# ------------------------------------------------------------------ plusieurs séances le même jour
SANS = {**LIBRE, "moments_fixes": {}, "jours_fixes": {}}


def p(jour, disc, moment, consignes=""):
    return {**s(jour, disc), "moment": moment, "consignes": consignes or disc}


def moments(seances, profil=SANS, jour="Mardi"):
    return [(x[1], x[2]) for x in essai(seances, profil)[0] if x[0] == jour]


SUITE = "matin (à la suite)"
egal("coach : vélo le matin, course à la suite", moments([p("Mardi", "Vélo", "matin"), p("Mardi", "Course à pied", "a_la_suite")]),
     [("Vélo", "matin"), ("Course à pied", SUITE)])
egal("coach : soir puis midi, rangés dans l'ordre", moments([p("Mardi", "Vélo", "soir"), p("Mardi", "Natation", "midi")]),
     [("Natation", "midi"), ("Vélo", "soir")])
egal("coach : même moment pour deux séances = à la suite, jamais course puis vélo",
     moments([p("Mardi", "Course à pied", "matin"), p("Mardi", "Vélo", "matin")]),
     [("Vélo", "matin"), ("Course à pied", SUITE)])
egal("coach : « libre » pour deux séances, l'application répartit",
     moments([p("Mardi", "Vélo", "libre"), p("Mardi", "Renforcement", "libre")]), [("Vélo", "matin"), ("Renforcement", "soir")])
egal("coach : séance seule, moment libre", moments([p("Mardi", "Vélo", "soir")]), [("Vélo", "")])
IMPOSE = {**SANS, "jours_fixes": {"course": ["Mardi"]}, "moments_fixes": {"course": {"Mardi": "matin"}}}
egal("profil prioritaire : course imposée le matin, la natation proposée au même moment passe au soir",
     moments([p("Mardi", "Natation", "matin"), p("Mardi", "Course à pied", "soir")], IMPOSE),
     [("Course à pied", "matin"), ("Natation", "soir")])
REPOS = {**SANS, "jours_repos": ["Lundi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]}
egal("séance déplacée d'un jour de repos : sa proposition ne vaut plus, pas de fausse suite",
     moments([p("Mardi", "Vélo", "matin"), p("Lundi", "Renforcement", "matin")], REPOS),
     [("Vélo", "matin"), ("Renforcement", "soir")])
egal("consignes d'enchaînement sans proposition : à la suite",
     moments([p("Mardi", "Vélo", ""), p("Mardi", "Course à pied", "", "Footing 20 min à enchaîner juste après le vélo.")]),
     [("Vélo", "matin"), ("Course à pied", SUITE)])
egal("« enchaîner » dans une seule séance, ou « sans enchaîner » : séances séparées",
     moments([p("Mardi", "Vélo", "", "Enchaîner 3 blocs de 10 min."),
              p("Mardi", "Course à pied", "", "Footing facile, sans enchaînement avec le vélo.")]),
     [("Vélo", "matin"), ("Course à pied", "soir")])
egal("quatre séances : trois moments, la dernière à la suite",
     [m for _, m in moments([p("Mardi", d, "") for d in ("Natation", "Vélo", "Renforcement", "Yoga")])],
     ["matin", "midi", "soir", "soir (à la suite)"])
res, _ = essai([s("Lundi", "Natation"), s("Lundi", "Vélo")], {**SANS, "objectifs_intermediaires": [course]})
verifier("jour de course : jamais de moment sur la course", all(m == "" for _, d, m in res if d == "Course à pied"), str(res))
for valeur, attendu in (("Matin", "matin"), ("SOIR (à la suite)", "soir (à la suite)"), ("a_la_suite", "à la suite"),
                        ("libre", ""), (None, "")):
    egal(f"lecture de {valeur!r}", normaliser_moment_seance(valeur), attendu)

# ------------------------------------------------------------------ prompt
cadre = formater_cadre_profil_unifie(PROFIL)
verifier("prompt : moments à côté des jours", "Natation : Lundi (soir), Jeudi (midi)" in cadre
         and "Course à pied : Lundi (matin)" in cadre and "Vélo : Samedi\n" in cadre, cadre)
verifier("prompt : consigne sur les moments", "Le moment entre parenthèses" in cadre)
verifier("prompt : pas de consigne sans moment",
         "Le moment entre parenthèses" not in formater_cadre_profil_unifie({**PROFIL, "moments_fixes": {}}))

verifier("prompt hebdo : consigne pour les jours à plusieurs séances",
         "`a_la_suite`" in COACH_BASE_SYSTEM_PROMPT and "__" not in COACH_BASE_SYSTEM_PROMPT)

# ------------------------------------------------------------------ trame Excel, réimport, plan hebdo reporté
xlsx, _ = generer_classeur_excel_profil(LIBRE, ATHLETE, 4)
lignes = list(openpyxl.load_workbook(io.BytesIO(xlsx))["Planning_Quotidien"].iter_rows(min_row=2, values_only=True))
egal("trame : colonne Moment en dernier", lignes[0][-1], "Moment")
importer_fichier_excel(xlsx, "trame.xlsx")
lues = [x for x in charger_planning_excel()["seances"] if x["semaine_code"] == "S01" and x["jour"] == "Lundi"]
egal("réimport : lundi, course le matin puis natation le soir",
     [(x["discipline"], x["moment"]) for x in lues if x["moment"]], [("Course à pied", "matin"), ("Natation", "soir")])

lundi = lundi_semaine_cible()
plan = json.loads(nettoyer_et_valider_json(
    {"programme_semaine_suivante": [s("Lundi", "Natation"), s("Lundi", "Course à pied"), s("Samedi", "Vélo")]},
    profil_entrainement=LIBRE, profil_athlete=ATHLETE, lundi_semaine=lundi))
egal("plan hebdo : moment sur chaque séance du lundi",
     [x["moment"] for x in plan["programme_semaine_suivante"] if x["jour"] == "Lundi"], ["matin", "soir"])
with bdd.get_connection() as conn:
    synchroniser_plan_hebdo_vers_macro(conn, plan, lundi_semaine=lundi)
lues = [x for x in charger_planning_excel()["seances"] if x["date_seance"] == lundi.isoformat()]
egal("macro-planning : moments du plan hebdo reportés", [(x["discipline"], x["moment"]) for x in lues],
     [("Course à pied", "matin"), ("Natation", "soir")])

# ------------------------------------------------------------------ plans déjà en base, sans moments
with bdd.get_connection() as conn:
    conn.execute("UPDATE planning_macro_seances SET moment = NULL")
    ancien = {**plan, "programme_semaine_suivante": [
        {k: v for k, v in x.items() if k != "moment"} for x in reversed(plan["programme_semaine_suivante"])]}
    conn.execute("DELETE FROM coach_rapports")
    sauvegarder_rapport_coach(conn, json.dumps(ancien, ensure_ascii=False))
with TestClient(appli.app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
    tableau = client.get("/api/dashboard").json()
attendu = [("Course à pied", "matin"), ("Natation", "soir")]  # moments du profil actif
affichees = json.loads(tableau["rapport"]["contenu"])["programme_semaine_suivante"]
egal("ancien plan hebdo : moments complétés à l'affichage",
     [(x["discipline"], x["moment"]) for x in affichees if x["jour"] == "Lundi"], attendu)
egal("ancien macro-planning : moments complétés à l'affichage",
     [(x["discipline"], x["moment"]) for x in tableau["planning_excel"]["seances"] if x["date_seance"] == lundi.isoformat()],
     attendu)
doubles = {}
for x in tableau["planning_excel"]["seances"]:
    if x["discipline"] != "Repos" and not x["discipline"].startswith("Compétition"):
        doubles.setdefault(x["date_seance"], []).append(x["moment"])
doubles = [m for m in doubles.values() if len(m) > 1]
verifier("chaque jour à plusieurs séances est entièrement placé, sans ambiguïté",
         doubles and all(all(m) and len(set(m)) == len(m) for m in doubles), str(doubles))
journee = [{"jour": "Lundi", "discipline": "Vélo", "moment": "matin"},
           {"jour": "Lundi", "discipline": "Course à pied", "moment": SUITE}]
egal("relecture : moments enregistrés inchangés", completer_moments_journee([dict(x) for x in journee]), journee)

banc.terminer()
