"""
IA du coach autres que Gemini (services/fournisseurs_ia.py, services/ia_client.py, core/connexions_ia.py) : OpenAI,
Mistral, Claude, OpenRouter, service compatible OpenAI, IA locale (Ollama ou non). Faux serveur HTTP local
(tests/faux_ia.py) et vrai SDK anthropic : ajout et choix des modèles, demandes envoyées, structure imposée, erreurs,
IA de secours, puis génération complète par les routes des deux coachs. Aucun appel réseau extérieur.
"""
import contextlib
import io
import json

import banc

DOSSIER = banc.preparer("ia_fournisseurs", ANTHROPIC_API_KEY="cle-de-l-environnement",
                        ANTHROPIC_BASE_URL="http://127.0.0.1:9/detourne")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

donnees_exemple.creer_base()

import faux_ia as f  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as module_app  # noqa: E402
import services.gemini_macro_planner as gmp  # noqa: E402
import services.prompts as prompts  # noqa: E402
from core import connexions_ia, secrets_locaux  # noqa: E402
from services import fournisseurs_ia, ia_client  # noqa: E402

verifier, egal = banc.verifier, banc.egal
ADRESSE = f.demarrer()
config.GEMINI_API_KEY = ""
client = TestClient(module_app.app, base_url="http://127.0.0.1")
SCH = prompts.SCHEMA_REPONSE_HEBDO
SEANCES = [{"jour": "Samedi", "moment": "matin", "discipline": "Vélo", "duree_min": 180, "distance_km": 80, "volume": "3h",
            "intensite": "Z2", "cible_cardio_allure": "", "consignes": "Sortie longue", "nutrition": "",
            "justification_ecart_excel": "ok",
            "etapes_garmin": [{"type_etape": "corps", "description": "3 h", "distance_m": None, "duree_sec": 10800,
                               "cible_type": "aucune", "cible_min": None, "cible_max": None, "repetitions": None,
                               "etapes": None}]}]
REPONSE = {"bilan_semaine": "ok", "points_forts": [], "alertes_fatigue": [], "ajustements_cles": [],
           "programme_semaine_suivante": SEANCES}


def api(methode, chemin, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        r = client.request(methode, "/api/connexions" + chemin, headers={"Origin": "http://127.0.0.1"}, **kw)
    return r.status_code, r.json()


def etat():
    return api("GET", "")[1]["ia"]


def vider():
    for c in etat()["cles"]:
        api("DELETE", f"/ia/cles/{c['id']}")


def ajouter(fournisseur, modele="", cle="cle-de-test-0123456789", adresse="", nom=""):
    code, data = api("POST", "/ia/cles", json={"fournisseur": fournisseur, "modele": modele, "cle": cle,
                                               "adresse": adresse, "nom": nom})
    if code != 200:
        raise AssertionError(f"ajout {fournisseur} : {code} {data}")
    return data["cle"]["id"]


def seule(*args, **kw):
    """Une seule connexion enregistrée, donc utilisée."""
    vider()
    return ajouter(*args, **kw)


def generer(scenario, scenario_gemini=None, schema=SCH):
    """Un appel du coach : (résultat ou exception, suivi)."""
    f.reinitialiser(scenario)
    g.reinitialiser(scenario_gemini)
    suivi = {}
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            res = ia_client.appeler_ia_json("prompt de test", "Test", 0.25, schema, "hebdo", suivi)
    except Exception as exc:  # noqa: BLE001
        res = exc
    if f.SCENARIO or g.SCENARIO:
        verifier(False, "réponses simulées non consommées", (len(f.SCENARIO), len(g.SCENARIO)))
    return res, suivi


def echoue(nom, scenario, extrait, nb_appels, **kw):
    res, _ = generer(scenario, **kw)
    verifier(isinstance(res, RuntimeError) and extrait in str(res), f"{nom} : erreur claire", repr(res)[:300])
    egal(f"{nom} : nombre d'appels", len(f.GENERATIONS), nb_appels)
    return str(res)


# ---------------------------------------------------------------------------------------------------------------
banc.titre("1. Saisie : adresses et clés")
for fournisseur, saisie, attendu in (
    ("locale", "192.168.1.20", "http://192.168.1.20:11434"),
    ("locale", "xavier:8080", "http://xavier:8080"),
    ("locale", "http://xavier.local:1234/v1/", "http://xavier.local:1234/v1"),
    ("locale", "http://100.90.1.2:11434/api/chat", "http://100.90.1.2:11434"),
    ("locale", "https://xavier.reseau.ts.net", "https://xavier.reseau.ts.net"),
    ("autre", "api.groq.com/openai/v1/chat/completions", "https://api.groq.com/openai/v1"),
):
    egal(f"adresse « {saisie} »", fournisseurs_ia.normaliser_adresse(fournisseur, saisie), attendu)
for fournisseur, saisie in (("autre", "http://api.exemple.com/v1"), ("locale", "http://8.8.8.8:11434"), ("locale", ""),
                            ("locale", "ftp://xavier"), ("autre", "https://u:p@exemple.com"), ("locale", "http://a b")):
    try:
        verifier(False, f"adresse « {saisie} » refusée", fournisseurs_ia.normaliser_adresse(fournisseur, saisie))
    except ValueError as exc:
        verifier(True, f"adresse « {saisie} » refusée : {exc}")
for fournisseur, cle in (("mistral", ""), ("openai", "avec espace 123"), ("inconnu", "abcdefghij"), ("anthropic", "é" * 20)):
    code, data = api("POST", "/ia/modeles", json={"fournisseur": fournisseur, "cle": cle})
    egal(f"saisie refusée ({fournisseur})", code, 400)

banc.titre("2. Vérification des clés et listes de modèles")
CLE = "cle-de-test-0123456789"


def modeles(fournisseur, cle=CLE, adresse=""):
    return api("POST", "/ia/modeles", json={"fournisseur": fournisseur, "cle": cle, "adresse": adresse})


for fournisseur, attendus, conseille in (
    ("openai", ["gpt-6.2-sol", "gpt-6-luna"], "gpt-6.2-sol"),
    ("mistral", ["mistral-large-latest"], "mistral-large-latest"),
    ("anthropic", ["claude-opus-5-5", "claude-haiku-4-5"], "claude-opus-5-5"),
    ("openrouter", ["z/libre:free", "a/payant"], None),
):
    code, data = modeles(fournisseur)
    egal(f"{fournisseur} : modèles utiles", (code, data.get("verifiee"), [m["id"] for m in data.get("modeles", [])]),
         (200, True, attendus))
    egal(f"{fournisseur} : modèle présélectionné", data.get("conseille"), conseille)
    code, data = modeles(fournisseur, "cle-REFUSEE-0123456789")
    verifier(code == 400 and "refuse cette clé" in data["detail"], f"{fournisseur} : clé refusée", (code, data))
code, data = modeles("locale", "", ADRESSE)
egal("Ollama reconnu, sans clé", (code, data["protocole"], [m["libelle"] for m in data["modeles"]]),
     (200, "ollama", ["qwen:8b (8.2B Q4_K_M)", "petit:1b"]))
code, data = modeles("autre", CLE, f"{ADRESSE}/autre")
egal("service compatible OpenAI", (code, [m["id"] for m in data["modeles"]]), (200, ["modele-autre"]))
code, data = modeles("autre", CLE, f"{ADRESSE}/redirige")
verifier(code == 400 and "302" in data["detail"], "redirection refusée", data)
code, data = modeles("locale", "", "127.0.0.1:9")
verifier(code == 200 and data["verifiee"] is None and "Aucune réponse" in data["message"], "machine locale éteinte", data)
verifier(not f.GENERATIONS, "aucune génération pour vérifier une clé")

banc.titre("3. Enregistrement, choix, secours, suppression")
code, data = api("POST", "/ia/cles", json={"fournisseur": "mistral", "cle": CLE})
egal("modèle obligatoire hors Gemini", (code, data["detail"]), (400, "Choisis un modèle."))
ID_M = ajouter("mistral", "mistral-large-latest")
ID_L = ajouter("locale", "petit:1b", "", ADRESSE)
code, data = api("POST", "/ia/cles", json={"fournisseur": "mistral", "cle": CLE, "modele": "mistral-medium-latest"})
ID_M2 = data["cle"]["id"]
e = etat()
egal("noms par défaut", [c["nom"] for c in e["cles"]], ["Mistral", "IA locale", "Mistral 2"])
egal("première ajoutée = utilisée, pas de secours imposé", (e["active"], e["secours"]), (ID_M, None))
code, data = api("POST", "/ia/cles", json={"fournisseur": "mistral", "cle": CLE, "modele": "mistral-large-latest"})
verifier(code == 400 and "déjà enregistrée" in data["detail"], "même clé et même modèle refusés", data)
verifier(CLE not in json.dumps(etat()), "la clé ne revient jamais à l'interface")
code, data = api("PATCH", f"/ia/cles/{ID_L}", json={"modele": "petit:1b"})
verifier("ne lit que 8192 tokens" in data["avertissement"], "contexte trop petit signalé", data["avertissement"])
code, data = api("PATCH", f"/ia/cles/{ID_L}", json={"modele": "qwen:8b", "nom": "Xavier"})
egal("modèle et nom changés", (data["cle"]["modele"], data["cle"]["nom"], data["avertissement"]), ("qwen:8b", "Xavier", ""))
egal("modèle vide refusé", api("PATCH", f"/ia/cles/{ID_L}", json={"modele": " "})[0], 400)
egal("modèles d'une connexion enregistrée", len(api("GET", f"/ia/cles/{ID_L}/modeles")[1]["modeles"]), 2)
egal("l'IA utilisée ne peut pas être son secours", api("POST", f"/ia/cles/{ID_M}/secours")[0], 400)
egal("secours choisi", api("POST", f"/ia/cles/{ID_L}/secours")[1]["ia"]["secours"], ID_L)
e = api("POST", f"/ia/cles/{ID_L}/activer")[1]["ia"]
egal("activer le secours échange les rôles", (e["active"], e["secours"]), (ID_L, ID_M))
egal("secours retiré", api("DELETE", "/ia/secours")[1]["ia"]["secours"], None)
api("POST", f"/ia/cles/{ID_M2}/secours")
code, data = api("DELETE", f"/ia/cles/{ID_L}")
egal("IA utilisée supprimée : le secours prend sa place", (data["relais"]["id"], data["ia"]["active"], data["ia"]["secours"]),
     (ID_M2, ID_M2, None))
vider()
secrets_locaux.enregistrer("gemini_cles", json.dumps({"active": "b", "cles": [
    {"id": "a", "nom": "Perso", "cle": "AIzaA0123456789abcdefghij"}, {"id": "b", "nom": "Pro", "cle": "AIzaB0123456789abcdefghij"}]}))
e = etat()
egal("clés Gemini de la version précédente reprises", ([(c["nom"], c["fournisseur"], c["active"]) for c in e["cles"]], e["secours"]),
     ([("Perso", "gemini", False), ("Pro", "gemini", True)], None))
egal("ancien emplacement vidé", secrets_locaux.lire("gemini_cles"), None)
vider()
egal("sans IA : non configurée", etat()["configuree"], False)
res, _ = generer([])
verifier("Aucune IA n'est connectée" in str(res), "génération sans IA : message clair", repr(res))

banc.titre("4. Demande envoyée à chaque fournisseur")


def schema_strict(s, chemin="racine") -> list[str]:
    """Règles communes à OpenAI et Claude : objets fermés, tous les champs obligatoires."""
    erreurs = []
    genres = s["type"] if isinstance(s["type"], list) else [s["type"]]
    if "object" in genres:
        if s.get("additionalProperties") is not False or s.get("required") != list(s["properties"]):
            erreurs.append(chemin)
        for k, v in s["properties"].items():
            erreurs += schema_strict(v, f"{chemin}.{k}")
    if "array" in genres:
        erreurs += schema_strict(s["items"], chemin + "[]")
    return erreurs


strict = ia_client.schema_json(SCH)
egal("schéma strict (hebdo)", schema_strict(strict), [])
egal("schéma strict (macro)", schema_strict(ia_client.schema_json(gmp.schema_reponse_macro(8))), [])
etape = strict["properties"]["programme_semaine_suivante"]["items"]["properties"]["etapes_garmin"]["items"]["properties"]
egal("champs facultatifs : null accepté", (etape["repetitions"]["type"], etape["etapes"]["type"]),
     (["integer", "null"], ["array", "null"]))
unions = json.dumps(strict).count('"null"]')
verifier(unions <= 16, "unions sous la limite de Claude (16)", unions)
semaines = [ia_client.schema_json(gmp.schema_reponse_macro(8), b)["properties"]["weeks"] for b in (True, False)]
egal("tailles de liste : gardées, ou retirées pour Claude", [("minItems" in s, "maxItems" in s) for s in semaines],
     [(True, True), (False, False)])

for fournisseur, modele, avec_temperature in (("openai", "gpt-6.2-sol", False), ("mistral", "mistral-large-latest", True),
                                              ("openrouter", "z/libre:free", True)):
    seule(fournisseur, modele)
    res, suivi = generer([f.ok(REPONSE)])
    verifier(isinstance(res, dict) and res["bilan_semaine"] == "ok", f"{fournisseur} : réponse obtenue", repr(res)[:200])
    envoi = f.GENERATIONS[0]
    egal(f"{fournisseur} : adresse, clé, modèle", (envoi["chemin"], envoi["cle"], envoi["corps"]["model"]),
         (f"/{fournisseur}/chat/completions", CLE, modele))
    rf = envoi["corps"]["response_format"]
    egal(f"{fournisseur} : structure imposée", (rf["type"], rf["json_schema"]["strict"], rf["json_schema"]["schema"]),
         ("json_schema", True, strict))
    egal(f"{fournisseur} : température", "temperature" in envoi["corps"], avec_temperature)
    egal(f"{fournisseur} : suivi", (suivi["fournisseur"], suivi["modele"], "secours_de" in suivi), (fournisseur, modele, False))

seule("anthropic", "claude-opus-5-5")
res, suivi = generer([f.ok(REPONSE)])
verifier(isinstance(res, dict) and res["bilan_semaine"] == "ok", "Claude : réponse obtenue (flux)", repr(res)[:300])
envoi = f.GENERATIONS[0]
egal("Claude : clé saisie, jamais celle de l'environnement", envoi["cle"], CLE)
corps = envoi["corps"]
egal("Claude : structure imposée", (corps["output_config"]["format"]["type"], schema_strict(corps["output_config"]["format"]["schema"])),
     ("json_schema", []))
egal("Claude : réglages", (corps["stream"], corps["max_tokens"], "temperature" in corps, corps["fallbacks"], envoi["beta"]),
     (True, 32000, False, "default", ia_client.BETA_REPLI_CLAUDE))
seule("anthropic", "claude-haiku-4-5")
generer([f.ok(REPONSE)])
egal("Claude Haiku 4.5 : sans repli côté serveur", ("fallbacks" in f.GENERATIONS[0]["corps"], f.GENERATIONS[0]["beta"]), (False, None))

ID_OLLAMA = seule("locale", "qwen:8b", "", ADRESSE)
res, suivi = generer([f.ok(REPONSE)])
envoi = f.GENERATIONS[0]
egal("Ollama : API native, sans clé", (envoi["chemin"], envoi["cle"]), ("/api/chat", ""))
verifier(envoi["corps"]["options"]["num_ctx"] >= 20480 and envoi["corps"]["format"] == strict and envoi["corps"]["stream"] is False,
         "Ollama : contexte assez grand et structure imposée", envoi["corps"]["options"])
f.reinitialiser([f.ok(REPONSE)])
with contextlib.redirect_stdout(io.StringIO()):
    ia_client.appeler_ia_json("x" * 60000, schema=SCH)
verifier(f.GENERATIONS[0]["corps"]["options"]["num_ctx"] >= 60000 / 3 + 12288, "Ollama : le contexte suit la longueur de la demande",
         f.GENERATIONS[0]["corps"]["options"])
f.reinitialiser([f.ok({"reponse": "pret"}, tokens=90, duree_ns=20_000_000_000)])
code, data = api("POST", f"/ia/cles/{ID_OLLAMA}/essayer")
verifier(code == 200 and "4,5 tokens par seconde" in data["message"] and "19 min" in data["message"], "essai : vitesse mesurée", data)

seule("autre", "modele-autre", adresse=f"{ADRESSE}/autre")
res, _ = generer([f.ok(REPONSE)])
egal("autre service : adresse saisie", f.GENERATIONS[0]["chemin"], "/autre/chat/completions")

banc.titre("5. Réponses et erreurs")
seule("mistral", "mistral-large-latest")
res, _ = generer([f.ok([{"type": "thinking", "thinking": [{"type": "text", "text": "{"}]}, {"type": "text", "text": json.dumps(REPONSE)}])])
verifier(isinstance(res, dict), "réponse en morceaux (réflexion ignorée)", repr(res)[:200])
res, _ = generer([f.ok("<think>si {x} alors</think>```json\n" + json.dumps(REPONSE) + "\n```")])
verifier(isinstance(res, dict), "réflexion écrite dans le texte ignorée", repr(res)[:200])
for nom, rep in (("JSON invalide", f.ok('{"bilan')), ("réponse vide", f.ok("")), ("champ absent", f.ok({"bilan_semaine": "ok"})),
                 ("programme vide", f.ok({**REPONSE, "programme_semaine_suivante": []}))):
    res, _ = generer([rep, f.ok(REPONSE)])
    egal(f"{nom} : une relance", (isinstance(res, dict), len(f.GENERATIONS)), (True, 2))
g.PAUSES.clear()
res, _ = generer([f.erreur(503, "overloaded"), f.ok(REPONSE)])
egal("503 : relance après 15 s", (isinstance(res, dict), g.PAUSES), (True, [15.0]))
res, _ = generer([f.erreur(429, "Rate limit", {"Retry-After": "7"}), f.ok(REPONSE)])
egal("429 : délai du service respecté", (isinstance(res, dict), g.PAUSES), (True, [7.0]))
res, _ = generer([f.erreur(400, "Invalid schema for response_format"), f.ok(REPONSE)])
egal("structure refusée : essai sans elle", ["response_format" in x["corps"] for x in f.GENERATIONS], [True, False])
res, _ = generer([f.erreur(400, "Unsupported value: 'temperature' does not support 0.25"), f.ok(REPONSE)])
egal("température refusée : retirée", ["temperature" in x["corps"] for x in f.GENERATIONS], [True, False])
echoue("tronquée deux fois", [f.ok('{"b', "length")] * 2, "réponse tronquée", 2)
echoue("503 deux fois", [f.erreur(503, "overloaded")] * 2, "même après une relance automatique", 2)
echoue("crédit épuisé", [f.erreur(429, "You exceeded your current quota, please check your plan and billing details.",
                                  code="insufficient_quota")], "Crédit épuisé", 1)
echoue("paiement requis", [f.erreur(402, "Insufficient credits")], "Crédit épuisé", 1)
echoue("quota du jour", [f.erreur(429, "Rate limit exceeded: free-models-per-day")], "Quota du jour épuisé", 1)
echoue("modèle inconnu", [f.erreur(404, "model not found")], "introuvable ou non autorisé", 1)
echoue("demande trop longue", [f.erreur(400, "This model's maximum context length is 8192 tokens")], "trop longue", 1)
echoue("refus", [f.ok(None, refus="non")], "a refusé de répondre", 1)
echoue("erreur dans une réponse 200", [f.brut({"error": {"code": 402, "message": "no credits"}})], "Crédit épuisé", 1)
message = echoue("clé refusée, citée par le service", [f.erreur(401, f"Incorrect API key provided: {CLE}")], "Clé refusée", 1)
verifier(CLE not in message and "Connexions" in message, "la clé n'apparaît jamais dans un message", message)
seule("anthropic", "claude-opus-5-5")
echoue("Claude : crédit épuisé", [f.erreur(400, "Your credit balance is too low to access the Anthropic API.")], "Crédit épuisé", 1)
echoue("Claude : refus", [f.ok("", "refusal")], "a refusé de répondre", 1)
res, _ = generer([f.ok("", erreur_flux=True), f.ok(REPONSE)])
egal("Claude : surcharge pendant la réponse, relance", (isinstance(res, dict), len(f.GENERATIONS)), (True, 2))
seule("locale", "qwen:8b", "", ADRESSE)
echoue("IA locale : mémoire", [f.erreur(500, "model requires more system memory (9 GiB) than is available")], "pas assez de mémoire", 1)
seule("locale", "qwen:8b", "", "127.0.0.1:9")
g.PAUSES.clear()
echoue("IA locale éteinte", [], "ne répond pas à l'adresse http://127.0.0.1:9", 0)
egal("IA locale éteinte : pas d'attente inutile", g.PAUSES, [])

banc.titre("6. IA de secours")
CLE_G = "AIzaTEST0123456789abcdefghij"
vider()
with contextlib.redirect_stdout(io.StringIO()):
    ID_G = connexions_ia.ajouter(CLE_G, "Gemini perso")["id"]
ID_M = ajouter("mistral", "mistral-large-latest")
SATURE = g.erreur(503, "UNAVAILABLE", "The model is overloaded.")
res, suivi = generer([], [g.ok(REPONSE)])
egal("Gemini répond : lui seul est appelé", (suivi["nom"], suivi["modele"], len(f.GENERATIONS)), ("Gemini perso", "modele-general", 0))
api("POST", f"/ia/cles/{ID_M}/secours")
g.PAUSES.clear()
res, suivi = generer([f.ok(REPONSE)], [SATURE])
egal("Gemini en 503 : Mistral répond aussitôt", (isinstance(res, dict), suivi.get("nom"), suivi.get("secours_de"), g.PAUSES),
     (True, "Mistral", "Gemini perso", []))
res, suivi = generer([f.ok(REPONSE)], [g.erreur(429, "RESOURCE_EXHAUSTED", "Quota exceeded: GenerateRequestsPerDayPerProjectPerModel")])
egal("quota du jour de Gemini : Mistral répond", (isinstance(res, dict), suivi.get("secours_de")), (True, "Gemini perso"))
res, _ = generer([], [g.erreur(400, "INVALID_ARGUMENT", "API key not valid. API_KEY_INVALID")])
verifier("refusée par Google" in str(res) and not f.GENERATIONS, "clé Gemini refusée : signalée, pas de relais silencieux", repr(res))
res, _ = generer([f.erreur(402, "no credit")], [SATURE])
verifier("« Gemini perso » n'a pas pu répondre (en panne" in str(res) and "Crédit épuisé" in str(res), "les deux échouent : message complet", repr(res))
api("POST", f"/ia/cles/{ID_M}/activer")
res, suivi = generer([f.erreur(503, "overloaded")], [g.ok(REPONSE)])
egal("sens inverse : Mistral en panne, Gemini répond", (suivi.get("nom"), suivi.get("secours_de")), ("Gemini perso", "Mistral"))

banc.titre("7. Programmes complets par les routes")
api("POST", f"/ia/cles/{ID_G}/activer")
f.reinitialiser([f.ok(REPONSE)])
g.reinitialiser([SATURE])
with contextlib.redirect_stdout(io.StringIO()):
    r = client.post("/api/generer-training", headers={"Origin": "http://127.0.0.1"})
plan = r.json().get("plan", {})
egal("semaine générée par le secours, IA enregistrée avec le plan", (r.status_code, plan.get("ia")),
     (200, {"modele": "mistral-large-latest", "nom": "Mistral", "fournisseur": "mistral", "secours_de": "Gemini perso"}))
velo = [s for s in plan["programme_semaine_suivante"] if s["discipline"] == "Vélo"]
verifier(velo and velo[0]["etapes_garmin"][0]["duree_sec"] == 10800, "séance et étapes gardées", velo)
contenu = json.loads(client.get("/api/dashboard").json()["rapport"]["contenu"])
egal("IA relue sur le tableau de bord", contenu["ia"]["nom"], "Mistral")


def bloc(corps):
    """Bloc macro : 8 semaines, comme Claude ou Mistral le rendraient avec la structure demandée."""
    s = corps.get("response_format", {}).get("json_schema", {}).get("schema") or corps["output_config"]["format"]["schema"]
    n = s["properties"]["weeks"].get("minItems", 8)
    semaine = {"phase": "Base", "is_recovery_week": False, "target_tss": 450, "focus_nutrition": "", "brick_session": "Aucune",
               "coach_rationale": "r", "seances": [{**x, "moment": "libre"} for x in g.SEANCES_MACRO]}
    return f.ok({"plan_title": "Plan", "macro_strategy": "S", "weeks": [semaine] * n})


for fournisseur, modele in (("mistral", "mistral-large-latest"), ("anthropic", "claude-opus-5-5")):
    seule(fournisseur, modele)
    f.reinitialiser([bloc, bloc])
    with contextlib.redirect_stdout(io.StringIO()):
        r = client.post("/api/macro-plan/export-xlsx?weeks=12", headers={"Origin": "http://127.0.0.1"})
    verifier(r.status_code == 200 and r.content[:2] == b"PK" and modele in r.headers.get("X-Macro-IA", ""),
             f"macro-planning de 12 semaines avec {fournisseur}", (r.status_code, r.text[:300] if r.status_code != 200 else dict(r.headers)))
    egal(f"{fournisseur} : deux blocs", len(f.GENERATIONS), 2)

banc.terminer()
