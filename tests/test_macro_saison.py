"""
Macro-planning avec structure de saison, de bout en bout : route réelle, base d'exemple (tests/donnees_exemple.py),
SDK Gemini réel avec couche HTTP simulée (aucun appel réseau) ; consignes envoyées, semaines complétées, Excel,
réimport, reprise, sans historique. Les dates sont calculées depuis aujourd'hui (S01 = semaine planifiée).
"""
import contextlib
import io
import json
import os
import re
import sqlite3
import sys
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("macro_saison")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

import openpyxl  # noqa: E402

import routers.macro_plan as r_macro  # noqa: E402
import services.garde_fous_charge as gfc  # noqa: E402,PLC0415
import services.gemini_macro_planner as gmp  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repo_profils import get_profil_entrainement_actif  # noqa: E402
from core.utils import lundi_semaine_cible  # noqa: E402

def verifier(nom, condition, detail=""):
    banc.verifier(condition, nom, detail)


with get_connection() as conn:
    PROFIL = get_profil_entrainement_actif(conn)
LUNDI = lundi_semaine_cible(date.today())
REF = gmp.calculer_reference_depart(LUNDI, PROFIL)
STRUCT = gmp.calculer_structure_saison(LUNDI, 22, REF, PROFIL, PROFIL["date_competition"])
assert LUNDI == EXEMPLE["lundi_s01"]


def lundi(n: int) -> str:
    """Lundi de la semaine Snn du plan, au format ISO."""
    return (LUNDI + timedelta(weeks=n - 1)).isoformat()


print(f"S01 = {LUNDI}, repère {REF['semaine_du']} ({REF['cible_s01_endurance_min']} + renfo {REF['renfo_min']})")


def seance(jour, disc, duree, km, intensite="Z2", contenu="Endurance"):
    return {"jour": jour, "discipline": disc, "duree_min": int(duree), "distance_km": round(km, 1), "volume": "",
            "intensite": intensite, "cible_cardio_allure": "", "contenu": contenu, "nutrition": ""}


def faux_bloc(facteurs):
    """Gemini simulé : chaque semaine du bloc à `facteur` x son volume d'endurance visé (lu dans la structure)."""
    def _f(req):
        texte = req["contents"][0]["parts"][0]["text"]
        debut = int(re.search(r"Génère EXACTEMENT \d+ semaines dans `weeks`, de S(\d+)", texte).group(1)) - 1
        n = int(g.cle(g.schema_envoye({"corps": req})["properties"]["weeks"], "minItems"))
        semaines = []
        for k in range(n):
            s = STRUCT["semaines"][debut + k]
            e = s["endurance_min"] * facteurs(debut + k)
            seances = [
                seance("Lundi", "Natation", e * 0.10, e * 0.10 / 25), seance("Jeudi", "Natation", e * 0.10, e * 0.10 / 25),
                seance("Mardi", "Course à pied", e * 0.10, e * 0.10 / 5, "Seuil", "3 x 8 min au seuil"),
                seance("Mercredi", "Vélo", e * 0.15, e * 0.15 / 2.4), seance("Jeudi", "Course à pied", e * 0.08, e * 0.08 / 5.8),
                seance("Samedi", "Vélo", e * 0.30, e * 0.30 / 2.4), seance("Dimanche", "Course à pied", e * 0.12, e * 0.12 / 5.8),
                seance("Mercredi", "Vélo", e * 0.05, e * 0.05 / 2.4), seance("Lundi", "Renforcement", 60, 0, "Gainage"),
            ]
            semaines.append({"phase": "Phase Gemini", "is_recovery_week": False, "target_tss": 400, "focus_nutrition": "",
                             "brick_session": "Aucune", "coach_rationale": "r", "seances": seances})
        return g.ok({"plan_title": "Plan test", "macro_strategy": "Stratégie", "weeks": semaines})(req)
    return _f


def generer(scenario, profil_id=None):
    g.REQUETES.clear()
    g.SCENARIO[:] = scenario
    journal = io.StringIO()
    with contextlib.redirect_stdout(journal):
        try:
            res = r_macro._generer_macro_plan_sync(0, profil_id or PROFIL["id"])
        except Exception as exc:  # noqa: BLE001
            res = exc
    prompts = [q["corps"]["contents"][0]["parts"][0]["text"] for q in g.REQUETES]
    return res, prompts, journal.getvalue()


def bloc_regle_2(prompt):
    return prompt.split("RÈGLES IMPÉRATIVES :", 1)[1].split("\n2. ", 1)[1].split("\n3. Respecte", 1)[0]


print("=" * 100 + "\nE1 — génération complète (3 blocs), semaines impaires rendues à 85 % du volume visé\n" + "=" * 100)
res, prompts, log = generer([faux_bloc(lambda i: 0.85 if i % 2 == 0 else 1.0)] * 3)
xlsx, nom, _ = res
verifier("3 appels Gemini", len(prompts) == 3, str(len(prompts)))
r2 = [bloc_regle_2(p) for p in prompts]
print("   règle 2 du bloc 1 :\n      " + "\n      ".join(r2[0].splitlines()))
verifier("S01 : repère de l'app et volume total renfo compris",
         "S01 doit totaliser 9h20 au total, renfo compris (natation + vélo + course à pied ≈ 8h20, renfo ≈ 1h00), à ±5 %"
         in r2[0] and "au moins 205 min" in r2[0] and "ensuite, suis la structure de saison ci-dessous" in r2[0], r2[0][:400])
verifier("structure : montée et repères", "montée régulière : 9h20 pour la première semaine de charge, 16h00 au pic "
         "(S17-S19), +4,6 % par semaine de charge ; semaines allégées (-30 %) : S04, S08, S12, S16 ; affûtage : S20-S21 ; "
         "course : S22" in r2[0])
verifier("bloc 1 : lignes S01..S08 seulement", f"   - S01 (lundi {lundi(1)}) Base Aérobie — semaine de charge : 9h20" in r2[0]
         and f"   - S08 (lundi {lundi(8)}) Assimilation — semaine allégée" in r2[0] and "S09 (lundi" not in r2[0])
verifier("bloc 2 : continuité + S09..S16", r2[1].startswith("Poursuis en continuité directe avec les semaines déjà planifiées")
         and "   - S09 (lundi" in r2[1] and "   - S16 (lundi" in r2[1] and "S17 (lundi" not in r2[1])
verifier("blocs 2 et 3 : résumé des semaines déjà planifiées, pas les données complètes",
         all("SEMAINES DÉJÀ PLANIFIÉES (ne pas les renvoyer)" in p and "DONNÉES UNIFIÉES ATHLÈTE" not in p for p in prompts[1:])
         and "DONNÉES UNIFIÉES ATHLÈTE" in prompts[0])
verifier("bloc 3 : pic, affûtage et semaine de course", f"   - S17 (lundi {lundi(17)}) Spécifique — pic de volume : 16h00" in r2[2]
         and f"   - S22 (lundi {lundi(22)}) Compétition — semaine de course : environ 6h25 hors course, sans renfo" in r2[2])
verifier("consigne de course renvoie à la structure", all("Pic de volume, affûtage et semaine de course : suis la structure de "
         "saison de la règle 2." in p and "Affûtage progressif sur les 2 semaines" not in p for p in prompts))
verifier("cadre : volume cible renfo compris, -30 %", "16.0 h / semaine (~960 min), renfo compris : c'est le volume du pic"
         in prompts[0] and "-25 %" not in prompts[0])
for ligne in log.splitlines():
    if ligne.startswith("[Macro]"):
        print("   log :", ligne)

wb = openpyxl.load_workbook(io.BytesIO(xlsx), data_only=True)
ws = wb["Macro_Hebdo"]
lignes = [list(r) for r in ws.iter_rows(min_row=3, values_only=True)]
entete, semaines_xl, total = lignes[0], lignes[1:23], lignes[23]
verifier("Macro_Hebdo : colonne « Volume visé app (min) » en dernier", entete[-1] == "Volume visé app (min)", str(entete))
verifier("phases imposées par la structure", [r[3] for r in semaines_xl] == [s["phase"] for s in STRUCT["semaines"]],
         str([r[3] for r in semaines_xl]))
verifier("Assimilation = Oui pour allégées et affûtage, pas la semaine de course",
         [r[0] for r in semaines_xl if r[4] == "Oui"] == ["S04", "S08", "S12", "S16", "S20", "S21"],
         str([r[0] for r in semaines_xl if r[4] == "Oui"]))
verifier("volumes visés = structure, total", [r[-1] for r in semaines_xl] == [s["volume_total_min"] for s in STRUCT["semaines"]]
         and total[-1] == sum(s["volume_total_min"] for s in STRUCT["semaines"]))
ecarts = []
for r, s in zip(semaines_xl, STRUCT["semaines"]):
    endurance = r[6] + r[7] + r[8]
    ecarts.append((r[0], endurance, s["endurance_min"]))
hors_course = [e for e in ecarts if e[0] not in ("S09", "S22")]
verifier("chaque semaine (hors 10 km en S09 et semaine de course) à -5 %/+10 % de son volume d'endurance visé",
         all(v * 0.95 - 5 <= e <= v * 1.10 + 5 for _, e, v in hors_course),
         str([e for e in hors_course if not (e[2] * 0.95 - 5 <= e[1] <= e[2] * 1.10 + 5)]))
print("   endurance obtenue / visée :", ", ".join(f"{c} {e}/{v}" for c, e, v in ecarts))
quot = wb["Planning_Quotidien"]
allongees = [r for r in quot.iter_rows(min_row=4, values_only=True) if r[8] and "Séance allongée" in str(r[8])]
trouvees = {r[0] for r in allongees}
attendues = {f"S{n:02d}" for n in range(1, 23, 2)} - {"S09"}
verifier("séances allongées dans les semaines à 85 % (et S10, lendemain du 10 km plafonné), jamais en S09",
         attendues <= trouvees <= attendues | {"S10"}, str(sorted(trouvees)))
verifier("séance au seuil jamais allongée", not any("seuil" in str(r[7]).lower() for r in allongees))
rep = [[str(c) if c is not None else "" for c in row] for row in wb["Reperes_Objectifs"].iter_rows(values_only=True)]
for row in rep:
    if row and row[0] in ("Volume hebdo cible", "Structure de saison (app)", "Plafonds sorties longues", "Départ du plan (S01)"):
        print("   repère :", " | ".join(x for x in row if x))
verifier("repères : structure de saison et -30 %", any(r and r[0] == "Structure de saison (app)" and r[1] == "Montée régulière"
                                                      for r in rep) and any("(-30 %)" in " ".join(r) for r in rep))
verifier("départ du plan : 8h20 visées", any(r and r[0] == "Départ du plan (S01)" and r[1] == "8h20 visées" for r in rep),
         str([r for r in rep if r and r[0] == "Départ du plan (S01)"]))
with sqlite3.connect(config.DB_PATH) as c:
    importees = c.execute("SELECT semaine_code, phase, est_assimilation, volume_total_min, min_muscu, "
                          "volume_endurance_initial_min FROM planning_macro_hebdo ORDER BY date_debut").fetchall()
verifier("réimport : 22 semaines, phases et assimilation", len(importees) == 22
         and [i[1] for i in importees] == [s["phase"] for s in STRUCT["semaines"]]
         and [i[0] for i in importees if i[2]] == ["S04", "S08", "S12", "S16", "S20", "S21"], str(importees[:3]))
verifier("réimport : volume total = colonne « Volume total », pas le volume visé",
         [i[3] for i in importees] == [r[5] for r in semaines_xl])
env = gfc.enveloppe_volume_semaine(PROFIL, {"actif": True, "semaine_a_planifier": {
    "date_debut": lundi(5), "date_fin": (date.fromisoformat(lundi(5)) + timedelta(days=6)).isoformat(), "semaine_code": "S05", "phase": importees[4][1],
    "volume_endurance_initial_min": importees[4][5], "volume_total_min": importees[4][3], "min_muscu": importees[4][4]}},
    date.fromisoformat(lundi(5)))
verifier("coach hebdo : enveloppe = semaine importée, sans allongement", env["volume_min"] == importees[4][5]
         and not env.get("allonger_sous"), str(env))
verifier("réponses simulées toutes consommées", not g.SCENARIO)

print("=" * 100 + "\nE2 — interruption après le bloc 1 puis reprise : même structure, seuls les blocs 2-3 redemandés\n" + "=" * 100)
res, prompts, log = generer([faux_bloc(lambda i: 1.0), g.erreur(503, "UNAVAILABLE", "surcharge")] + [g.erreur(503, "UNAVAILABLE", "surcharge")] * 6)
verifier("interruption signalée, S01..S08 gardées", isinstance(res, Exception) and "S01 à S08" in str(res), str(res)[:200])
g.SCENARIO.clear()
res, prompts2, log2 = generer([faux_bloc(lambda i: 1.0)] * 2)
verifier("reprise : 2 appels, à partir de S09", len(prompts2) == 2 and "de S09" in prompts2[0], str(len(prompts2)))
verifier("reprise : même structure envoyée", bloc_regle_2(prompts2[0]).split("). Volume total", 1)[0].split("STRUCTURE", 1)[1]
         == r2[1].split("). Volume total", 1)[0].split("STRUCTURE", 1)[1])
wb = openpyxl.load_workbook(io.BytesIO(res[0]), data_only=True)
verifier("reprise : phases imposées aussi aux semaines reprises",
         [r[3] for r in wb["Macro_Hebdo"].iter_rows(min_row=4, max_row=25, values_only=True)] == [s["phase"] for s in STRUCT["semaines"]])
verifier("reprise annoncée dans le journal", "Reprise d'une génération interrompue : S01..S08" in log2)

print("=" * 100 + "\nE3 — montée « au plus vite » choisie dans le profil\n" + "=" * 100)
with get_connection() as conn:
    conn.execute("UPDATE profils_entrainement SET montee_volume = 'rapide' WHERE id = ?", (PROFIL["id"],))
res, prompts, log = generer([faux_bloc(lambda i: 1.0)] * 3)
verifier("prompt : montée au plus vite, cible atteinte en S10", "montée au plus vite : 9h20 pour la première semaine de charge, "
         "16h00 au pic (S17-S19), +8 % par semaine de charge jusqu'au volume cible (atteint en S10)" in prompts[0])
wb = openpyxl.load_workbook(io.BytesIO(res[0]), data_only=True)
vises = [r[-1] for r in wb["Macro_Hebdo"].iter_rows(min_row=4, max_row=25, values_only=True)]
verifier("Excel : S10 à 16h00", vises[9] == 960 and vises[1] == 605, str(vises))
with get_connection() as conn:
    conn.execute("UPDATE profils_entrainement SET montee_volume = 'reguliere' WHERE id = ?", (PROFIL["id"],))

print("=" * 100 + "\nE4 — sans historique d'entraînement : ancienne consigne (semaine allégée à -30 %), pas de structure\n" + "=" * 100)
vraie = gmp.calculer_reference_depart
gmp.calculer_reference_depart = lambda *a, **k: None
try:
    res, prompts, log = generer([faux_bloc(lambda i: 1.0)] * 3)
finally:
    gmp.calculer_reference_depart = vraie
regle = bloc_regle_2(prompts[0])
verifier("consigne : moyenne 28 j et -30 %", regle.startswith("Calibre S01 en continuité directe") and
         "puis progresse vers 16.0 h/sem (renfo compris) avec une semaine allégée (-30 %)" in regle
         and "STRUCTURE DE SAISON" not in regle, regle[:300])
verifier("consigne de course : affûtage de 2 semaines comme avant", "Affûtage progressif sur les 2 semaines" in prompts[0])
wb = openpyxl.load_workbook(io.BytesIO(res[0]), data_only=True)
ws = wb["Macro_Hebdo"]
verifier("Excel : phase de Gemini, volume visé « - »", ws.cell(4, 4).value == "Phase Gemini" and ws.cell(4, 16).value == "-")
verifier("repères : pas de ligne de structure", not any(r and r[0] == "Structure de saison (app)"
                                                       for r in wb["Reperes_Objectifs"].iter_rows(values_only=True)))
banc.terminer()
