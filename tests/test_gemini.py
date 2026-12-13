"""
Appels à Gemini (services/gemini_client.py) avec le vrai SDK google-genai, couche HTTP simulée (tests/faux_gemini.py) :
schémas de réponse envoyés, relances (503, 429, réseau, JSON invalide), essai sans schéma, bascule du modèle dédié
vers GEMINI_MODEL, clé Vertex, puis génération complète par les routes des deux coachs. Aucun appel réseau.
"""
import contextlib
import io
import sqlite3

import banc

DOSSIER = banc.preparer("gemini")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

import routers.coach as r_coach  # noqa: E402
import routers.macro_plan as r_macro  # noqa: E402
import services.gemini_client as gc  # noqa: E402,PLC0415
import services.gemini_macro_planner as gmp  # noqa: E402
import services.prompts as prompts  # noqa: E402

verifier, egal = banc.verifier, banc.egal

REPONSE = {"bilan_semaine": "ok", "points_forts": [], "alertes_fatigue": [], "ajustements_cles": [],
           "programme_semaine_suivante": [{"jour": "Lundi", "discipline": "Natation", "duree_min": 45}]}
INVALIDE = '{"bilan_semaine": "ok", "programme_semaine_suivante": [{"jour": "Lun'
SCH = prompts.SCHEMA_REPONSE_HEBDO


def appels() -> list[tuple]:
    """(modèle, avec schéma ?, Vertex ?) de chaque requête envoyée."""
    return [(g.modele(r), bool(g.schema_envoye(r)), r["vertex"]) for r in g.REQUETES]


def essai(scenario, usage="hebdo", schema=SCH, macro="", hebdo="", cle=None):
    """Un appel à appeler_gemini_json ; renvoie (résultat ou exception, appels, pauses)."""
    g.reinitialiser(scenario)
    config.GEMINI_MODEL_MACRO, config.GEMINI_MODEL_HEBDO = macro, hebdo
    if cle:
        config.GEMINI_API_KEY = cle
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            res = gc.appeler_gemini_json("prompt de test", etiquette="Test", temperature=0.25, schema=schema, usage=usage)
    except Exception as exc:  # noqa: BLE001
        res = exc
    finally:
        config.GEMINI_API_KEY = "cle-de-test"
        config.GEMINI_MODEL_MACRO = config.GEMINI_MODEL_HEBDO = ""
    if g.SCENARIO:
        verifier(False, f"réponses simulées non consommées : {len(g.SCENARIO)}")
    return res, appels(), list(g.PAUSES)


def reussi(nom, scenario, appels_attendus, pauses_attendues, **options):
    res, faits, pauses = essai(scenario, **options)
    verifier(isinstance(res, dict) and res.get("bilan_semaine") == "ok", f"{nom} : réponse obtenue", repr(res)[:200])
    egal(f"{nom} : appels", faits, appels_attendus)
    egal(f"{nom} : pauses", pauses, pauses_attendues)


def echoue(nom, scenario, appels_attendus, pauses_attendues, extrait, **options):
    res, faits, pauses = essai(scenario, **options)
    verifier(isinstance(res, RuntimeError) and extrait in str(res), f"{nom} : erreur claire", repr(res)[:250])
    egal(f"{nom} : appels", faits, appels_attendus)
    egal(f"{nom} : pauses", pauses, pauses_attendues)


GEN, MACRO, HEBDO, NEON = "modele-general", "modele-macro", "modele-hebdo", "gemini-4-neon"
SATURE = g.erreur(503, "UNAVAILABLE", "The model is overloaded. Please try again later.")

banc.titre("S1 - Schéma de réponse envoyé par le SDK (coach hebdo)")
g.reinitialiser([g.ok(REPONSE)])
with contextlib.redirect_stdout(io.StringIO()):
    gc.appeler_gemini_json("p", etiquette="Test", temperature=0.25, schema=SCH, usage="hebdo")
gen = g.config_generation(g.REQUETES[0]["corps"])
s = g.schema_envoye(g.REQUETES[0])
egal("generationConfig", sorted(gen), ["responseMimeType", "responseSchema", "temperature"])
egal("réponse JSON, température 0,25", (gen.get("responseMimeType"), gen.get("temperature")), ("application/json", 0.25))
CHAMPS_RACINE = ["bilan_semaine", "points_forts", "alertes_fatigue", "ajustements_cles", "programme_semaine_suivante"]
egal("racine : objet, champs ordonnés et obligatoires", (s.get("type"), g.cle(s, "propertyOrdering"), s.get("required")),
     ("OBJECT", CHAMPS_RACINE, CHAMPS_RACINE))
programme = s["properties"]["programme_semaine_suivante"]
egal("programme : au moins une séance", int(g.cle(programme, "minItems")), 1)
egal("champs d'une séance", g.cle(programme["items"], "propertyOrdering"),
     ["jour", "moment", "discipline", "duree_min", "distance_km", "volume", "intensite", "cible_cardio_allure", "consignes",
      "nutrition", "type_seance", "justification_ecart_excel", "etapes_garmin"])
egal("jours de la semaine imposés", programme["items"]["properties"]["jour"].get("enum"),
     ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"])
etape = programme["items"]["properties"]["etapes_garmin"]["items"]
egal("étape : champs obligatoires", etape["required"],
     ["type_etape", "description", "distance_m", "duree_sec", "cible_type", "cible_min", "cible_max"])
egal("étape : types imposés", etape["properties"]["type_etape"].get("enum"),
     ["echauffement", "corps", "recuperation", "repos", "retour_calme", "repetition"])
verifier(etape["properties"]["cible_min"].get("nullable") is True, "étape : cible_min peut être vide")

banc.titre("S2 - Schéma d'un bloc macro de 8 semaines")
g.reinitialiser([g.ok({"plan_title": "t", "macro_strategy": "s", "weeks": []})])
with contextlib.redirect_stdout(io.StringIO()):
    try:
        gc.appeler_gemini_json("p", etiquette="Test", schema=gmp.schema_reponse_macro(8), usage="macro")
    except Exception:  # noqa: BLE001 — seul le schéma envoyé compte ici
        pass
semaines = g.schema_envoye(g.REQUETES[0])["properties"]["weeks"]
egal("exactement 8 semaines", (int(g.cle(semaines, "minItems")), int(g.cle(semaines, "maxItems"))), (8, 8))
egal("champs d'une semaine", g.cle(semaines["items"], "propertyOrdering"),
     ["phase", "is_recovery_week", "target_tss", "focus_nutrition", "brick_session", "coach_rationale", "seances"])
egal("semaine allégée : booléen", semaines["items"]["properties"]["is_recovery_week"]["type"], "BOOLEAN")

banc.titre("R - Relances, essai sans schéma, bascule de modèle")
reussi("R1 503 puis succès (attente d'une minute)", [SATURE, g.ok(REPONSE)],
       [(GEN, True, False)] * 2, [60.0])
reussi("R2 JSON invalide puis succès", [g.ok(INVALIDE), g.ok(REPONSE)], [(GEN, True, False)] * 2, [0.0])
reussi("R3 réponse vide puis succès", [g.ok(""), g.ok(REPONSE)], [(GEN, True, False)] * 2, [0.0])
echoue("R4 réponse tronquée deux fois", [g.ok(INVALIDE, "MAX_TOKENS"), g.ok(INVALIDE, "MAX_TOKENS")],
       [(GEN, True, False)] * 2, [0.0], "réponse tronquée")
reussi("R5 429 par minute, délai suggéré 7 s", [
    g.erreur(429, "RESOURCE_EXHAUSTED", "Quota exceeded for metric: generate_content_free_tier_requests, limit: 10. "
             "Please retry in 6.4s.", [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "7s"}]),
    g.ok(REPONSE)], [(GEN, True, False)] * 2, [7.4])
reussi("R6 429 par minute sans délai", [g.erreur(429, "RESOURCE_EXHAUSTED", "Resource has been exhausted (e.g. check quota)."),
                                        g.ok(REPONSE)], [(GEN, True, False)] * 2, [30.0])
reussi("R7 schéma refusé par l'API : essai sans schéma", [
    g.erreur(400, "INVALID_ARGUMENT", "Invalid JSON payload received. Unknown name \"propertyOrdering\" at "
             "'generation_config.response_schema'"), g.ok(REPONSE)], [(GEN, True, False), (GEN, False, False)], [])
reussi("R8 réseau coupé puis succès", [g.reseau, g.ok(REPONSE)], [(GEN, True, False)] * 2, [60.0])
echoue("R9 503 deux fois, pas de modèle de secours", [SATURE, SATURE], [(GEN, True, False)] * 2, [60.0],
       "temporairement saturé ou injoignable")
echoue("R10 quota journalier : pas de relance", [
    g.erreur(429, "RESOURCE_EXHAUSTED", "Quota exceeded for metric: GenerateRequestsPerDayPerProjectPerModel-FreeTier")],
    [(GEN, True, False)], [], "Quota journalier (RPD)")
echoue("R11 autre erreur 400 : pas de relance", [g.erreur(400, "INVALID_ARGUMENT", "Request contains an invalid argument.")],
       [(GEN, True, False)], [], "400 INVALID_ARGUMENT")
reussi("R12 modèle macro dédié, quota journalier : bascule sur GEMINI_MODEL", [
    g.erreur(429, "RESOURCE_EXHAUSTED", "Quota exceeded: GenerateRequestsPerDayPerProjectPerModel"), g.ok(REPONSE)],
    [(MACRO, True, False), (GEN, True, False)], [], usage="macro", macro=MACRO)
reussi("R13 modèle macro dédié, 503 deux fois : bascule après la relance",
       [g.erreur(503, "UNAVAILABLE", "overloaded"), g.erreur(503, "UNAVAILABLE", "overloaded"), g.ok(REPONSE)],
       [(MACRO, True, False), (MACRO, True, False), (GEN, True, False)], [60.0], usage="macro", macro=MACRO)
reussi("R14 modèle macro introuvable (404) : bascule immédiate", [
    g.erreur(404, "NOT_FOUND", "models/modele-macro is not found for API version v1beta"), g.ok(REPONSE)],
    [(MACRO, True, False), (GEN, True, False)], [], usage="macro", macro=MACRO)
echoue("R15 modèle macro, autre erreur 400 : pas de bascule", [
    g.erreur(400, "INVALID_ARGUMENT", "Request contains an invalid argument.")], [(MACRO, True, False)], [],
    "400 INVALID_ARGUMENT", usage="macro", macro=MACRO)
echoue("R16 modèle dédié identique à GEMINI_MODEL : pas d'appel en double",
       [g.erreur(503, "UNAVAILABLE", "overloaded"), g.erreur(503, "UNAVAILABLE", "overloaded")],
       [(GEN, True, False)] * 2, [60.0], "temporairement saturé", usage="macro", macro=GEN)
reussi("R17 GEMINI_MODEL_HEBDO renseigné", [g.ok(REPONSE)], [(HEBDO, True, False)], [], usage="hebdo", macro=MACRO,
       hebdo=HEBDO)
reussi("R18 clé Vertex (AQ.) refusée côté Gemini : même essai côté Vertex", [
    g.erreur(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key. API_KEY_INVALID"), g.ok(REPONSE)],
    [(GEN, True, False), (GEN, True, True)], [], cle="AQ.cle-de-test")
reussi("R19 appel sans schéma", [g.ok(REPONSE)], [(GEN, False, False)], [], schema=None)
reussi("R21 modèle payant avec clé gratuite (429 limit 0) : bascule immédiate", [
    g.erreur(429, "RESOURCE_EXHAUSTED", "Quota exceeded for metric: generativelanguage.googleapis.com/"
             "generate_content_free_tier_requests, limit: 0, model: gemini-4-neon", [
                 {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
                     {"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                      "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]), g.ok(REPONSE)],
    [(NEON, True, False), (GEN, True, False)], [], usage="macro", macro=NEON)
reussi("R22 modèle payant avec clé gratuite (400 FAILED_PRECONDITION) : bascule immédiate", [
    g.erreur(400, "FAILED_PRECONDITION", "This model is not available on the free tier. Please enable billing."),
    g.ok(REPONSE)], [(NEON, True, False), (GEN, True, False)], [], usage="macro", macro=NEON)
echoue("R23 modèle général en FAILED_PRECONDITION : message sur le modèle", [
    g.erreur(400, "FAILED_PRECONDITION", "User location is not supported for the API use.")], [(GEN, True, False)], [],
    "introuvable ou non autorisé")
egal("R20 choix du modèle sans modèle dédié", {u: gc.modele_gemini(u) for u in ("macro", "hebdo", None)},
     {"macro": GEN, "hebdo": GEN, None: GEN})
config.GEMINI_MODEL_MACRO = MACRO
egal("R20 choix du modèle avec GEMINI_MODEL_MACRO", {u: gc.modele_gemini(u) for u in ("macro", "hebdo", None)},
     {"macro": MACRO, "hebdo": GEN, None: GEN})
config.GEMINI_MODEL_MACRO = ""

banc.titre("B1 - Génération hebdomadaire complète (route du coach)")
SEMAINE = {
    "bilan_semaine": "Semaine régulière.", "points_forts": ["Régularité"], "alertes_fatigue": ["Aucune alerte majeure"],
    "ajustements_cles": ["Volume maintenu"],
    "programme_semaine_suivante": [
        {"jour": "Samedi", "discipline": "Vélo", "duree_min": 180, "distance_km": 80, "volume": "3h",
         "intensite": "Z2", "cible_cardio_allure": "", "consignes": "Sortie longue", "nutrition": "",
         "justification_ecart_excel": "ok", "etapes_garmin": []},
        {"jour": "Dimanche", "discipline": "Natation", "duree_min": 50, "distance_km": 2.0, "volume": "2 000 m",
         "intensite": "Z2", "cible_cardio_allure": "", "consignes": "Technique", "nutrition": "",
         "justification_ecart_excel": "ok",
         "etapes_garmin": [{"type_etape": "echauffement", "description": "400 m", "distance_m": 400, "duree_sec": None,
                            "cible_type": "aucune", "cible_min": None, "cible_max": None},
                           {"type_etape": "repetition", "description": "", "distance_m": None, "duree_sec": None,
                            "cible_type": "aucune", "cible_min": None, "cible_max": None, "repetitions": 6,
                            "etapes": [{"type_etape": "corps", "description": "100 m", "distance_m": 100,
                                        "duree_sec": None, "cible_type": "aucune", "cible_min": None,
                                        "cible_max": None}]}]},
    ],
}
g.reinitialiser([g.ok(SEMAINE)])
with contextlib.redirect_stdout(io.StringIO()):
    plan = r_coach._generer_training_sync(None)
egal("un seul appel Gemini, modèle général avec schéma", appels(), [(GEN, True, False)])
prompt = g.texte_prompt(g.REQUETES[0])
verifier("Essai longue distance" in prompt or "Triathlon d'essai" in prompt, "le prompt contient le profil de l'athlète")
seances = [s for s in plan["programme_semaine_suivante"] if s["discipline"] != "Repos"]
verifier(any(s["discipline"] == "Vélo" for s in seances), "la sortie vélo du samedi est gardée",
         [(s["jour"], s["discipline"]) for s in seances])
natation = next((s for s in seances if s["discipline"] == "Natation"), None)
verifier(natation is not None and natation["etapes_garmin"], "les étapes de la natation sont gardées après validation")
with sqlite3.connect(config.DB_PATH) as c:
    egal("rapport du coach enregistré", c.execute("SELECT COUNT(*) FROM coach_rapports").fetchone()[0], 1)

banc.titre("B2 - Macro-planning complet jusqu'à la course (route), modèle macro dédié")
g.reinitialiser([g.bloc_macro] * 4)
config.GEMINI_MODEL_MACRO = MACRO
with contextlib.redirect_stdout(io.StringIO()):
    xlsx, nom, resume = r_macro._generer_macro_plan_sync(0, None)
config.GEMINI_MODEL_MACRO = ""
egal("3 blocs demandés au modèle macro", appels(), [(MACRO, True, False)] * 3)
egal("semaines par bloc (22 jusqu'à la course)", [g.semaines_demandees(r) for r in g.REQUETES], [8, 8, 6])
verifier(nom.endswith(".xlsx") and xlsx[:2] == b"PK", "classeur Excel produit", nom)
egal("une réponse simulée de trop, non consommée", len(g.SCENARIO), 1)
with sqlite3.connect(config.DB_PATH) as c:
    egal("plan importé : 22 semaines", c.execute("SELECT COUNT(*) FROM planning_macro_hebdo").fetchone()[0], 22)

banc.terminer()
