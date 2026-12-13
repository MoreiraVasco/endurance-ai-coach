"""
Lanceur Windows d'Endurance AI Coach : le programme installé par Setup.exe (EnduranceAICoach.exe).

Il démarre le serveur de l'application sur cet ordinateur uniquement (127.0.0.1, jamais sur le réseau), puis
l'affiche dans sa propre fenêtre avec WebView2, le moteur d'Edge fourni avec Windows 10 et 11. Sans WebView2,
l'application s'ouvre dans le navigateur par défaut.

Quand une version plus récente est publiée (GitHub Releases, voir services/mise_a_jour.py), la page propose de
mettre à jour : l'installateur téléchargé se lance à la fermeture de la fenêtre, puis rouvre l'application.

Les données de chaque utilisateur Windows (base, clés du coach IA, sessions des montres, journal) sont dans
%LOCALAPPDATA%\\Endurance AI Coach : une mise à jour ou une désinstallation du programme n'y touche pas.
La variable d'environnement ENDURANCE_DATA_DIR, si elle est définie, choisit un autre dossier.

  EnduranceAICoach.exe                       ouvre l'application (une seule fois par session Windows)
  EnduranceAICoach.exe --navigateur          l'ouvre dans le navigateur par défaut, sans fenêtre dédiée
  EnduranceAICoach.exe --auto-test DOSSIER   vérifie le programme fabriqué (modules, serveur, pages) avec des
                                             données d'essai dans DOSSIER, sans fenêtre ni réseau ; code 0 si tout va bien
"""
from __future__ import annotations

import ctypes
import importlib
import io
import json
import logging
import logging.handlers
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from ctypes import wintypes
from pathlib import Path
from urllib.parse import urlsplit

NOM = "Endurance AI Coach"
NOM_MUTEX = "EnduranceAICoach"  # même nom que AppMutex dans installateur.iss
# 7255 reste au lancement depuis le code source (Lancer_Endurance_Coach.bat) : les deux peuvent tourner sur le même PC
PORTS_PREFERES = range(7256, 7300)
FIGE = getattr(sys, "frozen", False)

if not FIGE:
    # Lancement depuis le code source (essais) : le projet est deux dossiers au-dessus
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

journal = logging.getLogger("lanceur")

# Installateur d'une nouvelle version, téléchargé depuis la fenêtre : lancé une fois l'application fermée
_installateur_a_lancer: Path | None = None

FRANCAIS = {
    "global.quitConfirmation": "Veux-tu vraiment quitter ?",
    "global.ok": "OK",
    "global.quit": "Quitter",
    "global.cancel": "Annuler",
    "global.saveFile": "Enregistrer le fichier",
    "windows.fileFilter.allFiles": "Tous les fichiers",
    "windows.fileFilter.otherFiles": "Autres types de fichiers",
}


# --- Dossier des données et journal --------------------------------------------------------------------------------

def dossier_donnees(force: str | None = None) -> Path:
    """Dossier des données de l'utilisateur Windows, transmis à config.py par ENDURANCE_DATA_DIR."""
    if force:
        chemin = Path(force)
    elif os.environ.get("ENDURANCE_DATA_DIR"):
        chemin = Path(os.environ["ENDURANCE_DATA_DIR"])
    else:
        chemin = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / NOM
    chemin = chemin.expanduser().resolve()
    chemin.mkdir(parents=True, exist_ok=True)
    os.environ["ENDURANCE_DATA_DIR"] = str(chemin)
    return chemin


class _SortieVersJournal(io.TextIOBase):
    """Remplace la console absente d'un programme fenêtré : print() et les erreurs vont dans le journal."""

    def __init__(self, niveau: int):
        super().__init__()
        self._niveau = niveau

    def writable(self) -> bool:
        return True

    def write(self, texte) -> int:
        texte = str(texte)
        for ligne in texte.rstrip().splitlines():
            if ligne.strip():
                logging.getLogger("sortie").log(self._niveau, ligne)
        return len(texte)

    def isatty(self) -> bool:
        return False


def configurer_journal(dossier: Path) -> Path:
    """Journal tournant (3 fichiers de 1 Mo au plus) dans le dossier des données."""
    (dossier / "journal").mkdir(exist_ok=True)
    fichier = dossier / "journal" / "endurance-coach.log"
    gestionnaire = logging.handlers.RotatingFileHandler(fichier, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    gestionnaire.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s : %(message)s"))
    racine = logging.getLogger()
    racine.handlers[:] = [gestionnaire]
    racine.setLevel(logging.INFO)
    # Une erreur d'écriture du journal ne doit ni boucler (sortie → journal → sortie) ni arrêter l'application
    logging.raiseExceptions = False
    if sys.stdout is None:
        sys.stdout = _SortieVersJournal(logging.INFO)
    if sys.stderr is None:
        sys.stderr = _SortieVersJournal(logging.WARNING)
    sys.excepthook = lambda t, v, tb: journal.critical("Erreur non gérée", exc_info=(t, v, tb))
    threading.excepthook = lambda a: journal.error(
        "Erreur dans le fil %s", getattr(a.thread, "name", "?"), exc_info=(a.exc_type, a.exc_value, a.exc_traceback)
    )
    return fichier


def message(texte: str, erreur: bool = False) -> None:
    """Boîte de message Windows (le programme n'a pas de console)."""
    icone = 0x10 if erreur else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
    ctypes.windll.user32.MessageBoxW(None, texte, NOM, icone | 0x10000)  # MB_SETFOREGROUND


# --- Une seule instance par session Windows --------------------------------------------------------------------

def prendre_instance_unique():
    """Crée le verrou nommé de l'application ; renvoie (poignée à garder, True si l'application tourne déjà)."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    poignee = kernel32.CreateMutexW(None, False, NOM_MUTEX)
    return poignee, ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def montrer_fenetre_existante() -> bool:
    """Ramène au premier plan la fenêtre de l'application déjà ouverte."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    fenetre = user32.FindWindowW(None, NOM)
    if not fenetre:
        return False
    if user32.IsIconic(fenetre):
        user32.ShowWindow(fenetre, 9)  # SW_RESTORE
    user32.SetForegroundWindow(fenetre)
    return True


# --- Serveur de l'application ------------------------------------------------------------------------------------

def port_libre(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def choisir_port(dossier: Path, exclus: set[int] = frozenset()) -> int:
    """
    Port d'écoute, le même d'un lancement à l'autre : l'adresse de la page ne change pas, et avec elle ce que la page
    garde dans la fenêtre (stockage local). Un autre est pris (et retenu) seulement s'il est occupé.
    """
    fichier = dossier / "port.txt"
    try:
        memorise = int(fichier.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        memorise = None
    candidats = ([memorise] if memorise else []) + [p for p in PORTS_PREFERES if p != memorise]
    port = next((p for p in candidats if p not in exclus and port_libre(p)), None)
    if port is None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    if port != memorise:
        try:
            fichier.write_text(str(port), encoding="ascii")
        except OSError:
            journal.warning("Port %s non retenu pour le prochain lancement", port, exc_info=True)
    return port


def demarrer_serveur(dossier: Path):
    """Démarre l'application (FastAPI) dans un fil et attend qu'elle réponde ; renvoie (serveur, fil, port)."""
    import uvicorn

    from app import app as application

    exclus: set[int] = set()
    for _essai in range(3):
        port = choisir_port(dossier, exclus)
        serveur = uvicorn.Server(uvicorn.Config(
            application, host="127.0.0.1", port=port, log_config=None, access_log=False, lifespan="on",
        ))
        fil = threading.Thread(target=serveur.run, name="serveur", daemon=True)
        fil.start()
        limite = time.monotonic() + 60
        while not serveur.started and fil.is_alive() and time.monotonic() < limite:
            time.sleep(0.05)
        if serveur.started:
            journal.info("Serveur prêt sur http://127.0.0.1:%s/", port)
            return serveur, fil, port
        serveur.should_exit = True
        fil.join(timeout=5)
        if port_libre(port):
            break  # le port n'y est pour rien : erreur de l'application, détaillée plus haut dans le journal
        journal.warning("Port %s pris entre-temps : autre essai", port)
        exclus.add(port)
    raise RuntimeError("le serveur de l'application n'a pas démarré")


def arreter_serveur(serveur, fil) -> None:
    serveur.should_exit = True
    fil.join(timeout=10)


# --- Fenêtre ---------------------------------------------------------------------------------------------------

def webview2_disponible() -> bool:
    """Moteur WebView2 installé (méthode de détection recommandée par Microsoft : valeur « pv » renseignée)."""
    import winreg

    cle = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for racine, chemin in (
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{cle}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{cle}"),
        (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\{cle}"),
    ):
        try:
            with winreg.OpenKey(racine, chemin) as k:
                version = str(winreg.QueryValueEx(k, "pv")[0] or "")
        except OSError:
            continue
        if version and version != "0.0.0.0":
            return True
    return False


class PontFenetre:
    """Fonctions que la page peut appeler (window.pywebview.api) : ouvrir un lien, installer une mise à jour."""

    def ouvrir_lien(self, url):
        adresse = str(url or "")
        if urlsplit(adresse).scheme not in ("http", "https"):
            journal.warning("Lien refusé : %s", adresse[:80])
            return False
        return bool(webbrowser.open(adresse))

    def installer_mise_a_jour(self):
        """Télécharge l'installateur de la nouvelle version puis ferme la fenêtre : il se lance juste après."""
        global _installateur_a_lancer
        from services import mise_a_jour

        try:
            chemin = mise_a_jour.telecharger_installateur()
        except ValueError as e:
            journal.warning("Mise à jour refusée : %s", e)
            return {"ok": False, "message": f"Mise à jour impossible : {e}"}
        except OSError:
            journal.warning("Téléchargement de la mise à jour impossible", exc_info=True)
            return {"ok": False, "message": "Téléchargement impossible : vérifie ta connexion internet et réessaie."}
        _installateur_a_lancer = chemin
        journal.info("Mise à jour téléchargée : %s", chemin.name)
        minuteur = threading.Timer(2.5, _fermer_fenetres)  # le temps de lire le message dans la page
        minuteur.daemon = True
        minuteur.start()
        return {"ok": True}


def _fermer_fenetres() -> None:
    import webview

    for fenetre in list(webview.windows):
        fenetre.destroy()


def lancer_installateur(chemin: Path, verrou) -> None:
    """
    Lance l'installateur de la nouvelle version, l'application fermée : verrou libéré (sinon l'installateur, sans
    questions, abandonnerait en croyant l'application ouverte), puis réouverture (/RELANCER=oui, voir installateur.iss).
    """
    if verrou:
        ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(verrou))
    # L'application rouverte par l'installateur hérite de cet environnement : sans les variables internes de
    # PyInstaller, elle démarre comme un lancement normal
    environnement = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI_", "_MEI"))}
    environnement["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    try:
        subprocess.Popen([
            str(chemin), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/RELANCER=oui",
        ], env=environnement)
        journal.info("Installateur de la mise à jour lancé : %s", chemin.name)
    except OSError:
        journal.exception("Installateur de la mise à jour impossible à lancer")
        message(f"La mise à jour n'a pas pu démarrer.\n\nL'installateur est ici :\n{chemin}", erreur=True)


def _activer_menu_clic_droit(window) -> None:
    """
    pywebview coupe le menu du clic droit hors mode débogage : il est remis pour couper, copier et coller (la clé
    Gemini notamment). Les outils de développement restent désactivés.
    """
    try:
        from System import Func, Type  # pythonnet, déjà chargé par pywebview

        formulaire = window.native

        def activer():
            formulaire.browser.webview.CoreWebView2.Settings.AreDefaultContextMenusEnabled = True

        formulaire.Invoke(Func[Type](activer))
    except Exception:
        journal.warning("Menu du clic droit non activé", exc_info=True)


def ouvrir_fenetre(url: str, dossier: Path) -> None:
    """Fenêtre de l'application (bloque jusqu'à sa fermeture)."""
    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True  # export Excel du macro-planning
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True  # liens target=_blank : navigateur de l'ordinateur
    port_debogage = os.environ.get("ENDURANCE_WEBVIEW_DEBUG_PORT")  # essais automatisés uniquement
    if port_debogage:
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(port_debogage)
    fenetre = webview.create_window(
        NOM,
        url,
        js_api=PontFenetre(),
        width=1280,
        height=860,
        min_size=(420, 560),
        maximized=True,
        text_select=True,
        background_color="#070b14",
    )
    fenetre.events.loaded += _activer_menu_clic_droit
    webview.start(
        gui="edgechromium",
        private_mode=False,  # garde le stockage de la page d'un lancement à l'autre
        storage_path=str(dossier / "webview"),
        localization=FRANCAIS,
    )


def mode_navigateur(url: str) -> None:
    """Sans WebView2 : l'application s'ouvre dans le navigateur ; ce message la maintient ouverte."""
    webbrowser.open(url)
    message(
        f"{NOM} est ouvert dans ton navigateur.\n\n"
        "Laisse ce message affiché pendant que tu utilises l'application : « OK » la ferme.\n\n"
        "Pour l'avoir dans sa propre fenêtre, installe « Microsoft Edge WebView2 Runtime » "
        "(gratuit, sur le site de Microsoft)."
    )


# --- Vérification du programme fabriqué -------------------------------------------------------------------------

def auto_test(dossier: Path) -> int:
    """Vérifie le programme fabriqué, sans fenêtre ni réseau ; résultat dans DOSSIER/auto-test.json."""
    resultat: dict = {"modules": {}, "pages": {}}
    for nom in (
        "garminconnect", "google.genai", "anthropic", "openpyxl", "curl_cffi", "requests", "cryptography", "multipart",
        "clr", "webview", "webview.platforms.winforms", "services.mise_a_jour",
    ):
        try:
            importlib.import_module(nom)
            resultat["modules"][nom] = "ok"
        except Exception as e:  # noqa: BLE001 - tout échec d'import est à signaler
            resultat["modules"][nom] = f"{type(e).__name__}: {e}"
    serveur = None
    try:
        serveur, fil, port = demarrer_serveur(dossier)
        sans_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for chemin in (
            "/", "/api/dashboard", "/api/accueil", "/api/profils", "/api/mise-a-jour", "/static/js/main.js",
            "/static/vendor/tailwindcss-3.4.17.js", "/static/vendor/chart-4.6.3.umd.min.js", "/static/img/icone.svg",
        ):
            try:
                with sans_proxy.open(f"http://127.0.0.1:{port}{chemin}", timeout=30) as r:
                    resultat["pages"][chemin] = r.status
            except Exception as e:  # noqa: BLE001
                resultat["pages"][chemin] = f"{type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001
        resultat["serveur"] = f"{type(e).__name__}: {e}"
    finally:
        if serveur is not None:
            arreter_serveur(serveur, fil)
    import config

    resultat["version"] = config.VERSION
    resultat["donnees_dans_le_dossier_d_essai"] = Path(config.DB_PATH).resolve().is_relative_to(dossier)
    resultat["webview2"] = webview2_disponible()
    ok = (
        all(v == "ok" for v in resultat["modules"].values())
        and len(resultat["pages"]) > 0
        and all(v == 200 for v in resultat["pages"].values())
        and resultat["donnees_dans_le_dossier_d_essai"]
    )
    resultat["ok"] = ok
    (dossier / "auto-test.json").write_text(json.dumps(resultat, ensure_ascii=False, indent=2), encoding="utf-8")
    journal.info("Auto-test : %s", "réussi" if ok else "ÉCHEC")
    return 0 if ok else 1


# --- Lancement ---------------------------------------------------------------------------------------------------

def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--auto-test":
        os.environ["ENDURANCE_VERIFIER_MAJ"] = "0"  # aucune requête vers GitHub pendant l'essai
        dossier = dossier_donnees(sys.argv[2])
        configurer_journal(dossier)
        return auto_test(dossier)

    _verrou, deja_lance = prendre_instance_unique()
    if deja_lance:
        if not montrer_fenetre_existante():
            message(f"{NOM} est déjà ouvert ou en train de s'ouvrir.")
        return 0

    dossier = dossier_donnees()
    fichier_journal = configurer_journal(dossier)
    try:
        import config
        from services import mise_a_jour

        journal.info("Démarrage de %s %s (données : %s)", NOM, config.VERSION, dossier)
        mise_a_jour.nettoyer_telechargements()
        serveur, fil, port = demarrer_serveur(dossier)
    except Exception:
        journal.exception("Démarrage impossible")
        message(f"{NOM} n'a pas pu démarrer.\n\nLe détail est dans le journal :\n{fichier_journal}", erreur=True)
        return 1

    url = f"http://127.0.0.1:{port}/"
    try:
        if "--navigateur" in sys.argv[1:]:
            mode_navigateur(url)
        elif not webview2_disponible():
            journal.warning("WebView2 absent : ouverture dans le navigateur")
            mode_navigateur(url)
        else:
            try:
                ouvrir_fenetre(url, dossier)
            except Exception:
                journal.exception("Fenêtre WebView2 impossible : ouverture dans le navigateur")
                mode_navigateur(url)
    finally:
        arreter_serveur(serveur, fil)
        journal.info("Arrêt de %s", NOM)
    if _installateur_a_lancer is not None:
        lancer_installateur(_installateur_a_lancer, _verrou)
    return 0


if __name__ == "__main__":
    sys.exit(main())
