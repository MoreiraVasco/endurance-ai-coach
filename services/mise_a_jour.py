"""
Avertissement de mise à jour du programme Windows installé (Setup.exe) : compare sa version (config.VERSION) à la
dernière version publiée dans les « Releases » GitHub du projet, au plus une fois par jour, puis télécharge
l'installateur à la demande. Le lanceur (deploiement/windows/lanceur.py) le lance une fois la fenêtre fermée.

Seul le programme installé vérifie (config.VERIFIER_MISES_A_JOUR) : le mode développement et le serveur Linux se
mettent à jour à la main. La requête à GitHub ne contient aucune donnée de l'athlète.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import shutil
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import config

INTERVALLE_VERIFICATION_S = 24 * 3600
DELAI_LECTURE_S = 8
DELAI_TELECHARGEMENT_S = 60
FICHIER_CACHE = Path(config.chemin_donnees("data/mise_a_jour.json"))
DOSSIER_TELECHARGEMENTS = Path(config.chemin_donnees("data/mises_a_jour"))
ENTETES = {"User-Agent": f"Endurance-AI-Coach/{config.VERSION}"}

# La page (au chargement) et le bouton « Mettre à jour » peuvent vérifier en même temps : une vérification à la fois
_verrou = threading.Lock()


def numeros_version(texte) -> tuple[int, int, int]:
    """« v1.2.0 », « 1.2 » ou « Endurance AI Coach 1.2.0 » -> (1, 2, 0)."""
    nombres = [int(n) for n in re.findall(r"\d+", str(texte or ""))[:3]]
    return tuple(nombres + [0] * (3 - len(nombres)))


def _origine_autorisee() -> str:
    """Seule origine acceptée pour la page et l'installateur : github.com (ou le serveur d'essai qui remplace l'API)."""
    api = urlsplit(config.URL_DERNIERE_VERSION)
    return "https://github.com/" if api.hostname == "api.github.com" else f"{api.scheme}://{api.netloc}/"


def _lire_derniere_version() -> dict:
    requete = urllib.request.Request(config.URL_DERNIERE_VERSION, headers={
        **ENTETES, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
    })
    with urllib.request.urlopen(requete, timeout=DELAI_LECTURE_S) as reponse:
        publication = json.loads(reponse.read().decode("utf-8"))
    origine = _origine_autorisee()
    installateur = next(
        (
            a for a in publication.get("assets") or []
            if str(a.get("name", "")).lower().endswith(".exe")
            and str(a.get("browser_download_url", "")).startswith(origine)
        ),
        None,
    )
    page = str(publication.get("html_url") or "")
    return {
        "version": ".".join(str(n) for n in numeros_version(publication.get("tag_name") or publication.get("name"))),
        "page": page if page.startswith(origine) else None,
        "telechargement": installateur["browser_download_url"] if installateur else None,
        "fichier": installateur.get("name") if installateur else None,
        "taille": installateur.get("size") if installateur else None,
    }


def _lire_cache() -> dict:
    """Dernière vérification gardée : {"verifie_le": horodatage, "derniere": version publiée}, sinon {}."""
    try:
        contenu = json.loads(FICHIER_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if (
        not isinstance(contenu, dict)
        or not isinstance(contenu.get("verifie_le"), (int, float))
        or not isinstance(contenu.get("derniere"), dict)
    ):
        return {}
    return contenu


def _ecrire_cache(contenu: dict) -> None:
    try:
        FICHIER_CACHE.parent.mkdir(parents=True, exist_ok=True)
        provisoire = FICHIER_CACHE.with_name(FICHIER_CACHE.name + ".tmp")
        provisoire.write_text(json.dumps(contenu, ensure_ascii=False), encoding="utf-8")
        os.replace(provisoire, FICHIER_CACHE)
    except OSError as exc:
        print(f"[Mise à jour] Résultat non gardé ({exc}) : nouvelle vérification au prochain lancement.", flush=True)


def etat_mise_a_jour(forcer: bool = False) -> dict:
    """Version installée et, s'il en existe une plus récente, la nouvelle version. Ne lève jamais d'erreur."""
    etat = {"active": config.VERIFIER_MISES_A_JOUR, "version_actuelle": config.VERSION, "disponible": False,
            "nouvelle": None}
    if not config.VERIFIER_MISES_A_JOUR:
        return etat
    with _verrou:
        cache = _lire_cache()
        derniere = cache.get("derniere")
        # abs() : une horloge remise en arrière ne bloque pas les vérifications
        if forcer or abs(time.time() - cache.get("verifie_le", 0)) >= INTERVALLE_VERIFICATION_S:
            try:
                derniere = _lire_derniere_version()
                _ecrire_cache({"verifie_le": time.time(), "derniere": derniere})
            except Exception as exc:  # noqa: BLE001 - hors ligne, GitHub indisponible, réponse inattendue : sans gravité
                print(f"[Mise à jour] Vérification impossible pour le moment ({type(exc).__name__}).", flush=True)
    if derniere and numeros_version(derniere.get("version")) > numeros_version(config.VERSION):
        etat.update(disponible=True, nouvelle=derniere)
    return etat


def telecharger_installateur() -> Path:
    """
    Télécharge l'installateur de la nouvelle version dans le dossier des données et le contrôle (programme Windows
    complet). Lève ValueError (rien à installer, fichier incomplet) ou OSError (réseau) ; message en minuscule, à
    la suite de « Mise à jour impossible : ».
    """
    etat = etat_mise_a_jour()
    nouvelle = etat.get("nouvelle") or {}
    adresse = str(nouvelle.get("telechargement") or "")
    if not etat["disponible"]:
        raise ValueError("aucune nouvelle version à installer.")
    if not adresse:
        raise ValueError(f"la version {nouvelle.get('version')} n'a pas encore d'installateur, réessaie plus tard.")
    if not adresse.startswith(_origine_autorisee()):
        raise ValueError("adresse de téléchargement inattendue, mise à jour refusée.")
    nom = re.sub(r"[^A-Za-z0-9._-]", "_", str(nouvelle.get("fichier") or ""))
    if not nom.lower().endswith(".exe"):
        nom = f"EnduranceAICoach-Setup-{nouvelle['version']}.exe"
    DOSSIER_TELECHARGEMENTS.mkdir(parents=True, exist_ok=True)
    destination = DOSSIER_TELECHARGEMENTS / nom
    partiel = destination.with_name(nom + ".partiel")
    requete = urllib.request.Request(adresse, headers=ENTETES)
    try:
        with urllib.request.urlopen(requete, timeout=DELAI_TELECHARGEMENT_S) as reponse, open(partiel, "wb") as fichier:
            shutil.copyfileobj(reponse, fichier, 1024 * 1024)
    except (OSError, http.client.HTTPException) as exc:  # coupure, délai dépassé, réponse tronquée
        with contextlib.suppress(OSError):
            partiel.unlink(missing_ok=True)
        raise OSError(f"téléchargement interrompu ({type(exc).__name__})") from exc
    with open(partiel, "rb") as fichier:
        programme_windows = fichier.read(2) == b"MZ"
    taille_attendue = int(nouvelle.get("taille") or 0)
    if not programme_windows or (taille_attendue and partiel.stat().st_size != taille_attendue):
        partiel.unlink(missing_ok=True)
        raise ValueError("le fichier téléchargé est incomplet, réessaie.")
    os.replace(partiel, destination)
    return destination


def nettoyer_telechargements() -> None:
    """Efface les installateurs téléchargés pour une mise à jour précédente (elle est installée)."""
    try:
        fichiers = list(DOSSIER_TELECHARGEMENTS.iterdir()) if DOSSIER_TELECHARGEMENTS.is_dir() else []
    except OSError:
        return
    for fichier in fichiers:
        with contextlib.suppress(OSError):  # encore ouvert par l'installateur qui se termine : effacé au lancement suivant
            fichier.unlink()
