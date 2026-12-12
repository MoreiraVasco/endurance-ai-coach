"""
Avertissement de mise à jour du programme Windows (services/mise_a_jour.py, GET /api/mise-a-jour) contre une fausse
API GitHub locale : numéros de version, une requête par jour au plus, pannes, téléchargement vérifié, nettoyage.
Aucun accès à GitHub, aucune donnée réelle.
"""
import json
import os
import shutil
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import banc

# --- Fausse API GitHub -----------------------------------------------------------------------------------------
ETAT = {}
REQUETES: list[tuple[str, str]] = []
INSTALLATEUR = b"MZ" + b"\x00" * 50_000 + b"fin"


def etat_par_defaut():
    ETAT.clear()
    ETAT.update(version="v9.9.9", nom_asset="EnduranceAICoach-Setup-9.9.9.exe", taille=len(INSTALLATEUR),
                contenu=INSTALLATEUR, origine_asset=None, origine_page=None, code=200, json_invalide=False,
                sans_asset=False, couper=False)


class FausseApi(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        REQUETES.append((self.path, self.headers.get("User-Agent", "")))
        base = f"http://127.0.0.1:{self.server.server_port}"
        if self.path == "/repos/x/y/releases/latest":
            if ETAT["code"] != 200:
                self.send_error(ETAT["code"])
                return
            corps = b"{pas du json" if ETAT["json_invalide"] else json.dumps({
                "tag_name": ETAT["version"],
                "name": f"Endurance AI Coach {ETAT['version']}",
                "html_url": (ETAT["origine_page"] or base) + f"/x/y/releases/tag/{ETAT['version']}",
                "assets": [] if ETAT["sans_asset"] else [
                    {"name": "notes.txt", "browser_download_url": f"{base}/telechargement/notes.txt", "size": 3},
                    {"name": ETAT["nom_asset"], "size": ETAT["taille"],
                     "browser_download_url": (ETAT["origine_asset"] or base) + "/telechargement/Setup.exe"},
                ],
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)
        elif self.path == "/telechargement/Setup.exe":
            if ETAT["couper"]:
                self.connection.shutdown(socket.SHUT_RDWR)  # coupure avant toute réponse
                return
            contenu = ETAT["contenu"]
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(contenu)))
            self.end_headers()
            self.wfile.write(contenu)
        else:
            self.send_error(404)


api_locale = ThreadingHTTPServer(("127.0.0.1", 0), FausseApi)
threading.Thread(target=api_locale.serve_forever, daemon=True).start()
PORT_API = api_locale.server_port

DOSSIER = banc.preparer("mise_a_jour", ENDURANCE_VERIFIER_MAJ="1",
                        ENDURANCE_URL_MISE_A_JOUR=f"http://127.0.0.1:{PORT_API}/repos/x/y/releases/latest")
import config  # noqa: E402

from services import mise_a_jour as maj  # noqa: E402

assert str(maj.FICHIER_CACHE).startswith(str(DOSSIER)) and str(maj.DOSSIER_TELECHARGEMENTS).startswith(str(DOSSIER))



verifier = banc.verifier

def nb_lectures_api():
    return sum(1 for p, _ in REQUETES if p.endswith("/releases/latest"))


def effacer_cache():
    maj.FICHIER_CACHE.unlink(missing_ok=True)


def erreur_de(fonction):
    try:
        fonction()
    except Exception as exc:  # noqa: BLE001
        return exc
    return None


print(f"Fausse API : {config.URL_DERNIERE_VERSION} ; version installée : {config.VERSION}")

print("\n1. Numéros de version")
for texte, attendu in (("v1.2.0", (1, 2, 0)), ("1.2", (1, 2, 0)), ("Endurance AI Coach 1.10.3", (1, 10, 3)),
                       (None, (0, 0, 0)), ("v2.0.1-beta", (2, 0, 1)), ("1.1.0", (1, 1, 0))):
    verifier(maj.numeros_version(texte) == attendu, f"numeros_version({texte!r}) = {attendu}", maj.numeros_version(texte))
verifier(maj.numeros_version("1.10.0") > maj.numeros_version("1.9.9"), "1.10.0 plus récente que 1.9.9")

print("\n2. Vérification désactivée (mode développement, serveur Linux)")
etat_par_defaut()
config.VERIFIER_MISES_A_JOUR = False
avant = nb_lectures_api()
etat = maj.etat_mise_a_jour(forcer=True)
verifier(etat == {"active": False, "version_actuelle": config.VERSION, "disponible": False, "nouvelle": None},
         "aucune vérification ni bandeau", etat)
verifier(nb_lectures_api() == avant and not maj.FICHIER_CACHE.exists(), "aucune requête, aucun fichier")
config.VERIFIER_MISES_A_JOUR = True

print("\n3. Nouvelle version publiée")
etat = maj.etat_mise_a_jour()
nouvelle = etat.get("nouvelle") or {}
verifier(etat["active"] and etat["disponible"], "bandeau proposé", etat)
verifier(nouvelle.get("version") == "9.9.9", "version 9.9.9", nouvelle)
verifier(nouvelle.get("telechargement") == f"http://127.0.0.1:{PORT_API}/telechargement/Setup.exe",
         "installateur (.exe) choisi parmi les fichiers joints", nouvelle.get("telechargement"))
verifier(nouvelle.get("page") == f"http://127.0.0.1:{PORT_API}/x/y/releases/tag/v9.9.9", "page des nouveautés")
verifier(nouvelle.get("taille") == len(INSTALLATEUR) and nouvelle.get("fichier") == "EnduranceAICoach-Setup-9.9.9.exe",
         "nom et taille de l'installateur")
verifier(nb_lectures_api() == 1, "une requête", nb_lectures_api())
verifier(REQUETES[-1][1] == f"Endurance-AI-Coach/{config.VERSION}", "User-Agent sans donnée personnelle", REQUETES[-1][1])
cache = json.loads(maj.FICHIER_CACHE.read_text(encoding="utf-8"))
verifier(set(cache) == {"verifie_le", "derniere"} and abs(cache["verifie_le"] - time.time()) < 60, "résultat gardé")

print("\n4. Au plus une requête par jour")
for _ in range(3):
    maj.etat_mise_a_jour()
verifier(nb_lectures_api() == 1, "3 autres lectures sans requête", nb_lectures_api())
maj.etat_mise_a_jour(forcer=True)
verifier(nb_lectures_api() == 2, "forcer=True interroge l'API", nb_lectures_api())
cache["verifie_le"] = time.time() - 25 * 3600
maj.FICHIER_CACHE.write_text(json.dumps(cache), encoding="utf-8")
maj.etat_mise_a_jour()
verifier(nb_lectures_api() == 3, "après 25 h : nouvelle requête", nb_lectures_api())
cache = json.loads(maj.FICHIER_CACHE.read_text(encoding="utf-8"))
cache["verifie_le"] = time.time() + 30 * 24 * 3600  # horloge remise en arrière depuis
maj.FICHIER_CACHE.write_text(json.dumps(cache), encoding="utf-8")
maj.etat_mise_a_jour()
verifier(nb_lectures_api() == 4, "date future (horloge changée) : nouvelle requête", nb_lectures_api())

print("\n5. Même version ou plus ancienne : pas de bandeau")
for version in (f"v{config.VERSION}", "v1.0.0", "1.0.9"):
    ETAT["version"] = version
    etat = maj.etat_mise_a_jour(forcer=True)
    verifier(not etat["disponible"] and etat["nouvelle"] is None, f"publiée {version} : rien à proposer", etat)

print("\n6. API en panne ou réponse inattendue : jamais d'erreur")
etat_par_defaut()
maj.etat_mise_a_jour(forcer=True)  # 9.9.9 gardée
ETAT["code"] = 500
etat = maj.etat_mise_a_jour(forcer=True)
verifier(etat["disponible"] and etat["nouvelle"]["version"] == "9.9.9", "erreur 500 : dernière version gardée utilisée")
cache_apres = json.loads(maj.FICHIER_CACHE.read_text(encoding="utf-8"))
verifier(time.time() - cache_apres["verifie_le"] < 60, "cache intact")
effacer_cache()
for cas, reglage in (("erreur 500", {"code": 500}), ("erreur 403 (limite GitHub)", {"code": 403}),
                     ("JSON invalide", {"json_invalide": True})):
    etat_par_defaut()
    ETAT.update(reglage)
    exc = erreur_de(lambda: maj.etat_mise_a_jour())
    etat = maj.etat_mise_a_jour() if exc is None else None
    verifier(exc is None and etat and not etat["disponible"] and not maj.FICHIER_CACHE.exists(),
             f"{cas} sans résultat gardé : pas de bandeau, pas d'erreur, nouvel essai au prochain lancement", exc or etat)
etat_par_defaut()
for contenu in ("pas du json", "[1, 2]", '{"verifie_le": "hier", "derniere": 3}', '{"verifie_le": 1}'):
    maj.FICHIER_CACHE.write_text(contenu, encoding="utf-8")
    avant = nb_lectures_api()
    etat = maj.etat_mise_a_jour()
    verifier(etat["disponible"] and nb_lectures_api() == avant + 1, f"cache abîmé {contenu!r} : relu depuis l'API")
config.URL_DERNIERE_VERSION = "http://127.0.0.1:9/repos/x/y/releases/latest"  # personne n'écoute
effacer_cache()
debut = time.monotonic()
etat = maj.etat_mise_a_jour()
verifier(not etat["disponible"], "API injoignable : pas de bandeau", etat)
config.URL_DERNIERE_VERSION = f"http://127.0.0.1:{PORT_API}/repos/x/y/releases/latest"

print("\n7. Origines refusées")
etat_par_defaut()
ETAT.update(origine_asset="https://exemple.invalid", origine_page="https://exemple.invalid")
etat = maj.etat_mise_a_jour(forcer=True)
verifier(etat["disponible"] and etat["nouvelle"]["telechargement"] is None and etat["nouvelle"]["page"] is None,
         "installateur et page hors origine ignorés", etat["nouvelle"])
exc = erreur_de(maj.telecharger_installateur)
verifier(isinstance(exc, ValueError) and "pas encore d'installateur" in str(exc), "téléchargement refusé", exc)
etat_par_defaut()
ETAT["sans_asset"] = True
maj.etat_mise_a_jour(forcer=True)
exc = erreur_de(maj.telecharger_installateur)
verifier(isinstance(exc, ValueError) and "9.9.9 n'a pas encore d'installateur" in str(exc),
         "Release sans installateur joint : message clair", exc)
config.URL_DERNIERE_VERSION = "https://api.github.com/repos/x/y/releases/latest"
verifier(maj._origine_autorisee() == "https://github.com/", "API GitHub réelle : seul github.com accepté")
config.URL_DERNIERE_VERSION = f"http://127.0.0.1:{PORT_API}/repos/x/y/releases/latest"

print("\n8. Téléchargement de l'installateur")
etat_par_defaut()
maj.etat_mise_a_jour(forcer=True)
chemin = maj.telecharger_installateur()
verifier(chemin.parent == maj.DOSSIER_TELECHARGEMENTS and chemin.name == "EnduranceAICoach-Setup-9.9.9.exe",
         "installateur rangé dans data/mises_a_jour", chemin)
verifier(chemin.read_bytes() == INSTALLATEUR, "contenu identique")
verifier(not list(maj.DOSSIER_TELECHARGEMENTS.glob("*.partiel")), "aucun fichier partiel")

for cas, reglage, attendu, texte in (
    ("taille différente", {"contenu": INSTALLATEUR[:-10]}, ValueError, "incomplet"),
    ("pas un programme Windows", {"contenu": b"<html>" + INSTALLATEUR[6:]}, ValueError, "incomplet"),
    ("connexion coupée", {"couper": True}, OSError, "interrompu"),
):
    shutil.rmtree(maj.DOSSIER_TELECHARGEMENTS, ignore_errors=True)
    etat_par_defaut()
    ETAT.update(reglage)
    maj.etat_mise_a_jour(forcer=True)
    exc = erreur_de(maj.telecharger_installateur)
    restes = list(maj.DOSSIER_TELECHARGEMENTS.iterdir()) if maj.DOSSIER_TELECHARGEMENTS.exists() else []
    verifier(isinstance(exc, attendu) and texte in str(exc) and not restes,
             f"{cas} : {attendu.__name__} et aucun fichier gardé", f"{type(exc).__name__}: {exc} ; {restes}")

etat_par_defaut()
ETAT["nom_asset"] = "..\\..\\..\\autre dossier/piege.exe"
maj.etat_mise_a_jour(forcer=True)
chemin = maj.telecharger_installateur()
verifier(chemin.parent == maj.DOSSIER_TELECHARGEMENTS and "/" not in chemin.name and "\\" not in chemin.name,
         "nom de fichier assaini (reste dans le dossier)", chemin)
ETAT["version"] = "v1.0.0"
maj.etat_mise_a_jour(forcer=True)
exc = erreur_de(maj.telecharger_installateur)
verifier(isinstance(exc, ValueError) and "aucune nouvelle version" in str(exc), "rien à installer : refus", exc)

print("\n9. Nettoyage au lancement suivant")
(maj.DOSSIER_TELECHARGEMENTS / "ancien.exe.partiel").write_bytes(b"x")
maj.nettoyer_telechargements()
verifier(maj.DOSSIER_TELECHARGEMENTS.is_dir() and not list(maj.DOSSIER_TELECHARGEMENTS.iterdir()),
         "installateurs téléchargés effacés")
shutil.rmtree(maj.DOSSIER_TELECHARGEMENTS)
verifier(erreur_de(maj.nettoyer_telechargements) is None, "sans dossier : rien à faire")

print("\n10. Route GET /api/mise-a-jour")
from google import genai  # noqa: E402,PLC0415
from services import garmin_service  # noqa: E402


class Interdit:
    def __init__(self, *a, **k):
        raise RuntimeError("appel réseau interdit pendant le test")


garmin_service.Garmin = Interdit
genai.Client = Interdit
from fastapi.testclient import TestClient  # noqa: E402

import app as module_app  # noqa: E402

etat_par_defaut()
effacer_cache()
with TestClient(module_app.app, base_url="http://127.0.0.1") as client:
    r = client.get("/api/mise-a-jour")
    corps = r.json()
    verifier(r.status_code == 200 and corps["disponible"] and corps["nouvelle"]["version"] == "9.9.9"
             and corps["version_actuelle"] == config.VERSION, "réponse avec la nouvelle version", corps)
    config.VERIFIER_MISES_A_JOUR = False
    r = client.get("/api/mise-a-jour")
    verifier(r.status_code == 200 and r.json() == {"active": False, "version_actuelle": config.VERSION, "disponible": False,
                                                   "nouvelle": None}, "désactivée : rien", r.json())
    verifier(client.get("/openapi.json").json()["info"]["version"] == config.VERSION, "version de l'API = config.VERSION")

api_locale.shutdown()
banc.terminer()
