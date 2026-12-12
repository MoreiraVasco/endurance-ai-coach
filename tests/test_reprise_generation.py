"""
Génération du macro-planning interrompue puis relancée (Google saturé, quota du jour épuisé, import Excel en échec) :
les blocs déjà obtenus sont gardés et repris tant que la demande est la même (profil, horizon, course), et jetés
dès qu'un réglage change. Vrai SDK google-genai avec la couche HTTP simulée (aucun appel réseau), route complète
/api/macro-plan/export-xlsx, base d'exemple, Garmin bloqué. Les plans de 22 semaines sont demandés en blocs 8 + 8 + 6.
"""
import asyncio
import contextlib
import io
import json
import sqlite3

import banc

DOSSIER = banc.preparer("reprise_generation")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

from fastapi import HTTPException  # noqa: E402

import routers.macro_plan as r_macro  # noqa: E402
import services.gemini_macro_planner as gmp  # noqa: E402

verifier, egal = banc.verifier, banc.egal
PID = EXEMPLE["profil_id"]

SATURE = g.erreur(
    503, "UNAVAILABLE",
    "This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.",
)
QUOTA_JOUR = g.erreur(429, "RESOURCE_EXHAUSTED", "Quota exceeded for metric: GenerateRequestsPerDayPerProjectPerModel-FreeTier")


def bloc_macro(req):
    """Réponse Gemini d'un bloc : exactement le nombre de semaines imposé par le schéma (minItems)."""
    n = int(g.cle(g.schema_envoye({"corps": req})["properties"]["weeks"], "minItems"))
    seances = [
        {"jour": "Lundi", "discipline": "Natation", "duree_min": 50, "distance_km": 2.0, "volume": "2 000 m",
         "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Technique", "nutrition": ""},
        {"jour": "Mercredi", "discipline": "Vélo", "duree_min": 90, "distance_km": 40, "volume": "1h30",
         "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Endurance", "nutrition": ""},
        {"jour": "Samedi", "discipline": "Course à pied", "duree_min": 60, "distance_km": 10, "volume": "10 km",
         "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Footing", "nutrition": ""},
    ]
    semaines = [{"phase": "Base", "is_recovery_week": (i % 4 == 3), "target_tss": 400, "focus_nutrition": "",
                 "brick_session": "Aucune", "coach_rationale": "r", "seances": seances} for i in range(n)]
    return g.ok({"plan_title": "Plan test", "macro_strategy": "Stratégie", "weeks": semaines})(req)


def semaines_gardees() -> int:
    with sqlite3.connect(config.DB_PATH) as c:
        ligne = c.execute("SELECT semaines_json FROM macro_generation_en_cours").fetchone()
    return len(json.loads(ligne[0])) if ligne else 0


def semaines_importees() -> int:
    with sqlite3.connect(config.DB_PATH) as c:
        return c.execute("SELECT COUNT(*) FROM planning_macro_hebdo").fetchone()[0]


def vider_plan_importe() -> None:
    with sqlite3.connect(config.DB_PATH) as c:
        c.execute("DELETE FROM planning_macro_hebdo")


def lancer(titre: str, scenario: list, weeks: int = 0, profile_id: int | None = PID) -> dict:
    """Lance la route ; renvoie statut HTTP, semaines demandées à Gemini, semaines reprises (en-tête), message."""
    g.REQUETES.clear()
    g.PAUSES.clear()
    g.SCENARIO[:] = scenario
    vider_plan_importe()
    statut, entetes, detail = None, {}, ""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            reponse = asyncio.run(r_macro.export_macro_planning_excel(weeks, profile_id))
        statut, entetes = reponse.status_code, dict(reponse.headers)
    except HTTPException as exc:
        statut, detail = exc.status_code, str(exc.detail)
    r = {"statut": statut, "demandees": [int(g.cle(g.schema_envoye(q)["properties"]["weeks"], "minItems"))
                                         for q in g.REQUETES],
         "reprises": entetes.get("x-macro-semaines-reprises"), "detail": detail, "pauses": list(g.PAUSES),
         "gardees": semaines_gardees(), "importees": semaines_importees()}
    print(f"\n{titre}\n   {r}")
    verifier(not g.SCENARIO, f"{titre} : toutes les réponses simulées consommées", f"{len(g.SCENARIO)} restante(s)")
    return r


def toucher_profil(sql: str, *params) -> None:
    with sqlite3.connect(config.DB_PATH) as c:
        c.execute(sql, params)


banc.titre("R - Génération macro interrompue puis relancée")
r = lancer("R1 2 blocs réussis, puis Google saturé (503) au 3e bloc, relance comprise",
           [bloc_macro, bloc_macro, SATURE, SATURE])
verifier(r["statut"] >= 500 and r["demandees"] == [8, 8, 6, 6], "R1 échec après une relance du 3e bloc", r)
verifier(r["detail"] != "" and len(r["pauses"]) == 1, "R1 message affiché, une attente avant la relance", r)
egal("R1 les 16 semaines obtenues sont gardées, rien d'importé", (r["gardees"], r["importees"]), (16, 0))

r = lancer("R2 nouvelle tentative : seul le dernier bloc est demandé", [bloc_macro])
egal("R2 HTTP / semaines demandées", (r["statut"], r["demandees"]), (200, [6]))
verifier(str(r["reprises"]) == "16", "R2 en-tête : 16 semaines reprises", r["reprises"])
egal("R2 plan complet importé, sauvegarde effacée", (r["importees"], r["gardees"]), (22, 0))

r = lancer("R3 génération suivante sans interruption : rien à reprendre", [bloc_macro, bloc_macro, bloc_macro])
verifier(r["statut"] == 200 and r["demandees"] == [8, 8, 6] and not r["reprises"], "R3 3 blocs, aucune reprise", r)

r = lancer("R4a interruption après le 1er bloc", [bloc_macro, SATURE, SATURE])
egal("R4a 8 semaines gardées", r["gardees"], 8)
toucher_profil("UPDATE profils_entrainement SET volume_hebdo_cible_h = volume_hebdo_cible_h + 1 WHERE id = ?", PID)
r = lancer("R4b volume cible modifié entre-temps : le plan repart de zéro", [bloc_macro, bloc_macro, bloc_macro])
verifier(r["statut"] == 200 and r["demandees"] == [8, 8, 6] and not r["reprises"], "R4b rien de repris", r)

r = lancer("R5a interruption après le 1er bloc (horizon automatique, 22 semaines)", [bloc_macro, SATURE, SATURE])
egal("R5a 8 semaines gardées", r["gardees"], 8)
r = lancer("R5b relance avec un autre horizon (12 semaines) : nouveau plan", [bloc_macro, bloc_macro], weeks=12)
verifier(r["statut"] == 200 and r["demandees"] == [8, 4] and not r["reprises"] and r["importees"] == 12,
         "R5b 12 semaines demandées de zéro", r)

import_original = r_macro.importer_fichier_excel


def import_en_echec(*_a, **_k):
    raise RuntimeError("fichier verrouillé (simulation)")


r_macro.importer_fichier_excel = import_en_echec
r = lancer("R6a plan complet obtenu mais import Excel en échec", [bloc_macro, bloc_macro, bloc_macro])
r_macro.importer_fichier_excel = import_original
verifier(r["statut"] >= 500 and r["gardees"] == 22, "R6a échec signalé, les 22 semaines sont gardées", r)
r = lancer("R6b relance : tout est repris, aucun appel Gemini", [])
verifier(r["statut"] == 200 and r["demandees"] == [] and str(r["reprises"]) == "22" and r["importees"] == 22,
         "R6b 22 semaines reprises et importées", r)

r = lancer("R7a quota du jour épuisé au 2e bloc", [bloc_macro, QUOTA_JOUR])
verifier(r["demandees"] == [8, 8] and r["pauses"] == [] and r["gardees"] == 8,
         "R7a pas de relance (quota du jour), 8 semaines gardées", r)
verifier("quota" in r["detail"].lower(), "R7a message sur le quota", r["detail"][:200])
r = lancer("R7b le lendemain : reprise au 2e bloc", [bloc_macro, bloc_macro])
egal("R7b HTTP / semaines demandées", (r["statut"], r["demandees"]), (200, [8, 6]))

r = lancer("R8a interruption au 3e bloc", [bloc_macro, bloc_macro, SATURE, SATURE])
toucher_profil("UPDATE profil_athlete SET plafond_z2_bpm = plafond_z2_bpm - 1, date_maj = '2026-12-08 15:00' WHERE id = 1")
r = lancer("R8b synchro Garmin entre-temps (Z2 automatique modifiée) : la reprise tient", [bloc_macro])
egal("R8b HTTP / semaines demandées", (r["statut"], r["demandees"]), (200, [6]))

toucher_profil("UPDATE profils_entrainement SET date_maj = '2026-12-01 08:00' WHERE id = ?", PID)
r_macro.importer_fichier_excel = import_en_echec
r = lancer("R9a plan complet obtenu mais import Excel en échec", [bloc_macro, bloc_macro, bloc_macro])
r_macro.importer_fichier_excel = import_original
r = lancer("R9b relance : tout est repris, aucun appel Gemini", [])
egal("R9b HTTP / semaines demandées / reprises", (r["statut"], r["demandees"], str(r["reprises"])), (200, [], "22"))


def interrompre_puis_reactiver(titre: str) -> dict:
    toucher_profil("UPDATE profils_entrainement SET date_maj = '2026-12-01 08:00' WHERE id = ?", PID)
    lancer(f"{titre}a interruption au 3e bloc", [bloc_macro, bloc_macro, SATURE, SATURE])
    with r_macro.get_connection() as c:  # profil re-sélectionné depuis « Objectif & Profil », réglages inchangés
        r_macro.activer_profil_entrainement(c, PID)
    return lancer(f"{titre}b profil réactivé entre-temps, réglages inchangés", [bloc_macro])


r = interrompre_puis_reactiver("R10")
egal("R10b la reprise tient (la date d'enregistrement du profil ne compte pas)", (r["statut"], r["demandees"]),
     (200, [6]))

banc.titre("Contrôle du banc : l'ancienne signature (date d'enregistrement du profil) casse la reprise R10")


def ancienne_signature(profil, start_monday, nb_semaines, race_date):
    return json.dumps({"profil": profil.get("id"), "profil_maj": profil.get("date_maj"), "depart": start_monday,
                       "semaines": nb_semaines, "course": race_date}, ensure_ascii=False, sort_keys=True)


signature_actuelle = gmp._signature_generation
gmp._signature_generation = ancienne_signature
try:
    toucher_profil("UPDATE profils_entrainement SET date_maj = '2026-12-01 08:00' WHERE id = ?", PID)
    lancer("A10a interruption au 3e bloc (ancienne signature)", [bloc_macro, bloc_macro, SATURE, SATURE])
    with r_macro.get_connection() as c:
        r_macro.activer_profil_entrainement(c, PID)
    r = lancer("A10b profil réactivé : l'ancienne signature repart de zéro", [bloc_macro, bloc_macro, bloc_macro])
finally:
    gmp._signature_generation = signature_actuelle
egal("le défaut d'origine est bien détecté par R10 (3 blocs redemandés)", r["demandees"], [8, 8, 6])

banc.terminer()
