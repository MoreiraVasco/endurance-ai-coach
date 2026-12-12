"""
Départ du macro-plan calé sur la dernière semaine de charge réelle : calcul (cas construits + base d'exemple),
consigne envoyée à Gemini (SDK réel, couche HTTP simulée : aucun appel réseau) et ligne de l'onglet Reperes_Objectifs.
"""
import contextlib
import io
import json
import os
import sqlite3
import sys
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("depart_macro")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

import openpyxl  # noqa: E402

import routers.macro_plan as r_macro  # noqa: E402
import services.gemini_macro_planner as gmp  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repositories import get_profil_entrainement_actif  # noqa: E402



def verifier(nom: str, obtenu, attendu) -> None:
    banc.egal(nom, obtenu, attendu)



def semaine(lundi: date, seances: list[tuple[int, str, float, float]]) -> list[tuple]:
    """Séances d'une semaine : (décalage en jours depuis le lundi, type Garmin, minutes, km)."""
    return [((lundi + timedelta(days=j)).isoformat(), sport, mn, km) for j, sport, mn, km in seances]


def semaine_type(lundi: date, velo_long: float, course_longue: float, autres: float) -> list[tuple]:
    """Renfo 60 min le lundi, natation + vélo + course courts (autres) en semaine, sorties longues le week-end."""
    return semaine(lundi, [
        (0, "strength_training", 60, 0), (1, "running", autres * 0.4, 8), (2, "indoor_cycling", autres * 0.35, 0),
        (3, "lap_swimming", autres * 0.25, 2), (5, "indoor_cycling", velo_long, 0), (6, "running", course_longue, 14),
    ])


JEUDI, VENDREDI, SAMEDI, LUNDI_SUIVANT = date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 12), date(2026, 12, 14)
L_0712, L_3011, L_2311, L_1611, L_0911 = (date(2026, 12, 7) - timedelta(days=7 * k) for k in range(5))

print("=" * 110 + "\nD1 - cas construits (génération le jeudi 10/12, S01 = semaine du 07/12)\n" + "=" * 110)
r = gmp._reference_depart(
    semaine_type(L_3011, 120, 60, 200) + semaine_type(L_2311, 200, 80, 240) + semaine_type(L_1611, 190, 75, 235)
    + semaine_type(L_0911, 180, 70, 230),
    L_0712, JEUDI,
)
print(" D1a - la dernière semaine complète est allégée (380 min) : on reprend la semaine de charge d'avant (520 min)")
verifier("semaine retenue", r["semaine_du"], L_2311.isoformat())
verifier("cible S01 (min d'endurance)", r["cible_s01_endurance_min"], 520)
verifier("semaines allégées", [s["lundi"] for s in r["semaines"] if s["allegee"]], [L_3011.isoformat()])

r = gmp._reference_depart(
    semaine_type(L_3011, 200, 80, 240) + semaine(L_0712, [(0, "indoor_cycling", 300, 0), (2, "running", 120, 20)]),
    L_0712, JEUDI, premiere_activite=L_3011,
)
print(" D1b - la semaine en cours (déjà 420 min jusqu'au jeudi) n'est jamais retenue")
verifier("semaine retenue", r["semaine_du"], L_3011.isoformat())
verifier("cible S01", r["cible_s01_endurance_min"], 520)

r = gmp._reference_depart(
    semaine_type(L_3011, 40, 20, 40) + semaine_type(L_2311, 40, 30, 50) + semaine_type(L_1611, 210, 90, 260)
    + semaine_type(L_0911, 200, 85, 255),
    L_0712, JEUDI,
)
print(" D1c - coupure de 2 semaines (100 et 120 min) après 560 min : départ plafonné à 1,3 x la moyenne")
verifier("semaine retenue", r["semaine_du"], L_1611.isoformat())
verifier("cible S01 plafonnée", (r["cible_s01_endurance_min"], r["plafonnee"]), (int(round(1.3 * (100 + 120 + 560 + 540) / 4)), True))

print(" D1d - aucune séance, ou seulement du renfo : pas de repère (l'ancienne consigne 28 j est gardée)")
verifier("aucune séance", gmp._reference_depart([], L_0712, JEUDI), None)
verifier("renfo seul", gmp._reference_depart(semaine(L_3011, [(0, "strength_training", 60, 0)]), L_0712, JEUDI), None)
verifier(
    "consigne sans repère = ancienne consigne",
    gmp._consigne_depart(None, {"heures_hebdo_moy": 7.79, "acwr": 0.77}),
    "Calibre S01 en continuité directe avec les 7 derniers jours et la moyenne 28j (7.79 h/sem, ACWR=0.77) sans hausse > +10 %",
)

r = gmp._reference_depart(
    semaine_type(L_3011, 200, 80, 220) + semaine_type(L_2311, 150, 60, 240), L_0712, JEUDI, premiere_activite=L_2311
)
print(" D1e - historique de 2 semaines seulement : les semaines d'avant la première activité ne comptent pas")
verifier("semaines examinées", r["semaines_examinees"], 2)
verifier("semaine retenue", r["semaine_du"], L_3011.isoformat())

r = gmp._reference_depart(semaine_type(L_3011, 200, 80, 240), LUNDI_SUIVANT, SAMEDI, premiere_activite=L_3011)
print(" D1f - génération le samedi 12/12 (S01 = semaine du 14/12) : la semaine du 07/12, pas finie, ne compte pas")
verifier("semaine retenue", r["semaine_du"], L_3011.isoformat())

r = gmp._reference_depart(
    semaine(L_3011, [(5, "indoor_cycling", 260, 0), (6, "running", 150, 26.0), (2, "walking", 90, 6)]), L_0712, JEUDI
)
print(" D1g - plafonds du profil (vélo 240 min, course 24 km) ; la marche ne compte pas")
verifier("endurance sans la marche", r["endurance_min"], 410)
avec_plafonds = dict(r)
gmp._plafonner_planchers_sorties_longues(avec_plafonds, {"duree_max_sortie_longue_velo": 240, "distance_max_sortie_longue_cap": 24})
verifier("planchers plafonnés", (avec_plafonds["sortie_longue_velo_min"], avec_plafonds["sortie_longue_course_min"],
                                 avec_plafonds["sortie_longue_course_km"]), (240, 138, 24.0))
ia_auto = dict(r)
gmp._plafonner_planchers_sorties_longues(ia_auto, {"duree_max_sortie_longue_velo": 240, "distance_max_sortie_longue_cap": 24,
                                                   "sortie_longue_ia_auto_velo": True, "sortie_longue_ia_auto_course": True})
verifier("sorties longues en IA auto : pas de plafond", (ia_auto["sortie_longue_velo_min"], ia_auto["sortie_longue_course_min"]),
         (260, 150))

print("\n" + "=" * 110 + "\nD2 - base d'exemple (tests/donnees_exemple.py), historique jusqu'à la semaine dernière\n"
      + "=" * 110)
with get_connection() as conn:
    profil = get_profil_entrainement_actif(conn)
LC = donnees_exemple.lundi_courant()
ATTENDU = (EXEMPLE["semaines"][-1].isoformat(), donnees_exemple.REPERE_ATTENDU["endurance_min"],
           donnees_exemple.REPERE_ATTENDU["renfo_min"], donnees_exemple.REPERE_ATTENDU["velo_long_min"],
           donnees_exemple.REPERE_ATTENDU["course_longue_min"])
for libelle, lundi_depart, jour in (
    ("jeudi (S01 = semaine en cours)", LC, LC + timedelta(days=3)),
    ("vendredi (S01 = semaine en cours)", LC, LC + timedelta(days=4)),
    ("samedi (S01 = semaine suivante)", LC + timedelta(days=7), LC + timedelta(days=5)),
):
    r = gmp.calculer_reference_depart(lundi_depart, profil, aujourd_hui=jour)
    print("      semaines :", ", ".join(f"{s['lundi'][5:]} {s['endurance_min']}{' (allégée)' if s['allegee'] else ''}"
                                        for s in r["semaines"]))
    verifier(f"repère {libelle} (semaine, endurance, renfo, vélo long, course longue)",
             (r["semaine_du"], r["cible_s01_endurance_min"], r["renfo_min"], r["sortie_longue_velo_min"],
              r["sortie_longue_course_min"]), ATTENDU)

# Lundi suivant : la semaine qui vient de finir est complète mais vide (aucune synchro) : c'est une coupure, et le
# départ est plafonné à 1,3 x la moyenne des 4 dernières semaines complètes (S-3, S-2, S-1 et la semaine vide).
r = gmp.calculer_reference_depart(LC + timedelta(days=7), profil, aujourd_hui=LC + timedelta(days=7))
moyenne = (sum(sum(s) for s in donnees_exemple.SEMAINES[-3:]) + 0) / 4
verifier("repère lundi suivant sans synchro : même semaine, départ plafonné après la semaine vide",
         (r["semaine_du"], r["cible_s01_endurance_min"], r["plafonnee"]), (ATTENDU[0], int(round(1.3 * moyenne)), True))


def bloc_macro(req):
    """Réponse Gemini simulée : le nombre exact de semaines demandé par le schéma, avec une sortie longue par discipline."""
    n = int(g.cle(g.schema_envoye({"corps": req})["properties"]["weeks"], "minItems"))
    seances = [
        {"jour": "Lundi", "discipline": "Natation", "duree_min": 50, "distance_km": 2.0, "volume": "2 000 m",
         "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Technique", "nutrition": ""},
        {"jour": "Mercredi", "discipline": "Vélo", "duree_min": 80, "distance_km": 32, "volume": "1h20",
         "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Endurance", "nutrition": ""},
        {"jour": "Samedi", "discipline": "Vélo", "duree_min": 200, "distance_km": 80, "volume": "3h20",
         "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Sortie longue", "nutrition": ""},
        {"jour": "Dimanche", "discipline": "Course à pied", "duree_min": 85, "distance_km": 14.5, "volume": "14,5 km",
         "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Sortie longue", "nutrition": ""},
    ]
    semaines = [{"phase": "Base", "is_recovery_week": (i % 4 == 3), "target_tss": 450, "focus_nutrition": "",
                 "brick_session": "Aucune", "coach_rationale": "r", "seances": seances} for i in range(n)]
    return g.ok({"plan_title": "Plan test", "macro_strategy": "Stratégie", "weeks": semaines})(req)


print("\n" + "=" * 110 + "\nD3 - génération complète simulée (ta route, profil actif, horizon auto) : consigne et Excel\n" + "=" * 110)
g.REQUETES.clear()
g.SCENARIO[:] = [bloc_macro] * 3
journal = io.StringIO()
with contextlib.redirect_stdout(journal):
    xlsx, nom, resume = r_macro._generer_macro_plan_sync(0, profil["id"])
prompts = [q["corps"]["contents"][0]["parts"][0]["text"] for q in g.REQUETES]
print(f" appels Gemini simulés : {len(prompts)} | fichier : {nom}")
# Étape B : la consigne de S01 vise le volume total de la structure de saison (repère 502 min + 60 min de renfo)
regle = next((ligne for ligne in prompts[0].splitlines() if ligne.startswith("2. S01 reprend")), "")
print(" consigne de départ envoyée pour S01..S08 :\n   " + regle)
verifier("consigne S01 : repère de l'app", "S01 doit totaliser 9h20 au total, renfo compris (natation + vélo + course à "
         "pied ≈ 8h20" in regle and "au moins 205 min" in regle and "au moins 82 min (14 km)" in regle
         and "suis la structure de saison" in regle and "Calibre S01" not in regle, True)
suite = next((ligne for ligne in prompts[1].splitlines() if ligne.startswith("2. Poursuis")), "")
print(" consigne des blocs suivants :\n   " + suite)
verifier("blocs suivants : structure de saison", "en suivant la structure de saison ci-dessous" in suite
         and "+8 % par semaine de charge" not in suite, True)
for ligne in journal.getvalue().splitlines():
    if ligne.startswith("[Macro] D") or ligne.startswith("[Macro] S01"):
        print("   log :", ligne)

wb = openpyxl.load_workbook(io.BytesIO(xlsx), data_only=True)
rep = [[str(c) if c is not None else "" for c in row] for row in wb["Reperes_Objectifs"].iter_rows(values_only=True)]
print(" onglet Reperes_Objectifs :")
for row in rep:
    if row and row[0] in ("Volume hebdo cible", "Charge Garmin 28j & ACWR", "Départ du plan (S01)"):
        print("   " + " | ".join(x for x in row if x))
verifier("ligne « Départ du plan (S01) » présente", any(row and row[0] == "Départ du plan (S01)" for row in rep), True)
with sqlite3.connect(config.DB_PATH) as c:
    nb = c.execute("SELECT COUNT(*) FROM planning_macro_hebdo").fetchone()[0]
    s01 = c.execute("SELECT semaine_code, volume_total_min, min_velo, min_cap, min_natation FROM planning_macro_hebdo "
                    "ORDER BY date_debut LIMIT 1").fetchone()
    lignes = json.loads(c.execute("SELECT lignes_json FROM planning_macro_feuilles WHERE nom_feuille = 'Reperes_Objectifs'").fetchone()[0])
verifier("import : semaines en base", nb, 22)
print(f"   S01 importée : {s01}")
verifier("ligne visible dans l'onglet web Repères", any(l and l[0] == "Départ du plan (S01)" for l in lignes), True)
verifier("réponses simulées toutes consommées", len(g.SCENARIO), 0)

banc.terminer()
