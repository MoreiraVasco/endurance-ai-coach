"""
Avancement des générations affiché par l'interface (services/progression.py, GET /api/progression/{id}) : étapes en
phrases simples, imprévus (IA saturée, relance, compte à rebours), barre des semaines du macro-planning, détail
technique (lignes de la console), fin réussie ou en échec. Routes complètes du coach macro et du coach hebdomadaire,
vrai SDK google-genai avec la couche HTTP simulée, base d'exemple ; un vrai serveur pour la lecture pendant l'attente.
"""
import asyncio
import contextlib
import io
import json
import threading
import urllib.error
import urllib.request

import banc

DOSSIER = banc.preparer("progression")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

from fastapi import HTTPException  # noqa: E402

import routers.coach as r_coach  # noqa: E402
import routers.macro_plan as r_macro  # noqa: E402
from services import progression  # noqa: E402

verifier, egal = banc.verifier, banc.egal
PID = EXEMPLE["profil_id"]

SATURE = g.erreur(
    503, "UNAVAILABLE",
    "This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.",
)


def bloc_macro(req):
    """Réponse Gemini d'un bloc : exactement le nombre de semaines imposé par le schéma (minItems)."""
    n = int(g.cle(g.schema_envoye({"corps": req})["properties"]["weeks"], "minItems"))
    seances = [
        {"jour": "Lundi", "discipline": "Natation", "duree_min": 50, "distance_km": 2.0, "volume": "2 000 m",
         "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Technique", "nutrition": ""},
        {"jour": "Samedi", "discipline": "Course à pied", "duree_min": 60, "distance_km": 10, "volume": "10 km",
         "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Footing", "nutrition": ""},
    ]
    semaines = [{"phase": "Base", "is_recovery_week": False, "target_tss": 400, "focus_nutrition": "",
                 "brick_session": "Aucune", "coach_rationale": "r", "seances": seances} for _ in range(n)]
    return g.ok({"plan_title": "Plan test", "macro_strategy": "Stratégie", "weeks": semaines})(req)


def seance_hebdo(jour, discipline, duree, km, volume):
    return {"jour": jour, "discipline": discipline, "duree_min": duree, "distance_km": km, "volume": volume,
            "intensite": "Z2", "cible_cardio_allure": "", "consignes": "Endurance", "nutrition": "",
            "justification_ecart_excel": "", "etapes_garmin": []}


REPONSE_HEBDO = {
    "bilan_semaine": "Semaine régulière.", "points_forts": [], "alertes_fatigue": [], "ajustements_cles": [],
    "programme_semaine_suivante": [
        seance_hebdo("Samedi", "Vélo", 120, 50, "2h"),
        seance_hebdo("Dimanche", "Course à pied", 60, 10, "10 km"),
    ],
}

CAPTURES: list[dict] = []


def capturer(identifiant: str, reponse):
    """Réponse simulée qui note d'abord l'avancement vu par l'interface au moment de l'appel à l'IA."""
    def f(req):
        CAPTURES.append(progression.lire(identifiant))
        return reponse(req)
    return f


def textes(etat: dict) -> list[str]:
    return [e["texte"] for e in etat.get("etapes", [])]


def etape_contenant(etat: dict, morceau: str) -> dict | None:
    return next((e for e in etat.get("etapes", []) if morceau in e["texte"]), None)


def silencieux(coroutine):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return asyncio.run(coroutine)


# ---------------------------------------------------------------------------------------------------------------
banc.titre("A - Module seul : sans suivi rien n'est noté, un suivi garde ses étapes et sa fin")
avant = dict(progression._SUIVIS)
with contextlib.redirect_stdout(io.StringIO()) as sortie:
    progression.etape("ignorée")
    progression.alerter("ignorée", 10)
    progression.journal("ligne console", 42)
egal("A1 sans suivi : aucun suivi créé", progression._SUIVIS, avant)
egal("A2 journal() écrit toujours dans la console", sortie.getvalue(), "ligne console 42\n")
egal("A3 identifiant inconnu", progression.lire("inconnu-123"), {"connu": False})

with contextlib.redirect_stdout(io.StringIO()):
    with progression.suivre("essai-module-1", "Essai"):
        progression.etape("Première étape")
        progression.preciser("en attente", 30)
        e = progression.lire("essai-module-1")["etapes"][0]
        verifier(e["etat"] == "en_cours" and 29 <= e["reste_sec"] <= 30, "A4 étape en cours avec compte à rebours", e)
        progression.alerter("Imprévu", 60)
        a = progression.lire("essai-module-1")["etapes"][0]["alertes"]
        verifier(len(a) == 1 and a[0]["texte"] == "Imprévu" and 59 <= a[0]["reste_sec"] <= 60,
                 "A4b imprévu rattaché à l'étape en cours, avec son compte à rebours", a)
        progression.avancer(3, 10, "semaines")
        progression.journal("[Détail] ligne technique")
        progression.etape("Deuxième étape")
etat = progression.lire("essai-module-1")
egal("A5 étapes dans l'ordre", textes(etat), ["Première étape", "Deuxième étape"])
egal("A6 états à la fin", [e["etat"] for e in etat["etapes"]], ["fait", "fait"])
egal("A6b imprévu gardé sous son étape, sans compte à rebours une fois l'étape finie", etat["etapes"][0]["alertes"],
     [{"texte": "Imprévu", "reste_sec": None}])
egal("A7 fin réussie, avancement, détail", (etat["etat"], etat["avancement"], etat["detail"]),
     ("termine", {"fait": 3, "total": 10, "unite": "semaines"}, ["[Détail] ligne technique"]))
verifier(etat["etapes"][0]["reste_sec"] is None, "A8 compte à rebours retiré d'une étape terminée", etat["etapes"][0])

try:
    with progression.suivre("essai-module-2", "Essai"):
        progression.etape("Étape qui échoue")
        raise HTTPException(status_code=500, detail="Message clair pour l'interface")
except HTTPException:
    pass
etat = progression.lire("essai-module-2")
egal("A9 échec : message de l'erreur et étape en échec", (etat["etat"], etat["message"], etat["etapes"][0]["etat"]),
     ("echec", "Message clair pour l'interface", "echec"))
verifier(progression._SUIVI_COURANT.get() is None, "A10 plus de suivi courant après le bloc")

with contextlib.redirect_stdout(io.StringIO()):
    for i in range(progression.MAX_SUIVIS + 5):
        with progression.suivre(f"essai-nombre-{i:03d}", "Essai"):
            pass
verifier(len(progression._SUIVIS) <= progression.MAX_SUIVIS, "A11 au plus MAX_SUIVIS suivis gardés",
         len(progression._SUIVIS))

# ---------------------------------------------------------------------------------------------------------------
banc.titre("B - Macro-planning de 12 semaines : Google saturé au 1er bloc, relance réussie")
ID = "macro-reussi-0001"
CAPTURES.clear()
g.reinitialiser([capturer(ID, SATURE), capturer(ID, bloc_macro), capturer(ID, bloc_macro)])
reponse = silencieux(r_macro.export_macro_planning_excel(weeks=12, profile_id=PID, suivi=ID))
egal("B1 HTTP 200", reponse.status_code, 200)
etat = progression.lire(ID)
print("   étapes :", textes(etat))

premier = CAPTURES[0]
en_cours = [e for e in premier["etapes"] if e["etat"] == "en_cours"]
verifier(premier["etat"] == "en_cours" and len(en_cours) == 1 and en_cours[0]["texte"].startswith("Semaines 1 à 8 sur 12"),
         "B2 pendant l'appel : une seule étape en cours, le 1er bloc", premier["etapes"])
verifier("Demande envoyée à Gemini (modele-general)" in en_cours[0]["precision"],
         "B3 précision : demande envoyée, en attente de la réponse", en_cours[0])
egal("B4 barre au départ", premier["avancement"], {"fait": 0, "total": 12, "unite": "semaines"})

relance = CAPTURES[1]
bloc1 = next(e for e in relance["etapes"] if e["etat"] == "en_cours")
alerte = (bloc1["alertes"] or [{}])[0]
verifier(bloc1["texte"].startswith("Semaines 1 à 8") and len(bloc1["alertes"]) == 1
         and alerte["texte"].startswith("Gemini ne répond pas (saturation ou réseau)")
         and 55 <= (alerte["reste_sec"] or 0) <= 60,
         "B5 saturation affichée sous le 1er bloc, avec compte à rebours d'une minute", bloc1)
precision = bloc1["precision"]
verifier(precision.startswith("Nouvel essai envoyé à Gemini"), "B6 précision : nouvel essai", precision)
egal("B7 barre après le 1er bloc", CAPTURES[2]["avancement"]["fait"], 8)

egal("B8 génération terminée", (etat["etat"], etat["message"]), ("termine", ""))
egal("B9 barre complète", etat["avancement"], {"fait": 12, "total": 12, "unite": "semaines"})
verifier(not [e for e in etat["etapes"] if e["etat"] == "en_cours"], "B10 plus aucune étape en cours", etat["etapes"])
for morceau in ("Lecture de ton profil", "Point de départ", "Thèmes des", "Semaines 1 à 8 sur 12 obtenues",
                "Semaines 9 à 12 sur 12 obtenues", "Création du fichier Excel"):
    verifier(etape_contenant(etat, morceau), f"B11 étape « {morceau} »", textes(etat))
verifier("par l'application" in etape_contenant(etat, "Thèmes des")["texte"],
         "B12 thèmes : l'application a choisi (réponse simulée inutilisable)", etape_contenant(etat, "Thèmes des"))
verifier(etape_contenant(etat, "Semaines 1 à 8 sur 12 obtenues")["precision"].startswith("Réponse reçue de Gemini"),
         "B13 bloc terminé : la précision dit qui a répondu", etape_contenant(etat, "Semaines 1 à 8"))
detail = "\n".join(etat["detail"])
verifier("Appel Gemini (Macro S01..S08/12)" in detail and "relance automatique dans 60 s" in detail
         and "[Macro] Structure de saison" in detail, "B14 détail technique : lignes de la console", detail[:500])

# ---------------------------------------------------------------------------------------------------------------
banc.titre("C - Macro-planning en échec : Google saturé, même après la relance")
ID = "macro-echec-0001"
g.reinitialiser([SATURE, SATURE])
statut, message = None, ""
try:
    silencieux(r_macro.export_macro_planning_excel(weeks=8, profile_id=PID, suivi=ID))
except HTTPException as exc:
    statut, message = exc.status_code, str(exc.detail)
egal("C1 HTTP 500", statut, 500)
etat = progression.lire(ID)
egal("C2 échec, avec le message affiché par l'application", (etat["etat"], etat["message"]), ("echec", message))
bloc = etape_contenant(etat, "Semaines 1 à 8")
verifier(bloc and bloc["etat"] == "echec" and bloc["precision"].startswith("Pas de réponse utilisable de Gemini"),
         "C3 l'étape du bloc est en échec, sans « en attente » périmé", bloc)
egal("C4 barre à 0", etat["avancement"]["fait"], 0)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("D - Programme de la semaine")
ID = "hebdo-reussi-0001"
g.reinitialiser([g.ok(REPONSE_HEBDO)])
resultat = silencieux(r_coach.generer_training(etat_forme=None, suivi=ID))
egal("D1 programme généré", resultat["status"], "ok")
etat = progression.lire(ID)
print("   étapes :", textes(etat))
egal("D2 génération terminée", etat["etat"], "termine")
for morceau in ("Lecture de ton profil et de ta semaine", "Programme de la semaine du", "Vérification des séances",
                "Enregistrement du programme"):
    verifier(etape_contenant(etat, morceau), f"D3 étape « {morceau} »", textes(etat))
verifier(etape_contenant(etat, "Programme de la semaine du")["precision"].startswith("Réponse reçue de Gemini"),
         "D4 précision de l'appel à l'IA", etape_contenant(etat, "Programme de la semaine du"))
verifier(not etat["avancement"], "D5 pas de barre pour le programme de la semaine", etat["avancement"])

nb_avant = len(progression._SUIVIS)
g.reinitialiser([g.ok(REPONSE_HEBDO)])
silencieux(r_coach.generer_training(etat_forme=None))
egal("D6 sans identifiant : génération normale, aucun suivi créé", len(progression._SUIVIS), nb_avant)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("E - Vrai serveur : l'avancement se lit pendant que la génération attend l'IA")
PORT = banc.port_libre()
banc.demarrer_serveur_appli(PORT)
BASE = f"http://127.0.0.1:{PORT}"


def lire_http(chemin: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(BASE + chemin, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, {}


egal("E1 identifiant mal formé refusé", lire_http("/api/progression/pas%20bon")[0], 422)
egal("E2 identifiant inconnu", lire_http("/api/progression/inconnu-0000"), (200, {"connu": False}))

ID = "hebdo-serveur-0001"
ia_appelee, liberer = threading.Event(), threading.Event()


def ia_lente(req):
    ia_appelee.set()
    liberer.wait(20)
    return g.ok(REPONSE_HEBDO)(req)


g.reinitialiser([ia_lente])
reponse_post: dict = {}


def poster():
    requete = urllib.request.Request(f"{BASE}/api/generer-training?suivi={ID}", data=b"", method="POST")
    with urllib.request.urlopen(requete, timeout=30) as r:
        reponse_post["statut"] = r.status


fil = threading.Thread(target=poster, daemon=True)
fil.start()
verifier(ia_appelee.wait(20), "E3 la génération a atteint l'appel à l'IA")
statut, pendant = lire_http(f"/api/progression/{ID}")
en_cours = [e for e in pendant.get("etapes", []) if e["etat"] == "en_cours"]
verifier(statut == 200 and pendant.get("etat") == "en_cours" and en_cours
         and en_cours[0]["texte"].startswith("Programme de la semaine du")
         and "en attente de sa réponse" in en_cours[0]["precision"],
         "E4 lu par HTTP pendant l'attente : étape et précision en cours", pendant)
liberer.set()
fil.join(30)
egal("E5 génération terminée", reponse_post.get("statut"), 200)
egal("E6 état final lu par HTTP", lire_http(f"/api/progression/{ID}")[1].get("etat"), "termine")

banc.terminer()
