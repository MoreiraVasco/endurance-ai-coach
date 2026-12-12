"""
Reprise d'une génération macro interrompue : le repère de départ avec lequel S01 a été demandée est gardé, même si
une synchro Garmin entre les deux tentatives le change (vrai SDK google-genai, couche HTTP simulée : aucun appel
réseau ; route complète /api/macro-plan/export-xlsx ; base d'exemple ; Garmin bloqué).
"""
import asyncio
import contextlib
import io
import json
import os
import sqlite3
import sys
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("reprise_macro")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

from fastapi import HTTPException  # noqa: E402

import routers.macro_plan as r_macro  # noqa: E402
import services.gemini_macro_planner as gmp  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repositories import get_profil_entrainement_actif  # noqa: E402

SATURE = g.erreur(
    503, "UNAVAILABLE",
    "This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.",
)


def verifier(nom: str, obtenu, attendu) -> None:
    banc.egal(nom, obtenu, attendu)

def base_version_precedente(table: str, colonne: str, ligne: dict | None = None):
    """
    Base jetable dont la table n'a pas encore la colonne (créée par une version précédente), migrée par init_db ;
    renvoie (colonnes avant, colonnes après, connexion ouverte sur la base migrée).
    """
    import re  # noqa: PLC0415

    import core.database as bdd  # noqa: PLC0415

    with sqlite3.connect(config.DB_PATH) as c:
        sql = c.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()[0]
    sql_ancien = re.sub(r",\s*" + colonne + r"\b[^,)]*", "", sql)
    chemin = DOSSIER / f"ancienne_{table}.db"
    with sqlite3.connect(chemin) as c:
        c.execute(sql_ancien)
        if ligne:
            c.execute(f"INSERT INTO {table} ({', '.join(ligne)}) VALUES ({', '.join('?' * len(ligne))})", list(ligne.values()))
        avant = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
    vraie, bdd.DB_PATH = bdd.DB_PATH, str(chemin)
    try:
        bdd.init_db()
    finally:
        bdd.DB_PATH = vraie
    c = sqlite3.connect(chemin)
    apres = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
    return avant, apres, c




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


def ligne_sauvee():
    with sqlite3.connect(config.DB_PATH) as c:
        return c.execute("SELECT semaines_json, reference_depart_json FROM macro_generation_en_cours").fetchone()


def ligne_depart_web():
    with sqlite3.connect(config.DB_PATH) as c:
        row = c.execute("SELECT lignes_json FROM planning_macro_feuilles WHERE nom_feuille = 'Reperes_Objectifs'").fetchone()
    return next((l for l in (json.loads(row[0]) if row else []) if l and l[0] == "Départ du plan (S01)"), None)


def lancer(titre: str, scenario: list) -> tuple[int | None, list[int], list[str]]:
    g.REQUETES.clear()
    g.PAUSES.clear()
    g.SCENARIO[:] = scenario
    journal = io.StringIO()
    statut, detail = None, ""
    try:
        with contextlib.redirect_stdout(journal), contextlib.redirect_stderr(io.StringIO()):
            statut = asyncio.run(r_macro.export_macro_planning_excel(0, PID)).status_code
    except HTTPException as exc:
        statut, detail = exc.status_code, str(exc.detail)
    demandees = [int(g.cle(g.schema_envoye(r)["properties"]["weeks"], "minItems")) for r in g.REQUETES]
    logs = [ligne for ligne in journal.getvalue().splitlines() if ligne.startswith("[Macro]")]
    print(f"\n{titre}\n   HTTP {statut} | semaines demandées à Gemini : {demandees}")
    if detail:
        print(f"   message : {detail[:160]}…")
    for ligne in logs:
        print(f"   log : {ligne[:200]}")
    if g.SCENARIO:
        banc.verifier(False, f"{titre} : {len(g.SCENARIO)} réponse(s) simulée(s) non consommée(s)")
    return statut, demandees, logs


print("=" * 110 + f"\nD4 - reprise et repère de départ (aujourd'hui {date.today():%d/%m}, S01 = semaine du {EXEMPLE['lundi_s01']:%d/%m})\n" + "=" * 110)
avant, apres, c = base_version_precedente("macro_generation_en_cours", "reference_depart_json")
c.close()
print(" D4-0 - migration d'une base de la version précédente (table sans la colonne)")
verifier("colonne absente de la base d'origine", "reference_depart_json" in avant, False)
verifier("colonne ajoutée par init_db, sauvegardes existantes intactes", (apres[:len(avant)] == avant, apres[-1]),
         (True, "reference_depart_json"))

with get_connection() as conn:
    PROFIL = get_profil_entrainement_actif(conn)
PID = int(PROFIL["id"])
S_MOINS_1 = EXEMPLE["semaines"][-1]  # dernière semaine de charge de la base d'exemple

statut, demandees, logs = lancer(" D4a - interruption au 2e bloc (Google saturé, relance comprise)", [bloc_macro, SATURE, SATURE])
semaines_json, reference_json = ligne_sauvee()
reference_sauvee = json.loads(reference_json)
verifier("HTTP (échec Gemini : 500, comme avant) / semaines demandées", (statut, demandees), (500, [8, 8, 8]))
verifier("semaines gardées", len(json.loads(semaines_json)), 8)
verifier("repère gardé avec elles (semaine, S01 visée, vélo long)",
         (reference_sauvee["semaine_du"], reference_sauvee["cible_s01_endurance_min"], reference_sauvee["sortie_longue_velo_min"]),
         (S_MOINS_1.isoformat(), 502, 205))

SAMEDI_S_MOINS_1 = S_MOINS_1 + timedelta(days=5)
with sqlite3.connect(config.DB_PATH) as c:  # synchro Garmin entre les deux tentatives : sortie vélo de 5 h le samedi
    c.execute("INSERT INTO activites (activity_id, date_act, sport, distance_km, duree_min) "
              "VALUES ('test-synchro', ?, 'cycling', 130, 300)", (f"{SAMEDI_S_MOINS_1} 08:30:00",))
recalcule = gmp.calculer_reference_depart(EXEMPLE["lundi_s01"], PROFIL)
print(" D4-synchro - séance ajoutée : le repère recalculé changerait")
CIBLE_RECALCULEE = recalcule["cible_s01_endurance_min"]
print(f"   repère recalculé : S01 = {CIBLE_RECALCULEE} min (au lieu de 502), vélo long {recalcule['sortie_longue_velo_min']} min")
verifier("repère recalculé différent, plafonné à 1,3 x la moyenne, vélo long 300 min",
         (CIBLE_RECALCULEE != 502, recalcule["plafonnee"], recalcule["sortie_longue_velo_min"]), (True, True, 300))

statut, demandees, logs = lancer(" D4b - relance : S01..S08 reprises, repère de la 1re tentative gardé", [bloc_macro, bloc_macro])
verifier("HTTP / semaines demandées", (statut, demandees), (200, [8, 6]))
# Étape B : le journal parle du « repère » (S01 peut être allégée) et la ligne Départ montre la cible de S01 de la
# structure de saison (repère + renfo, arrondi à 5 min, moins le renfo) : 502 + 60 -> 560 -> 500 min = 8h20
verifier("log : repère de la génération interrompue",
         any("(repère de la génération interrompue)" in l and "repère = 502 min" in l for l in logs), True)
depart = ligne_depart_web()
print(f"   onglet web Repères : {' | '.join(depart) if depart else 'pas de ligne Départ'}")
verifier("ligne Départ : repère utilisé pour S01", (depart or [None, None])[1], "8h20 visées")
verifier("sauvegarde effacée après import", ligne_sauvee(), None)

statut, demandees, logs = lancer(" D4c - génération suivante, sans interruption : repère recalculé (sortie du samedi comprise)",
                                 [bloc_macro] * 3)
verifier("HTTP / semaines demandées", (statut, demandees), (200, [8, 8, 6]))
verifier("log : nouveau repère, sans mention de reprise",
         any(l.startswith(f"[Macro] Départ calé sur la semaine de charge du {S_MOINS_1:%d/%m} : repère = {CIBLE_RECALCULEE} min") for l in logs), True)
depart = ligne_depart_web()
print(f"   onglet web Repères : {' | '.join(depart) if depart else 'pas de ligne Départ'}")
VISEE = int(round((CIBLE_RECALCULEE + 60) / 5.0)) * 5 - 60  # cible de S01 de la structure de saison
verifier("ligne Départ : nouveau repère", (depart or [None, None])[1], f"{VISEE // 60}h{VISEE % 60:02d} visées")

statut, demandees, logs = lancer(" D4d - interruption au 2e bloc, sauvegarde faite par la version précédente (sans repère)",
                                 [bloc_macro, SATURE, SATURE])
with sqlite3.connect(config.DB_PATH) as c:
    c.execute("UPDATE macro_generation_en_cours SET reference_depart_json = NULL")
statut, demandees, logs = lancer(" D4e - relance : S01 avait été demandée avec l'ancienne consigne 28 j", [bloc_macro, bloc_macro])
verifier("HTTP / semaines demandées", (statut, demandees), (200, [8, 6]))
verifier("pas de repère affiché (aucun n'a servi à S01)", (any("Départ calé" in l for l in logs), ligne_depart_web()),
         (False, None))

banc.terminer()
