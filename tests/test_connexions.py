"""
Essai des connexions saisies sur le site : clé API Gemini (fenêtre ⚙) et compte Garmin (fenêtre ⌚, code de
validation compris), sans aucun appel réseau extérieur : base d'exemple fabriquée, dossiers de jetons et de secrets dans le
dossier d'essai, faux Garmin et faux Google, toute connexion hors de 127.0.0.1 refusée. Le fichier .env du projet
n'est pas lu (variables vidées avant l'import de config).
"""
import json
import os
import sys
import threading
import time
import types as pytypes

import banc

DOSSIER = banc.preparer("connexions")
ESSAI = str(DOSSIER)
BASE = str(DOSSIER / "essai.db")
DOSSIER_GARMIN = str(DOSSIER / "garmin_jetons")
DOSSIER_SECRETS = str(DOSSIER / "connexions")

import donnees_exemple  # noqa: E402

donnees_exemple.creer_base()

from garminconnect import (  # noqa: E402
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

import config  # noqa: E402

assert config.DB_PATH == BASE and config.GARMIN_TOKEN_DIR == DOSSIER_GARMIN and config.CONNEXIONS_DIR == DOSSIER_SECRETS
assert not config.GEMINI_API_KEY and not config.GARMIN_EMAIL and not config.GARMIN_PASSWORD, "le .env a été lu"

from google import genai  # noqa: E402,PLC0415
import services.gemini_client as gc  # noqa: E402,PLC0415
import services.garmin_service as gs  # noqa: E402
from core import secrets_locaux  # noqa: E402


# ------------------------------------------------------------------ faux Garmin
class Scenario:
    def __init__(self):
        self.reinitialiser()

    def reinitialiser(self):
        self.mfa = False
        self.erreur_login = None
        self.erreur_code = None
        self.code_valide = "123456"
        self.session = "valide"
        self.instances = []
        self.journal = []


SC = Scenario()


class FauxClientGarmin:
    def __init__(self):
        self._mfa_pending = False

    def dump(self, chemin):
        os.makedirs(chemin, exist_ok=True)
        with open(os.path.join(chemin, "garmin_tokens.json"), "w", encoding="utf-8") as f:
            f.write('{"faux": "jetons"}')
        SC.journal.append("dump")

    def resume_login(self, etat_client, code):
        SC.journal.append(f"code:{code}")
        if SC.erreur_code is not None:
            raise SC.erreur_code
        if code != SC.code_valide:
            raise GarminConnectAuthenticationError(
                "MFA verification failed: ['https://sso.garmin.com/portal/api/mfa/verifyCode: INVALID_MFA_CODE']"
            )
        return None, None


class FauxGarmin:
    def __init__(self, email=None, password=None, is_cn=False, prompt_mfa=None, return_on_mfa=False, **kw):
        self.username, self.password, self.return_on_mfa = email, password, return_on_mfa
        self.client = FauxClientGarmin()
        SC.instances.append(self)

    def login(self, tokenstore=None):
        if tokenstore:
            if os.path.isfile(os.path.join(tokenstore, "garmin_tokens.json")):
                if SC.session == "expiree":
                    raise GarminConnectAuthenticationError("Failed to retrieve user settings")
                if SC.session == "reseau":
                    raise GarminConnectConnectionError("Login failed: timeout")
                SC.journal.append("login_jetons")
                return None, None
        if not self.username or not self.password:
            raise GarminConnectAuthenticationError("Username and password are required")
        if SC.erreur_login is not None:
            raise SC.erreur_login
        SC.journal.append("login_identifiants")
        if SC.mfa and self.return_on_mfa:
            return "needs_mfa", {"flow": "portal", "faux": True}
        return None, None

    # Synchro : aucune activité, aucune donnée de récupération
    def get_activities_by_date(self, debut, fin):
        SC.journal.append("activites")
        return []

    def get_rhr_day(self, jour):
        return {}

    def get_hrv_data(self, jour):
        return {}

    def get_sleep_data(self, jour):
        return {}

    def get_training_readiness(self, jour):
        return []


gs.Garmin = FauxGarmin


# ------------------------------------------------------------------ faux Google (Gemini)
class ErreurGoogle(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


CLES_VUES: list[str] = []
APPELS_GENERATION: list[str] = []
MESSAGE_CLE_REFUSEE = (
    "400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'API key not valid. Please pass a valid API key.', "
    "'status': 'INVALID_ARGUMENT', 'details': [{'reason': 'API_KEY_INVALID'}]}}"
)
MESSAGE_QUOTA_JOUR = (
    "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota.', "
    "'status': 'RESOURCE_EXHAUSTED', 'details': [{'violations': [{'quotaId': "
    "'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}]}]}}"
)


class FauxModeles:
    def __init__(self, cle):
        self.cle = cle

    def list(self, config=None):
        if self.cle.startswith("AIzaREFUSEE") or self.cle.startswith("AQ."):
            raise ErreurGoogle(MESSAGE_CLE_REFUSEE, 400)
        if self.cle.startswith("AIzaRESEAU"):
            raise ConnectionError("réseau indisponible")
        return iter([pytypes.SimpleNamespace(name="models/faux")])

    def generate_content(self, model=None, contents=None, config=None):
        APPELS_GENERATION.append(self.cle)
        if self.cle.startswith("AIzaREVOQUEE"):
            raise ErreurGoogle(MESSAGE_CLE_REFUSEE, 400)
        if self.cle.startswith("AIzaQUOTA"):
            raise ErreurGoogle(MESSAGE_QUOTA_JOUR, 429)
        return pytypes.SimpleNamespace(text='{"ok": true}', candidates=[])


class FauxClientGemini:
    def __init__(self, api_key=None, vertexai=False, http_options=None, **kw):
        CLES_VUES.append(api_key)
        self.models = FauxModeles(api_key or "")


genai.Client = FauxClientGemini
gc.INTERVALLE_MIN_RPM_SEC = 0
gc._pause = lambda secondes: None

import requests  # noqa: E402
import uvicorn  # noqa: E402

import app  # noqa: E402

PORT = banc.port_libre()
serveur_app = banc.demarrer_serveur_appli(PORT)
API = f"http://127.0.0.1:{PORT}"



verifier = banc.verifier

def appel(methode, chemin, **kw):
    r = requests.request(methode, API + chemin, timeout=60, **kw)
    try:
        return r.status_code, r.json(), r.text
    except ValueError:
        return r.status_code, r.text, r.text


def contenu_secrets() -> str:
    chemin = os.path.join(DOSSIER_SECRETS, "secrets.json")
    return open(chemin, encoding="utf-8").read() if os.path.isfile(chemin) else ""


FICHIER_JETONS = os.path.join(DOSSIER_GARMIN, "garmin_tokens.json")
CLE_BONNE = "AIzaBONNEcleDeTest0123456789abcdWXYZ"
CLE_ENV = "AIzaENVcleDuFichierEnv0123456789zz"
EMAIL = "athlete@exemple.fr"
SEANCE = {"discipline": "Course à pied", "jour": "Lundi", "volume": "45 min", "consignes": "Footing Z2", "etapes_garmin": []}

# ============================================================================ 1. coffre de secrets (DPAPI)
print("\n1. Coffre de secrets local")
secrets_locaux.enregistrer("essai", "valeur-secrète-ÉÀ")
brut = contenu_secrets()
verifier(secrets_locaux.lire("essai") == "valeur-secrète-ÉÀ", "relecture identique (accents compris)")
verifier("valeur-secrète" not in brut and '"protection": "dpapi"' in brut, "valeur chiffrée par DPAPI dans le fichier")
contenu = json.loads(brut)
contenu["essai"]["valeur"] = "AAAA" + contenu["essai"]["valeur"][4:]
with open(os.path.join(DOSSIER_SECRETS, "secrets.json"), "w", encoding="utf-8") as f:
    json.dump(contenu, f)
verifier(secrets_locaux.lire("essai") is None, "valeur abîmée : traitée comme absente (pas d'exception)")
secrets_locaux.effacer("essai")
verifier(secrets_locaux.lire("essai") is None and "essai" not in contenu_secrets(), "effacement")
verifier(gs._masquer_email("athlete@exemple.fr") == "at•••@exemple.fr" and gs._masquer_email("a@b.fr") == "a•••@b.fr",
         "e-mail masqué pour l'affichage")

# ============================================================================ 2. état initial, rien de connecté
print("\n2. Rien de connecté")
code, data, _ = appel("PUT", "/api/montre", json={"marque": "garmin"})
verifier(code == 200 and data["marque"] == "garmin", "montre Garmin choisie (base d'exemple)")
code, data, _ = appel("GET", "/api/montre")
verifier(data["garmin"] == {"connecte": False, "compte": None, "connecte_le": None, "identifiants_env": False,
                            "code_en_attente": False, "compte_en_attente": None}, f"état Garmin vide : {data['garmin']}")
code, data, _ = appel("GET", "/api/connexions")
verifier(code == 200 and data["gemini"] == {"configuree": False, "source": None, "apercu": None, "active": None, "cles": [],
                                            "nb_cles_max": 10, "env": {"presente": False, "apercu": None, "importee": False}},
         f"état Gemini vide : {data}")
code, data, _ = appel("POST", "/api/sync-montre")
verifier(code == 400 and data["detail"] == gs.MESSAGE_GARMIN_NON_CONNECTE, f"synchro sans compte : {code} {data}")
code, data, _ = appel("POST", "/api/enrichir-activites")
verifier(code == 400 and "fenêtre ⌚" in data["detail"], f"enrichir sans compte : {code} {data}")
code, data, _ = appel("POST", "/api/envoyer-seance-montre", json={"seance": SEANCE})
verifier(code == 400 and "fenêtre ⌚" in data["detail"], f"envoi d'une séance sans compte : {code} {data}")
try:
    gc.appeler_gemini_json("prompt", etiquette="essai")
    verifier(False, "génération sans clé : une erreur était attendue")
except RuntimeError as exc:
    verifier("Clé API Gemini manquante" in str(exc) and "Connexions" in str(exc), f"génération sans clé : {exc}")
verifier(not SC.instances and not CLES_VUES, "aucun appel Garmin ni Google tant que rien n'est connecté")

# ============================================================================ 3. clés API Gemini
print("\n3. Clés API Gemini (plusieurs clés, une seule utilisée)")


def ajouter_cle(cle, nom="", **kw):
    return appel("POST", "/api/connexions/gemini/cles", json={"cle": cle, "nom": nom}, **kw)


def lire_gemini():
    return appel("GET", "/api/connexions")[1]["gemini"]


def tout_supprimer():
    for c in lire_gemini()["cles"]:
        appel("DELETE", f"/api/connexions/gemini/cles/{c['id']}")


# Reprise de la clé unique enregistrée par la version précédente
ANCIENNE = "AIzaANCIENNEcle0123456789abcdABCD"
secrets_locaux.enregistrer("gemini_api_key", ANCIENNE)
g = lire_gemini()
verifier(len(g["cles"]) == 1 and g["cles"][0]["nom"] == "Clé 1" and g["cles"][0]["active"] and g["cles"][0]["apercu"] == "…ABCD"
         and g["source"] == "application", f"ancienne clé unique reprise dans la liste : {g['cles']}")
verifier('"gemini_api_key"' not in contenu_secrets() and ANCIENNE not in contenu_secrets(), "ancien emplacement vidé, clé chiffrée")
code, data, _ = appel("DELETE", f"/api/connexions/gemini/cles/{g['cles'][0]['id']}")
verifier(code == 200 and data["gemini"]["cles"] == [] and data["gemini"]["configuree"] is False and data["relais"] is None,
         "suppression de la seule clé")
verifier('"gemini_cles"' not in contenu_secrets(), "liste vide : rien ne reste dans le coffre")

# Ajouts
code, data, _ = ajouter_cle("courte")
verifier(code == 400 and "invalide" in data["detail"], f"format refusé : {code} {data}")
code, data, _ = ajouter_cle("AIza avec espaces 0123456789")
verifier(code == 400, "caractères interdits refusés")
code, data, _ = ajouter_cle("AIzaREFUSEEcle0123456789abcdefgh")
verifier(code == 400 and "Google refuse cette clé" in data["detail"], f"clé refusée par Google : {code} {data}")
verifier('"gemini_cles"' not in contenu_secrets(), "clé refusée : rien d'enregistré")
code, data, _ = ajouter_cle("AIzaRESEAUcle0123456789abcdefgh", "Réseau coupé")
verifier(code == 200 and data["verifiee"] is None and "sans vérification" in data["message"] and data["cle"]["active"]
         and data["gemini"]["configuree"], f"Google injoignable : clé gardée sans vérification, utilisée car première ({data.get('cle')})")
ID_RESEAU = data["cle"]["id"]
code, data, _ = ajouter_cle("AQ.Vertex0123456789abcdefghijkl", "Vertex")
verifier(code == 200 and data["verifiee"] is None and "Vertex AI" in data["message"] and data["cle"]["active"] is False,
         f"clé Vertex AI ajoutée sans devenir la clé utilisée ({data.get('message')})")
code, data, texte = ajouter_cle(f"  {CLE_BONNE}  ", "  Perso   principale ", headers={"Origin": API})
c = data.get("cle", {})
verifier(code == 200 and data["verifiee"] is True and c.get("nom") == "Perso principale" and c.get("apercu") == "…WXYZ"
         and c.get("active") is False and data["gemini"]["active"] == ID_RESEAU,
         f"clé vérifiée et ajoutée (nom nettoyé), la clé utilisée ne change pas : {c}")
ID_PERSO = c.get("id")
verifier(CLE_BONNE not in texte, "la réponse ne contient jamais la clé")
verifier(CLE_BONNE not in contenu_secrets() and "AIzaRESEAU" not in contenu_secrets(), "clés chiffrées sur le disque")
nb_avant = len(CLES_VUES)
code, data, _ = ajouter_cle(CLE_BONNE, "Doublon")
verifier(code == 400 and "déjà enregistrée sous le nom « Perso principale »" in data["detail"] and len(CLES_VUES) == nb_avant,
         f"même clé refusée, sans appel à Google : {data}")
code, data, _ = ajouter_cle("AIzaAUTREcle0123456789abcdefghij", "perso PRINCIPALE")
verifier(code == 400 and "s'appelle déjà" in data["detail"] and len(CLES_VUES) == nb_avant, "nom déjà pris refusé, sans appel à Google")
code, data, _ = ajouter_cle("AIzaAUTREcle0123456789abcdefghij", headers={"Origin": "http://site-malveillant.example"})
verifier(code == 403, f"ajout depuis un autre site refusé ({code})")
code, data, _ = ajouter_cle("AIzaSANSNOMcle0123456789abcdefgh")
verifier(code == 200 and data["cle"]["nom"] == "Clé 1", f"nom par défaut : {data.get('cle')}")
code, data, _ = ajouter_cle("AIzaSANSNOM2cle0123456789abcdefg")
verifier(code == 200 and data["cle"]["nom"] == "Clé 2", f"nom par défaut suivant : {data.get('cle')}")

# Passer d'une clé à l'autre
CLES_VUES.clear()
gc.appeler_gemini_json("prompt", etiquette="essai")
verifier(CLES_VUES == ["AIzaRESEAUcle0123456789abcdefgh"], f"génération avec la clé utilisée ({CLES_VUES})")
code, data, _ = appel("POST", f"/api/connexions/gemini/cles/{ID_PERSO}/activer", headers={"Origin": "http://site-malveillant.example"})
verifier(code == 403 and lire_gemini()["active"] == ID_RESEAU, "changement de clé depuis un autre site refusé")
code, data, _ = appel("POST", f"/api/connexions/gemini/cles/{ID_PERSO}/activer")
g = data["gemini"]
verifier(code == 200 and g["active"] == ID_PERSO and [c["active"] for c in g["cles"]].count(True) == 1 and g["apercu"] == "…WXYZ",
         "passage sur la clé « Perso principale »")
CLES_VUES.clear()
gc.appeler_gemini_json("prompt", etiquette="essai")
verifier(CLES_VUES == [CLE_BONNE], "la génération suivante utilise la nouvelle clé")
code, data, _ = appel("POST", "/api/connexions/gemini/cles/inconnue/activer")
verifier(code == 404 and "introuvable" in data["detail"], f"clé inconnue : {code}")

# Renommer
code, data, _ = appel("PATCH", f"/api/connexions/gemini/cles/{ID_PERSO}", json={"nom": "Compte perso"})
verifier(code == 200 and data["cle"]["nom"] == "Compte perso" and data["cle"]["active"], "renommage")
code, data, _ = appel("PATCH", f"/api/connexions/gemini/cles/{ID_PERSO}", json={"nom": "vertex"})
verifier(code == 400 and "s'appelle déjà" in data["detail"], "renommage vers un nom déjà pris refusé")
code, data, _ = appel("PATCH", f"/api/connexions/gemini/cles/{ID_PERSO}", json={"nom": "   "})
verifier(code == 400, "nom vide refusé")
code, data, _ = appel("PATCH", f"/api/connexions/gemini/cles/{ID_PERSO}", json={"nom": "Compte perso"},
                      headers={"Origin": "http://site-malveillant.example"})
verifier(code == 403, "renommage depuis un autre site refusé")

# Erreurs qui nomment la clé en cause
code, data, _ = ajouter_cle("AIzaQUOTAcle0123456789abcdefghijk", "Quota épuisé")
appel("POST", f"/api/connexions/gemini/cles/{data['cle']['id']}/activer")
try:
    gc.appeler_gemini_json("prompt", etiquette="essai")
    verifier(False, "quota épuisé : une erreur était attendue")
except RuntimeError as exc:
    verifier("Quota journalier" in str(exc) and "avec la clé « Quota épuisé »" in str(exc), f"quota épuisé : {exc}")
code, data, _ = ajouter_cle("AIzaREVOQUEEcle0123456789abcdefg", "Révoquée")
ID_REVOQUEE = data["cle"]["id"]
appel("POST", f"/api/connexions/gemini/cles/{ID_REVOQUEE}/activer")
APPELS_GENERATION.clear()
try:
    gc.appeler_gemini_json("prompt", etiquette="essai")
    verifier(False, "clé révoquée : une erreur était attendue")
except RuntimeError as exc:
    verifier("Clé API Gemini « Révoquée » refusée par Google" in str(exc) and "choisis une autre clé" in str(exc)
             and "Connexions" in str(exc), f"clé refusée pendant une génération : {exc}")
verifier(len(APPELS_GENERATION) == 1, f"clé refusée : pas de relance inutile ({len(APPELS_GENERATION)} appel)")

# Dix clés au plus
for i in range(3):
    ajouter_cle(f"AIzaREMPLISSAGE{i}cle0123456789abcdefgh", f"Remplissage {i}")
g = lire_gemini()
verifier(len(g["cles"]) == 10 and g["nb_cles_max"] == 10, f"10 clés enregistrées ({len(g['cles'])})")
nb_avant = len(CLES_VUES)
code, data, _ = ajouter_cle("AIzaONZIEMEcle0123456789abcdefghi", "Onzième")
verifier(code == 400 and "10 clés au maximum" in data["detail"] and len(CLES_VUES) == nb_avant, "11e clé refusée, sans appel à Google")

# Suppressions : la clé utilisée passe le relais à la première restante
code, data, _ = appel("DELETE", f"/api/connexions/gemini/cles/{ID_REVOQUEE}", headers={"Origin": "http://site-malveillant.example"})
verifier(code == 403, "suppression depuis un autre site refusée")
code, data, _ = appel("DELETE", f"/api/connexions/gemini/cles/{ID_REVOQUEE}")
verifier(code == 200 and data["relais"] and data["relais"]["nom"] == "Réseau coupé" and data["gemini"]["active"] == ID_RESEAU,
         f"clé utilisée supprimée : « Réseau coupé » prend le relais ({data.get('relais')})")
code, data, _ = appel("DELETE", f"/api/connexions/gemini/cles/{ID_PERSO}")
verifier(code == 200 and data["relais"] is None and data["gemini"]["active"] == ID_RESEAU, "autre clé supprimée : la clé utilisée ne change pas")
code, data, _ = appel("DELETE", f"/api/connexions/gemini/cles/{ID_PERSO}")
verifier(code == 404, "clé déjà supprimée : 404")

# Clé du fichier .env
config.GEMINI_API_KEY = CLE_ENV
g = lire_gemini()
verifier(g["source"] == "application" and g["env"] == {"presente": True, "apercu": "…89zz", "importee": False},
         f"clé du .env signalée, les clés de la liste passent avant : {g['env']}")
code, data, texte = appel("POST", "/api/connexions/gemini/importer-env")
verifier(code == 200 and data["cle"]["nom"] == "Clé du fichier .env" and data["cle"]["active"] is False
         and data["gemini"]["env"]["importee"] is True and CLE_ENV not in texte, f"clé du .env ajoutée à la liste : {data.get('cle')}")
code, data, _ = appel("POST", "/api/connexions/gemini/importer-env")
verifier(code == 400 and "déjà enregistrée" in data["detail"], "deuxième reprise refusée")
tout_supprimer()
g = lire_gemini()
verifier(g["cles"] == [] and g["source"] == "env" and g["configuree"] and g["env"]["importee"] is False,
         "liste vidée : la clé du .env est utilisée en secours")
CLES_VUES.clear()
gc.appeler_gemini_json("prompt", etiquette="essai")
verifier(CLES_VUES == [CLE_ENV], "génération avec la clé du .env")
code, data, _ = appel("POST", "/api/connexions/gemini/importer-env")
verifier(code == 200 and data["cle"]["active"] is True and data["gemini"]["source"] == "application",
         "reprise de la clé du .env sans autre clé : elle devient la clé utilisée")
tout_supprimer()
config.GEMINI_API_KEY = ""
g = lire_gemini()
verifier(g["configuree"] is False and g["env"]["presente"] is False, "sans .env ni clé du site : non configurée")
code, data, _ = appel("POST", "/api/connexions/gemini/importer-env")
verifier(code == 400 and "Aucune clé" in data["detail"], "reprise sans clé dans le .env refusée")
ajouter_cle(CLE_BONNE, "Perso")

# ============================================================================ 4. compte Garmin sans code
print("\n4. Compte Garmin (sans code de validation)")
code, data, _ = appel("POST", "/api/montre/garmin/connexion", json={"email": "pas-un-email", "mot_de_passe": "x"})
verifier(code == 400 and "e-mail invalide" in data["detail"], f"e-mail invalide : {data}")
code, data, _ = appel("POST", "/api/montre/garmin/connexion", json={"email": EMAIL, "mot_de_passe": ""})
verifier(code == 400 and "mot de passe" in data["detail"], f"mot de passe vide : {data}")
code, data, _ = appel("POST", "/api/montre/garmin/connexion", json={"email": EMAIL, "mot_de_passe": "x"},
                      headers={"Origin": "http://site-malveillant.example"})
verifier(code == 403 and not SC.instances, "connexion demandée par un autre site refusée, sans appel Garmin")
for erreur, attendu, statut in (
    (GarminConnectAuthenticationError("Authentication failed (401 Unauthorized)"), "Garmin refuse ces identifiants", 400),
    (GarminConnectTooManyRequestsError("Too many login attempts"), "bloque temporairement", 502),
    (GarminConnectConnectionError("All login strategies exhausted"), "injoignable", 502),
):
    SC.erreur_login = erreur
    code, data, _ = appel("POST", "/api/montre/garmin/connexion", json={"email": EMAIL, "mot_de_passe": "mdp"})
    verifier(code == statut and attendu in data["detail"], f"{type(erreur).__name__} -> {code} {data['detail']}")
SC.erreur_login = None
verifier(not os.path.exists(FICHIER_JETONS) and "garmin_email" not in contenu_secrets(), "échecs : rien d'enregistré")

code, data, texte = appel("POST", "/api/montre/garmin/connexion", json={"email": f" {EMAIL} ", "mot_de_passe": "mdp-secret"},
                          headers={"Origin": API})
g = data.get("etat", {}).get("garmin", {})
verifier(code == 200 and data["statut"] == "connecte" and g.get("connecte") and g.get("compte") == "at•••@exemple.fr"
         and g.get("connecte_le"), f"compte connecté : {data.get('statut')} {g}")
verifier(os.path.isfile(FICHIER_JETONS), "session enregistrée (jetons)")
verifier(EMAIL not in texte and "mdp-secret" not in texte, "ni l'e-mail complet ni le mot de passe dans la réponse")
verifier(EMAIL not in contenu_secrets() and "mdp-secret" not in contenu_secrets() and '"garmin_email"' in contenu_secrets(),
         "e-mail chiffré sur le disque, mot de passe jamais écrit")
verifier(SC.instances[-1].password is None, "mot de passe oublié par le client après connexion")
verifier("mdp-secret" not in open(FICHIER_JETONS, encoding="utf-8").read(), "mot de passe absent des jetons")

SC.journal.clear()
nb_instances = len(SC.instances)
code, data, _ = appel("POST", "/api/sync-montre")
verifier(code == 200 and data["marque"] == "garmin", f"synchro Garmin avec la session du site : {code}")
verifier("login_jetons" in SC.journal and "login_identifiants" not in SC.journal, f"session réutilisée ({SC.journal})")
verifier(all(i.username is None for i in SC.instances[nb_instances:]), "aucun identifiant utilisé pour la synchro")

SC.session = "expiree"
code, data, _ = appel("POST", "/api/sync-montre")
verifier(code == 400 and "a expiré" in data["detail"] and "fenêtre ⌚" in data["detail"], f"session expirée : {code} {data}")
SC.session = "reseau"
code, data, _ = appel("POST", "/api/sync-montre")
verifier(code == 502 and "ne répond pas" in data["detail"], f"Garmin injoignable : {code} {data}")
SC.session = "valide"

code, data, _ = appel("POST", "/api/montre/garmin/deconnexion", headers={"Origin": "http://site-malveillant.example"})
verifier(code == 403 and os.path.isfile(FICHIER_JETONS), "déconnexion demandée par un autre site refusée")
code, data, _ = appel("GET", "/api/montre", headers={"Origin": "http://site-malveillant.example"})
verifier(code == 200, "lecture (GET) toujours permise")
code, data, _ = appel("POST", "/api/montre/garmin/deconnexion")
verifier(code == 200 and data["garmin"]["connecte"] is False and data["garmin"]["compte"] is None,
         f"déconnexion : {data['garmin']}")
verifier(not os.path.exists(FICHIER_JETONS) and "garmin_email" not in contenu_secrets(), "jetons et e-mail supprimés")

# ============================================================================ 5. code de validation (MFA)
print("\n5. Code de validation Garmin")
SC.mfa = True
code, data, _ = appel("POST", "/api/montre/garmin/connexion", json={"email": EMAIL, "mot_de_passe": "mdp-secret"})
g = data["etat"]["garmin"]
verifier(code == 200 and data["statut"] == "code_requis" and g["code_en_attente"] and g["compte_en_attente"] == "at•••@exemple.fr"
         and not g["connecte"], f"code demandé : {data['statut']} {g}")
verifier(not os.path.exists(FICHIER_JETONS), "pas de session tant que le code n'est pas validé")
verifier(gs._connexion_en_attente["garmin"].password is None, "mot de passe oublié pendant l'attente du code")
code, data, _ = appel("POST", "/api/montre/garmin/code", json={"code": "12"})
verifier(code == 400 and "6 chiffres" in data["detail"], f"code mal formé : {data}")
code, data, _ = appel("POST", "/api/montre/garmin/code", json={"code": "000000"})
verifier(code == 400 and "2 essai(s) restant(s)" in data["detail"], f"1er code faux : {data}")
code, data, _ = appel("POST", "/api/montre/garmin/code", json={"code": "111111"})
verifier(code == 400 and "1 essai(s) restant(s)" in data["detail"], f"2e code faux : {data}")
code, data, _ = appel("POST", "/api/montre/garmin/code", json={"code": "222222"})
verifier(code == 400 and "trois fois" in data["detail"], f"3e code faux : {data}")
code, data, _ = appel("GET", "/api/montre")
verifier(data["garmin"]["code_en_attente"] is False, "après trois codes faux, la connexion est abandonnée")
code, data, _ = appel("POST", "/api/montre/garmin/code", json={"code": "123456"})
verifier(code == 400 and "recommence la connexion" in data["detail"], f"code sans connexion en attente : {data}")

appel("POST", "/api/montre/garmin/connexion", json={"email": EMAIL, "mot_de_passe": "mdp-secret"})
SC.erreur_code = GarminConnectAuthenticationError(
    "MFA verification failed: ['https://sso.garmin.com/portal/api/mfa/verifyCode: connection error timed out']"
)
code, data, _ = appel("POST", "/api/montre/garmin/code", json={"code": "123456"})
verifier(code == 502 and gs._connexion_en_attente and gs._connexion_en_attente["essais"] == 0,
         f"coupure réseau pendant le code : essai non décompté ({code} {data['detail']})")
SC.erreur_code = None
code, data, _ = appel("POST", "/api/montre/garmin/code", json={"code": "123 456"})
verifier(code == 200 and data["statut"] == "connecte" and data["etat"]["garmin"]["connecte"]
         and not data["etat"]["garmin"]["code_en_attente"], f"code accepté (espaces ignorés) : {data.get('statut')}")
verifier(os.path.isfile(FICHIER_JETONS) and secrets_locaux.lire(gs.CLE_SECRET_EMAIL_GARMIN) == EMAIL,
         "session et e-mail enregistrés après le code")

appel("POST", "/api/montre/garmin/deconnexion")
appel("POST", "/api/montre/garmin/connexion", json={"email": EMAIL, "mot_de_passe": "mdp-secret"})
gs._connexion_en_attente["expire"] = time.monotonic() - 1
code, data, _ = appel("POST", "/api/montre/garmin/code", json={"code": "123456"})
verifier(code == 400 and "expiré" in data["detail"], f"code expiré : {data}")
appel("POST", "/api/montre/garmin/connexion", json={"email": EMAIL, "mot_de_passe": "mdp-secret"})
code, data, _ = appel("POST", "/api/montre/garmin/annuler")
verifier(code == 200 and data["garmin"]["code_en_attente"] is False and gs._connexion_en_attente is None, "annulation")
SC.mfa = False

# ============================================================================ 6. secours par le fichier .env
print("\n6. Identifiants du fichier .env en secours")
config.GARMIN_EMAIL, config.GARMIN_PASSWORD = "env@exemple.fr", "mdp-env"
code, data, _ = appel("GET", "/api/montre")
verifier(data["garmin"]["identifiants_env"] is True and data["garmin"]["connecte"] is False, "identifiants du .env signalés")
SC.journal.clear()
code, data, _ = appel("POST", "/api/sync-montre")
verifier(code == 200 and "login_identifiants" in SC.journal and os.path.isfile(FICHIER_JETONS),
         f"synchro avec les identifiants du .env, session enregistrée ensuite ({SC.journal})")
code, data, _ = appel("GET", "/api/montre")
verifier(data["garmin"]["connecte"] is True, "la session créée depuis le .env compte comme connectée")
config.GARMIN_EMAIL, config.GARMIN_PASSWORD = "", ""
appel("POST", "/api/montre/garmin/deconnexion")

# ============================================================================ bilan
serveur_app.should_exit = True
banc.terminer()
