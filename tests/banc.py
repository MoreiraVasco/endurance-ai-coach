"""
Banc d'essai commun à toutes les suites de tests/.

Chaque suite commence par :

    import banc
    DOSSIER = banc.preparer("nom_de_la_suite")

avant d'importer le moindre module de l'application. preparer() :

* crée un dossier d'essai jetable (supprimé à la fin, sauf si GARDER_ESSAIS=1) qui reçoit la base, les jetons des
  montres et les clés : la vraie base, les vraies sessions Garmin / COROS et les vraies clés Gemini ne sont jamais lues ;
* vide les réglages sensibles avant que config.py ne lise le .env du projet (load_dotenv ne remplace pas une variable
  déjà définie) : aucune vraie clé ni aucun vrai mot de passe n'arrive dans un essai ;
* refuse toute connexion réseau qui ne vise pas cet ordinateur (127.0.0.1) : un oubli de simulation échoue au lieu
  d'appeler Garmin, COROS, Gemini ou GitHub.

Les vérifications se notent avec verifier() / egal(), et terminer() affiche le bilan puis sort avec le code 1 en
cas d'échec (le lanceur tests/lancer_tests.py s'en sert).
"""
from __future__ import annotations

import atexit
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

PROJET = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent

# ------------------------------------------------------------------ réseau : uniquement cet ordinateur
LOCAUX = ("127.0.0.1", "localhost", "::1")
_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex
_getaddrinfo = socket.getaddrinfo


def _hote(adresse) -> str:
    return adresse[0] if isinstance(adresse, tuple) else str(adresse)


def _connect_local(self, adresse):
    if self.family in (socket.AF_INET, socket.AF_INET6) and _hote(adresse) not in LOCAUX:
        raise ConnectionRefusedError(f"RÉSEAU BLOQUÉ PAR L'ESSAI : {adresse}")
    return _connect(self, adresse)


def _connect_ex_local(self, adresse):
    if self.family in (socket.AF_INET, socket.AF_INET6) and _hote(adresse) not in LOCAUX:
        raise ConnectionRefusedError(f"RÉSEAU BLOQUÉ PAR L'ESSAI : {adresse}")
    return _connect_ex(self, adresse)


def _getaddrinfo_local(hote, *args, **kwargs):
    if hote is not None and hote not in LOCAUX:
        raise socket.gaierror(f"RÉSEAU BLOQUÉ PAR L'ESSAI : {hote}")
    return _getaddrinfo(hote, *args, **kwargs)


def bloquer_reseau() -> None:
    socket.socket.connect = _connect_local
    socket.socket.connect_ex = _connect_ex_local
    socket.getaddrinfo = _getaddrinfo_local


# ------------------------------------------------------------------ environnement isolé
DOSSIER: Path | None = None


def preparer(nom: str, **reglages: str) -> Path:
    """Dossier d'essai jetable + réglages de l'application pointés dessus. À appeler avant tout import de l'appli."""
    global DOSSIER
    if "config" in sys.modules:
        raise RuntimeError("banc.preparer() doit être appelé avant d'importer config ou un module de l'application.")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    bloquer_reseau()
    DOSSIER = Path(tempfile.mkdtemp(prefix=f"endurance-essai-{nom}-"))
    if os.environ.get("GARDER_ESSAIS") != "1":
        atexit.register(nettoyer)
    else:
        print(f"[banc] dossier d'essai gardé : {DOSSIER}")
    env = {
        # Données : toutes dans le dossier d'essai
        "ENDURANCE_DATA_DIR": str(DOSSIER),
        "DB_PATH": str(DOSSIER / "essai.db"),
        "GARMIN_TOKEN_DIR": str(DOSSIER / "garmin_jetons"),
        "COROS_TOKEN_DIR": str(DOSSIER / "coros_jetons"),
        "CONNEXIONS_DIR": str(DOSSIER / "connexions"),
        # Secrets du .env neutralisés
        "GEMINI_API_KEY": "", "GOOGLE_API_KEY": "", "GARMIN_EMAIL": "", "GARMIN_PASSWORD": "",
        # Réglages fixes : un .env local ne change pas le résultat des essais
        "GEMINI_MODEL": "modele-general", "GEMINI_MODEL_MACRO": "", "GEMINI_MODEL_HEBDO": "",
        "JOURS_SYNCHRO": "30", "ENDURANCE_VERIFIER_MAJ": "0",
        "COROS_MCP_GATEWAY": "http://127.0.0.1:9",
        "ENDURANCE_URL_MISE_A_JOUR": "http://127.0.0.1:9/releases/latest",
    }
    env.update(reglages)
    os.environ.update(env)
    if str(PROJET) not in sys.path:
        sys.path.insert(0, str(PROJET))
    if str(TESTS) not in sys.path:
        sys.path.insert(1, str(TESTS))
    os.chdir(PROJET)

    import config  # noqa: PLC0415

    dossier = str(DOSSIER)
    for nom_reglage in ("DB_PATH", "GARMIN_TOKEN_DIR", "COROS_TOKEN_DIR", "CONNEXIONS_DIR"):
        if not str(getattr(config, nom_reglage)).startswith(dossier):
            raise RuntimeError(f"Isolation impossible : {nom_reglage} sort du dossier d'essai.")
    for nom_reglage in ("GEMINI_API_KEY", "GARMIN_EMAIL", "GARMIN_PASSWORD"):
        if getattr(config, nom_reglage) and nom_reglage not in reglages:
            raise RuntimeError(f"Isolation impossible : {nom_reglage} a été lu dans le .env.")
    return DOSSIER


def port_libre() -> int:
    """Port TCP libre sur 127.0.0.1, pour un serveur d'essai."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def demarrer_serveur_appli(port: int):
    """Lance l'application (app.app) sur 127.0.0.1:port dans un fil d'arrière-plan ; renvoie le serveur uvicorn."""
    import threading  # noqa: PLC0415
    import time  # noqa: PLC0415

    import uvicorn  # noqa: PLC0415

    import app  # noqa: PLC0415

    serveur = uvicorn.Server(uvicorn.Config(app.app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=serveur.run, daemon=True).start()
    for _ in range(200):
        if serveur.started:
            break
        time.sleep(0.05)
    if not serveur.started:
        raise RuntimeError("le serveur d'essai de l'application n'a pas démarré")
    return serveur


class _Bloque:
    def __init__(self, *args, **kwargs):
        raise RuntimeError("APPEL GARMIN / GEMINI BLOQUÉ PAR L'ESSAI")


def bloquer_garmin() -> None:
    """Toute connexion Garmin Connect échoue (la bibliothèque garminconnect n'est jamais utilisée pour de vrai)."""
    import services.garmin_service as gs  # noqa: PLC0415

    gs.Garmin = _Bloque


def bloquer_gemini() -> None:
    """Tout client Gemini échoue (pour les suites qui n'utilisent pas tests/faux_gemini.py)."""
    import services.coach_unifier as cu  # noqa: PLC0415

    cu.genai.Client = _Bloque


def nettoyer() -> None:
    """
    Supprime le dossier d'essai. Sous Windows, une base SQLite encore ouverte ne peut pas être effacée : les
    connexions restées ouvertes (l'application ne les ferme pas toujours) sont donc fermées d'abord.
    """
    import gc  # noqa: PLC0415
    import sqlite3  # noqa: PLC0415
    import time  # noqa: PLC0415

    if DOSSIER is None:
        return
    gc.collect()
    for objet in gc.get_objects():  # connexions encore référencées (variables globales des suites)
        if isinstance(objet, sqlite3.Connection):
            try:
                objet.close()
            except sqlite3.Error:
                pass
    for _ in range(5):
        gc.collect()
        shutil.rmtree(DOSSIER, ignore_errors=True)
        if not DOSSIER.exists():
            return
        time.sleep(0.2)


# ------------------------------------------------------------------ vérifications et bilan
_nb = 0
_echecs: list[str] = []


def titre(texte: str) -> None:
    print("\n" + "=" * 100 + "\n" + texte + "\n" + "=" * 100)


def verifier(condition, nom: str, detail="") -> bool:
    """Note une vérification ; detail n'est affiché qu'en cas d'échec."""
    global _nb
    _nb += 1
    ok = bool(condition)
    print(("  OK    " if ok else "  ÉCHEC ") + nom + ("" if ok or detail in ("", None) else f" — {detail}"))
    if not ok:
        _echecs.append(nom)
    return ok


def egal(nom: str, obtenu, attendu) -> bool:
    return verifier(obtenu == attendu, nom, f"obtenu {obtenu!r}, attendu {attendu!r}")


def nb_echecs() -> int:
    return len(_echecs)


def terminer() -> None:
    """Affiche le bilan et sort : code 0 si tout passe, 1 sinon."""
    print()
    if _echecs:
        print(f"BILAN : {_nb - len(_echecs)}/{_nb} vérifications réussies, {len(_echecs)} échec(s) :")
        for nom in _echecs:
            print(f"  - {nom}")
    else:
        print(f"BILAN : {_nb}/{_nb} vérifications réussies")
    sys.stdout.flush()
    sys.stderr.flush()
    if DOSSIER is not None and os.environ.get("GARDER_ESSAIS") != "1":
        nettoyer()  # os._exit() saute les fonctions atexit
    os._exit(1 if _echecs or _nb == 0 else 0)  # sans attendre les serveurs d'essai lancés en arrière-plan
