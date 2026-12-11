"""
Montre COROS : connexion officielle, import des activités par leurs fichiers FIT et données de récupération.

Connexion (même parcours que le script officiel de COROS, dépôt coroslab/coros-mcp, skill « login gateway ») :
1. la passerelle mcp.coros.com indique le serveur régional du compte (Europe, États-Unis ou Chine) ;
2. l'application s'y inscrit (inscription OAuth dynamique, client public protégé par PKCE) et ouvre une
   « session de connexion » : l'athlète se connecte sur la page COROS, dans son navigateur ;
3. l'application interroge la session jusqu'à l'autorisation, puis échange le code contre des jetons
   (accès 30 jours, renouvellement 180 jours, renouvelés automatiquement à chaque usage).
Aucun mot de passe ne passe par l'application ; les jetons restent dans COROS_TOKEN_DIR (ignoré par Git).

Données : COROS répond surtout en texte, rédigé pour les assistants IA. Les activités sont donc importées par leur
fichier FIT (format standard, lu par services.fit_decoder) ; COROS en limite les téléchargements à 50 par 24 h. Au-delà,
la séance arrive en résumé (durée, distance, FC) et l'enrichissement la complète plus tard. Les réponses texte (liste
des activités, sommeil, HRV, FC de repos, récupération) sont lues avec des motifs tolérants ; si le format change,
exporter_diagnostic() enregistre les réponses brutes pour adapter la lecture.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import secrets
import threading
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qs, urlencode, urlparse

import requests

import config
from core.database import get_connection
from core.repositories import sauvegarder_etat_physiologique
from core.utils import canoniser_discipline
from services.activite_fit import LIBELLES_DISCIPLINE, activite_depuis_fit
from services.fit_decoder import FitInvalide, decoder_fit
from services.metrics_service import (
    FC_REPOS_MAX_PLAUSIBLE,
    FC_REPOS_MIN_PLAUSIBLE,
    estimer_charge_si_absente,
    repartir_temps_zones,
)

PORTEES = "openid offline_access mcp.tools"
NOM_CLIENT = "Endurance AI Coach"
VERSION_PROTOCOLE_MCP = "2025-06-18"
# Adresse de retour du script officiel : jamais appelée (le code revient dans l'en-tête Location de COROS)
ADRESSE_RETOUR = "http://127.0.0.1:43123/callback"
DELAI_HTTP_S = 30
DELAI_FIT_S = 60
QUOTA_FIT_24H = 50
MARGE_RENOUVELLEMENT_S = 120
DUREE_RENOUVELLEMENT_J = 180
JOURS_PAR_REQUETE_ACTIVITES = 10
ACTIVITES_PAR_REQUETE = 30
REGIONS = {
    "https://mcpeu.coros.com": "Europe",
    "https://mcpus.coros.com": "États-Unis et autres pays",
    "https://mcpcn.coros.com": "Chine continentale",
}
FICHIER_JETONS = "connexion.json"
FICHIER_EN_COURS = "connexion_en_cours.json"
FICHIER_OUTILS = "outils.json"
FICHIER_QUOTA = "quota_fit.json"

# Codes de sport des activités COROS (liste des activités), utilisés seulement quand le fichier FIT manque :
# le sport du fichier FIT fait foi. Codes connus des intégrations COROS ; inconnu -> par centaine.
_SPORTS_COROS = {
    100: "running", 101: "treadmill_running", 102: "trail_running", 103: "track_running", 104: "hiking",
    200: "road_biking", 201: "indoor_cycling", 204: "mountain_biking",
    300: "lap_swimming", 301: "open_water_swimming",
    400: "indoor_cardio", 401: "indoor_cardio", 402: "strength_training",
    900: "walking", 10000: "multi_sport", 10001: "multi_sport",
}
_SPORTS_COROS_CENTAINE = {1: "running", 2: "cycling", 3: "lap_swimming", 4: "indoor_cardio", 9: "walking"}

_verrou_connexion = threading.Lock()
# Renouvellement des jetons : un seul à la fois (COROS change le jeton de renouvellement à chaque usage)
_verrou_jetons = threading.Lock()
_verrou_quota = threading.Lock()


class ErreurCoros(RuntimeError):
    """Erreur COROS au message lisible par l'athlète."""


class CorosNonConnecte(ErreurCoros):
    """Aucun compte COROS connecté, ou connexion expirée."""


class QuotaFitAtteint(ErreurCoros):
    """Limite COROS de 50 fichiers FIT par 24 h atteinte."""


class FormatCorosInattendu(ErreurCoros):
    """Réponse COROS dans un format que l'application ne sait pas (encore) lire."""


class ErreurOutilCoros(ErreurCoros):
    """Un outil COROS a répondu par une erreur (isError) : propre à cette requête, la connexion fonctionne."""


# --------------------------------------------------------------------------- stockage local (jetons, quota)

def _dossier() -> Path:
    return Path(config.COROS_TOKEN_DIR)


def _lire_json(nom: str) -> dict | None:
    chemin = _dossier() / nom
    if not chemin.exists():
        return None
    try:
        contenu = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return contenu if isinstance(contenu, dict) else None


def _ecrire_json(nom: str, contenu: dict) -> None:
    dossier = _dossier()
    dossier.mkdir(parents=True, exist_ok=True)
    temporaire = dossier / (nom + ".tmp")
    temporaire.write_text(json.dumps(contenu, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(temporaire, 0o600)
    except OSError:
        pass
    os.replace(temporaire, dossier / nom)


def _effacer(nom: str) -> None:
    try:
        (_dossier() / nom).unlink()
    except FileNotFoundError:
        pass


def _maintenant_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


# --------------------------------------------------------------------------- connexion OAuth (session de connexion)

def _passerelle() -> str:
    return str(config.COROS_MCP_GATEWAY).rstrip("/")


def _json_reponse(reponse: requests.Response) -> dict:
    try:
        contenu = reponse.json()
    except ValueError:
        return {}
    return contenu if isinstance(contenu, dict) else {}


def _message_serveur(contenu: dict) -> str:
    """Message d'erreur du serveur, sans aucune valeur sensible."""
    sensibles = {"access_token", "refresh_token", "pollToken", "loginTicket", "code_verifier", "password"}
    morceaux = [
        f"{cle}={valeur}" for cle, valeur in contenu.items()
        if cle not in sensibles and isinstance(valeur, (str, int, float)) and cle in (
            "error", "error_description", "errorCode", "message", "status"
        )
    ]
    return ", ".join(morceaux)[:160] or "réponse vide"


def _adresse_autorisee(adresse: Any) -> bool:
    """Adresse https (ou http sur cet ordinateur, pour les essais avec un faux serveur COROS)."""
    if not isinstance(adresse, str):
        return False
    morceaux = urlparse(adresse)
    if morceaux.scheme == "https" and morceaux.hostname:
        return True
    return morceaux.scheme == "http" and morceaux.hostname in ("127.0.0.1", "localhost")


def decouvrir_serveur(session: requests.Session) -> str:
    """Serveur régional (issuer) choisi par la passerelle COROS pour ce compte ; la passerelle elle-même à défaut."""
    passerelle = _passerelle()
    try:
        reponse = session.get(f"{passerelle}/.well-known/openid-configuration", timeout=10)
        issuer = _json_reponse(reponse).get("issuer") if reponse.status_code == 200 else None
    except requests.RequestException:
        issuer = None
    if _adresse_autorisee(issuer):
        return issuer.rstrip("/")
    return passerelle


def _pkce() -> tuple[str, str]:
    verificateur = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
    defi = base64.urlsafe_b64encode(hashlib.sha256(verificateur.encode("ascii")).digest()).decode("ascii").rstrip("=")
    return verificateur, defi


def _inscrire_client(session: requests.Session, issuer: str) -> str:
    reponse = session.post(
        f"{issuer}/connect/register",
        json={
            "client_name": NOM_CLIENT,
            "redirect_uris": [ADRESSE_RETOUR],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "scope": PORTEES,
            "token_endpoint_auth_method": "none",
        },
        timeout=DELAI_HTTP_S,
    )
    contenu = _json_reponse(reponse)
    client_id = contenu.get("client_id")
    if reponse.status_code not in (200, 201) or not isinstance(client_id, str) or not client_id:
        raise ErreurCoros(f"COROS a refusé l'inscription de l'application ({reponse.status_code} : {_message_serveur(contenu)}).")
    return client_id


def demarrer_connexion() -> dict:
    """Ouvre une session de connexion COROS ; renvoie le lien de la page COROS où l'athlète se connecte."""
    with _verrou_connexion, requests.Session() as session:
        try:
            issuer = decouvrir_serveur(session)
            adresse_mcp = f"{issuer}/mcp"
            client_id = _inscrire_client(session, issuer)
            verificateur, defi = _pkce()
            etat = secrets.token_urlsafe(24)
            adresse_autorisation = f"{issuer}/oauth2/authorize?" + urlencode({
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": ADRESSE_RETOUR,
                "scope": PORTEES,
                "code_challenge": defi,
                "code_challenge_method": "S256",
                "resource": adresse_mcp,
                "state": etat,
            })
            reponse = session.post(
                f"{issuer}/api/v1/cli/login-sessions", json={"clientId": client_id}, timeout=DELAI_HTTP_S
            )
        except requests.RequestException as exc:
            raise ErreurCoros(f"Serveur COROS injoignable ({type(exc).__name__}) : vérifie la connexion internet.") from exc
        contenu = _json_reponse(reponse)
        if reponse.status_code not in (200, 201):
            raise ErreurCoros(f"COROS n'a pas ouvert de session de connexion ({reponse.status_code} : {_message_serveur(contenu)}).")
        for champ in ("sessionId", "pollToken", "loginUrl"):
            if not isinstance(contenu.get(champ), str) or not contenu.get(champ):
                raise ErreurCoros(f"Réponse COROS incomplète à l'ouverture de la connexion (champ {champ} absent).")
        if not _adresse_autorisee(contenu["loginUrl"]):
            raise ErreurCoros("Lien de connexion COROS inattendu (adresse non sécurisée) : connexion annulée.")
        intervalle = max(2, int(contenu.get("intervalSeconds") or 3))
        _ecrire_json(FICHIER_EN_COURS, {
            "issuer": issuer,
            "mcp_url": adresse_mcp,
            "client_id": client_id,
            "verifier": verificateur,
            "state": etat,
            "authorize_url": adresse_autorisation,
            "session_id": contenu["sessionId"],
            "poll_token": contenu["pollToken"],
            "login_url": contenu["loginUrl"],
            "intervalle_s": intervalle,
            "expire_le": str(contenu.get("expiresAt") or ""),
            "cree_le": time.time(),
        })
        return {"login_url": contenu["loginUrl"], "intervalle_s": intervalle, "expire_le": str(contenu.get("expiresAt") or "")}


def _session_expiree(en_cours: dict) -> bool:
    """Session de connexion périmée : date d'expiration COROS dépassée, ou ouverte depuis plus de 15 min."""
    texte = str(en_cours.get("expire_le") or "")
    if texte:
        try:
            limite = datetime.fromisoformat(texte.replace("Z", "+00:00"))
            if limite.tzinfo is None:
                limite = limite.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > limite:
                return True
        except ValueError:
            pass
    return time.time() - float(en_cours.get("cree_le") or 0) > 15 * 60


def _echanger_code(session: requests.Session, issuer: str, client_id: str, code: str, verificateur: str) -> dict:
    reponse = session.post(
        f"{issuer}/oauth2/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": ADRESSE_RETOUR,
            "code_verifier": verificateur,
        },
        timeout=DELAI_HTTP_S,
    )
    contenu = _json_reponse(reponse)
    if reponse.status_code != 200 or not contenu.get("access_token") or not contenu.get("refresh_token"):
        raise ErreurCoros(f"COROS n'a pas délivré les jetons de connexion ({reponse.status_code} : {_message_serveur(contenu)}).")
    return contenu


def _enregistrer_jetons(base: dict, contenu: dict, nouvelle_connexion: bool) -> dict:
    jetons = {
        "issuer": base["issuer"],
        "mcp_url": base["mcp_url"],
        "client_id": base["client_id"],
        "access_token": contenu["access_token"],
        "refresh_token": contenu.get("refresh_token") or base.get("refresh_token"),
        "token_type": str(contenu.get("token_type") or "Bearer"),
        "scope": str(contenu.get("scope") or PORTEES),
        "expires_at": time.time() + int(contenu.get("expires_in") or 3600),
        "connecte_le": _maintenant_iso() if nouvelle_connexion else base.get("connecte_le", _maintenant_iso()),
        "renouvele_le": _maintenant_iso(),
        "renouvele_epoch": time.time(),
    }
    _ecrire_json(FICHIER_JETONS, jetons)
    return jetons


def verifier_connexion() -> dict:
    """
    Interroge une fois la session de connexion en cours. Statuts : en_attente, connecte, expire, echec, aucune.
    L'interface rappelle cette fonction toutes les quelques secondes tant que l'athlète n'a pas fini sur la page COROS.
    """
    with _verrou_connexion:
        en_cours = _lire_json(FICHIER_EN_COURS)
        if not en_cours:
            return {"statut": "connecte" if _lire_json(FICHIER_JETONS) else "aucune"}
        if _session_expiree(en_cours):
            _effacer(FICHIER_EN_COURS)
            return {"statut": "expire", "message": "La page de connexion COROS a expiré : relance la connexion."}
        with requests.Session() as session:
            try:
                reponse = session.post(
                    f"{en_cours['issuer']}/api/v1/cli/login-sessions/{en_cours['session_id']}/claim",
                    headers={"X-Poll-Token": en_cours["poll_token"]},
                    timeout=DELAI_HTTP_S,
                )
            except requests.RequestException as exc:
                return {"statut": "en_attente", "login_url": en_cours["login_url"], "intervalle_s": en_cours["intervalle_s"],
                        "message": f"COROS momentanément injoignable ({type(exc).__name__}), nouvel essai..."}
            contenu = _json_reponse(reponse)
            if reponse.status_code != 200:
                _effacer(FICHIER_EN_COURS)
                return {"statut": "echec", "message": f"COROS a refusé la connexion ({reponse.status_code} : {_message_serveur(contenu)}) : recommence."}
            statut = str(contenu.get("status") or "").lower()
            if statut == "pending":
                return {"statut": "en_attente", "login_url": en_cours["login_url"], "intervalle_s": en_cours["intervalle_s"]}
            if statut in ("expired", "failed", "claimed"):
                _effacer(FICHIER_EN_COURS)
                return {
                    "statut": "expire" if statut == "expired" else "echec",
                    "message": {
                        "expired": "La page de connexion COROS a expiré : relance la connexion.",
                        "failed": "La connexion COROS a échoué : relance-la.",
                        "claimed": "Cette connexion COROS a déjà été utilisée : relance-la.",
                    }[statut],
                }
            if statut != "authorized" or not isinstance(contenu.get("loginTicket"), str):
                _effacer(FICHIER_EN_COURS)
                return {"statut": "echec", "message": f"Réponse COROS inattendue ({statut or 'vide'}) : relance la connexion."}

            try:
                separateur = "&" if "?" in en_cours["authorize_url"] else "?"
                reponse = session.get(
                    en_cours["authorize_url"] + separateur + urlencode({"login_ticket": contenu["loginTicket"]}),
                    allow_redirects=False,
                    timeout=DELAI_HTTP_S,
                )
                retour = reponse.headers.get("Location") or ""
                parametres = parse_qs(urlparse(retour).query)
                code = (parametres.get("code") or [""])[0]
                etat = (parametres.get("state") or [""])[0]
                if reponse.status_code not in (301, 302, 303, 307, 308) or not code:
                    raise ErreurCoros(f"COROS n'a pas renvoyé d'autorisation ({reponse.status_code}).")
                if etat != en_cours["state"]:
                    raise ErreurCoros("Réponse COROS incohérente (paramètre state) : connexion refusée par sécurité.")
                jetons = _echanger_code(session, en_cours["issuer"], en_cours["client_id"], code, en_cours["verifier"])
            except (ErreurCoros, requests.RequestException) as exc:
                _effacer(FICHIER_EN_COURS)
                message = str(exc) if isinstance(exc, ErreurCoros) else f"Serveur COROS injoignable ({type(exc).__name__})."
                return {"statut": "echec", "message": message + " Relance la connexion."}
            _enregistrer_jetons(en_cours, jetons, nouvelle_connexion=True)
            _effacer(FICHIER_EN_COURS)
            _effacer(FICHIER_OUTILS)
            return {"statut": "connecte"}


def etat_connexion() -> dict:
    """État local de la connexion COROS (aucun appel réseau)."""
    jetons = _lire_json(FICHIER_JETONS)
    en_cours = _lire_json(FICHIER_EN_COURS)
    if en_cours and _session_expiree(en_cours):
        _effacer(FICHIER_EN_COURS)
        en_cours = None
    etat: dict[str, Any] = {
        "connecte": bool(jetons and jetons.get("refresh_token")),
        "region": None,
        "connecte_le": None,
        "a_renouveler_avant": None,
        "connexion_en_attente": bool(en_cours),
        "login_url": en_cours.get("login_url") if en_cours else None,
        "intervalle_s": en_cours.get("intervalle_s") if en_cours else None,
        "quota_fit_restant": quota_fit_restant(),
    }
    if etat["connecte"]:
        issuer = str(jetons.get("issuer") or "")
        etat["region"] = REGIONS.get(issuer, urlparse(issuer).hostname or issuer)
        etat["connecte_le"] = jetons.get("connecte_le")
        renouvele = float(jetons.get("renouvele_epoch") or time.time())
        etat["a_renouveler_avant"] = datetime.fromtimestamp(renouvele + DUREE_RENOUVELLEMENT_J * 86400).strftime("%Y-%m-%d")
    return etat


def deconnecter() -> None:
    """Oublie la connexion COROS (jetons révoqués si COROS répond, puis effacés de cet ordinateur)."""
    with _verrou_connexion, _verrou_jetons:
        jetons = _lire_json(FICHIER_JETONS)
        if jetons and jetons.get("refresh_token"):
            try:
                requests.post(
                    f"{jetons['issuer']}/oauth2/revoke",
                    data={"token": jetons["refresh_token"], "token_type_hint": "refresh_token",
                          "client_id": jetons.get("client_id", "")},
                    timeout=10,
                )
            except requests.RequestException:
                pass
        for nom in (FICHIER_JETONS, FICHIER_EN_COURS, FICHIER_OUTILS):
            _effacer(nom)


def _renouveler(session: requests.Session, jetons: dict) -> dict:
    """
    Nouveaux jetons à partir du jeton de renouvellement. Un seul renouvellement à la fois : si un autre appel vient
    de renouveler (jeton d'accès différent et encore valide), ses jetons sont repris au lieu de renouveler à nouveau
    avec un jeton de renouvellement déjà consommé, ce qui déconnecterait le compte.
    """
    with _verrou_jetons:
        actuels = _lire_json(FICHIER_JETONS)
        if not actuels or not actuels.get("refresh_token"):
            raise CorosNonConnecte("Aucun compte COROS connecté : connecte-le dans la fenêtre ⌚ Montre (en haut de la page).")
        if (actuels.get("access_token") != jetons.get("access_token")
                and time.time() + MARGE_RENOUVELLEMENT_S < float(actuels.get("expires_at") or 0)):
            return actuels
        try:
            reponse = session.post(
                f"{actuels['issuer']}/oauth2/token",
                data={"grant_type": "refresh_token", "client_id": actuels["client_id"],
                      "refresh_token": actuels["refresh_token"]},
                timeout=DELAI_HTTP_S,
            )
        except requests.RequestException as exc:
            raise ErreurCoros(f"Serveur COROS injoignable ({type(exc).__name__}) : vérifie la connexion internet.") from exc
        contenu = _json_reponse(reponse)
        if reponse.status_code == 429 or reponse.status_code >= 500:
            # Panne passagère de COROS : la connexion est gardée, l'appel suivant réessaiera
            raise ErreurCoros(f"COROS est momentanément indisponible ({reponse.status_code}) : réessaie dans quelques minutes.")
        if reponse.status_code != 200 or not contenu.get("access_token"):
            _effacer(FICHIER_JETONS)
            raise CorosNonConnecte("La connexion COROS a expiré : reconnecte ton compte dans la fenêtre ⌚ Montre.")
        return _enregistrer_jetons(actuels, contenu, nouvelle_connexion=False)


def _jetons_valides(session: requests.Session) -> dict:
    jetons = _lire_json(FICHIER_JETONS)
    if not jetons or not jetons.get("refresh_token"):
        raise CorosNonConnecte("Aucun compte COROS connecté : connecte-le dans la fenêtre ⌚ Montre (en haut de la page).")
    if time.time() + MARGE_RENOUVELLEMENT_S < float(jetons.get("expires_at") or 0):
        return jetons
    return _renouveler(session, jetons)


# --------------------------------------------------------------------------- client MCP (JSON-RPC sur HTTP)

def _lire_reponse_mcp(reponse: requests.Response) -> dict:
    """Réponse JSON-RPC, en JSON simple ou en flux SSE (dernier événement « data »)."""
    brut = reponse.content.decode("utf-8", errors="replace")
    if not brut.strip():
        return {}
    if "text/event-stream" in (reponse.headers.get("Content-Type") or ""):
        evenements, courant = [], []
        for ligne in brut.splitlines():
            if not ligne.strip():
                if courant:
                    evenements.append("\n".join(courant))
                    courant = []
                continue
            if ligne.startswith("data:"):
                courant.append(ligne[5:].lstrip())
        if courant:
            evenements.append("\n".join(courant))
        brut = evenements[-1] if evenements else "{}"
    try:
        contenu = json.loads(brut)
    except ValueError as exc:
        raise ErreurCoros("Réponse illisible du serveur COROS.") from exc
    return contenu if isinstance(contenu, dict) else {}


class ClientCoros:
    """Appels aux outils du serveur MCP officiel de COROS (sans session côté serveur, « stateless »)."""

    def __init__(self) -> None:
        self.http = requests.Session()
        try:
            self.jetons = _jetons_valides(self.http)
        except Exception:
            self.http.close()
            raise
        self._numero = 0
        self._initialise = False

    def __enter__(self) -> "ClientCoros":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.http.close()

    def _envoyer(self, methode: str, parametres: dict | None = None) -> dict:
        for tentative in (1, 2):
            self._numero += 1
            try:
                reponse = self.http.post(
                    self.jetons["mcp_url"],
                    json={"jsonrpc": "2.0", "id": self._numero, "method": methode, "params": parametres or {}},
                    headers={
                        "Authorization": f"{self.jetons.get('token_type') or 'Bearer'} {self.jetons['access_token']}",
                        "Accept": "application/json, text/event-stream",
                    },
                    timeout=DELAI_HTTP_S,
                )
            except requests.RequestException as exc:
                raise ErreurCoros(f"Serveur COROS injoignable ({type(exc).__name__}) : vérifie la connexion internet.") from exc
            if reponse.status_code == 401 and tentative == 1:
                self.jetons = _renouveler(self.http, self.jetons)
                continue
            if reponse.status_code == 401:
                raise CorosNonConnecte("COROS refuse la connexion : reconnecte ton compte dans la fenêtre ⌚ Montre.")
            if reponse.status_code == 429:
                raise ErreurCoros("COROS limite le nombre de requêtes : réessaie dans quelques minutes.")
            if reponse.status_code >= 400:
                raise ErreurCoros(f"Le serveur COROS a répondu {reponse.status_code} à la requête « {methode} ».")
            contenu = _lire_reponse_mcp(reponse)
            erreur = contenu.get("error")
            if erreur:
                message = erreur.get("message") if isinstance(erreur, dict) else erreur
                raise ErreurCoros(f"COROS a refusé « {methode} » : {str(message)[:200]}")
            resultat = contenu.get("result")
            return resultat if isinstance(resultat, dict) else {}
        raise ErreurCoros("COROS refuse la connexion.")  # pragma: no cover (boucle de deux essais)

    def _initialiser(self) -> None:
        if not self._initialise:
            self._envoyer("initialize", {
                "protocolVersion": VERSION_PROTOCOLE_MCP,
                "capabilities": {},
                "clientInfo": {"name": NOM_CLIENT, "version": "1.0.0"},
            })
            self._initialise = True

    def outil(self, nom: str, arguments: dict | None = None) -> dict:
        """Appelle un outil COROS ; lève ErreurCoros si COROS signale une erreur (isError)."""
        self._initialiser()
        resultat = self._envoyer("tools/call", {"name": nom, "arguments": arguments or {}})
        if resultat.get("isError"):
            raise ErreurOutilCoros(f"COROS ({nom}) : {texte_resultat(resultat)[:300] or 'erreur sans détail'}")
        return resultat

    def lister_outils(self) -> list[dict]:
        self._initialiser()
        outils: list[dict] = []
        curseur = None
        for _ in range(20):
            resultat = self._envoyer("tools/list", {"cursor": curseur} if curseur else {})
            outils.extend(o for o in resultat.get("tools") or [] if isinstance(o, dict))
            curseur = resultat.get("nextCursor")
            if not isinstance(curseur, str) or not curseur:
                break
        _ecrire_json(FICHIER_OUTILS, {"recupere_le": _maintenant_iso(), "outils": outils})
        return outils


# --------------------------------------------------------------------------- lecture tolérante des réponses COROS

def texte_resultat(resultat: dict) -> str:
    morceaux = [
        str(c.get("text") or "") for c in resultat.get("content") or []
        if isinstance(c, dict) and c.get("type") == "text"
    ]
    return "\n".join(m for m in morceaux if m)


def donnees_resultat(resultat: dict) -> Any:
    """Données structurées d'une réponse : structuredContent, sinon texte JSON ; None pour du texte libre."""
    structure = resultat.get("structuredContent")
    if isinstance(structure, (dict, list)) and structure:
        return structure
    texte = texte_resultat(resultat).strip()
    if texte[:1] in ("{", "["):
        try:
            return json.loads(texte)
        except ValueError:
            return None
    return None


def _dictionnaires(objet: Any) -> Iterator[dict]:
    if isinstance(objet, dict):
        yield objet
        for valeur in objet.values():
            yield from _dictionnaires(valeur)
    elif isinstance(objet, list):
        for valeur in objet:
            yield from _dictionnaires(valeur)


def _cle(d: dict, *noms: str) -> Any:
    """Valeur d'une des clés (casse et soulignés ignorés)."""
    index = {re.sub(r"[_\s-]", "", str(k)).lower(): v for k, v in d.items()}
    for nom in noms:
        valeur = index.get(re.sub(r"[_\s-]", "", nom).lower())
        if valeur not in (None, ""):
            return valeur
    return None


_RE_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b|\b(20\d{2})(\d{2})(\d{2})\b|\b(\d{2})/(\d{2})/(20\d{2})\b")


def _date_iso(valeur: Any) -> str | None:
    """Date ISO tirée de 2026-10-03, 20261003, 03/10/2026 ou d'un horodatage (secondes ou millisecondes)."""
    if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
        if 19000101 <= valeur <= 21001231:
            valeur = str(int(valeur))
        elif valeur > 10_000_000_000:
            return datetime.fromtimestamp(valeur / 1000.0).date().isoformat()
        elif valeur > 100_000_000:
            return datetime.fromtimestamp(valeur).date().isoformat()
        else:
            return None
    m = _RE_DATE.search(str(valeur or ""))
    if not m:
        return None
    if m.group(1):
        a, mo, j = m.group(1), m.group(2), m.group(3)
    elif m.group(4):
        a, mo, j = m.group(4), m.group(5), m.group(6)
    else:
        j, mo, a = m.group(7), m.group(8), m.group(9)
    try:
        return date(int(a), int(mo), int(j)).isoformat()
    except ValueError:
        return None


def _duree_min(texte: Any) -> float | None:
    """Durée en minutes : 2:12:38, 45:10 (min:s), 1h 30min, 3600 (secondes)..."""
    if isinstance(texte, (int, float)) and not isinstance(texte, bool):
        return round(float(texte) / 60.0, 2) if texte > 0 else None
    s = str(texte or "")
    m = re.search(r"(\d+):(\d{2}):(\d{2})", s)
    if m:
        return round(int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 60.0, 2)
    m = re.search(r"(\d+):(\d{2})(?!\d)", s)
    if m:
        return round(int(m.group(1)) + int(m.group(2)) / 60.0, 2)
    m = re.search(r"(?:(\d+)\s*h)?\s*(\d+)\s*min", s)
    if m:
        return float(int(m.group(1) or 0) * 60 + int(m.group(2)))
    return None


def _distance_km(texte: Any) -> float | None:
    s = str(texte or "").replace(" ", " ").replace("\xa0", " ")
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*km\b", s, re.I)
    if m:
        return round(float(m.group(1).replace(",", ".")), 2)
    m = re.search(r"(\d{1,3}(?:[ ,]\d{3})+|\d+(?:\.\d+)?)\s*m\b", s)
    if m:
        return round(float(re.sub(r"[ ,]", "", m.group(1))) / 1000.0, 2)
    return None


def _distance_json(valeur: Any) -> float | None:
    """Distance d'une réponse JSON : texte (« 12.03 km »), ou nombre en mètres (au-delà de 300) ou en km."""
    if isinstance(valeur, str):
        return _distance_km(valeur)
    if isinstance(valeur, (int, float)) and not isinstance(valeur, bool) and valeur > 0:
        return round(float(valeur) / 1000.0, 2) if valeur > 300 else round(float(valeur), 2)
    return None


def _nombre(motifs: list[str], texte: str, mini: float, maxi: float) -> float | None:
    for motif in motifs:
        for m in re.finditer(motif, texte, re.I):
            try:
                valeur = float(m.group(1).replace(",", "."))
            except (IndexError, ValueError):
                continue
            if mini <= valeur <= maxi:
                return valeur
    return None


def type_sport_coros(code: Any) -> str:
    try:
        n = int(code)
    except (TypeError, ValueError):
        return "other"
    return _SPORTS_COROS.get(n) or _SPORTS_COROS_CENTAINE.get(n // 100, "other")


def analyser_activites(resultat: dict) -> list[dict]:
    """
    Activités de querySportRecords : [{label_id, sport_type, date, duree_min, distance_km, nom}].
    Lève FormatCorosInattendu si la réponse annonce des activités sans leurs identifiants.
    """
    activites: dict[str, dict] = {}
    donnees = donnees_resultat(resultat)
    if donnees is not None:
        for d in _dictionnaires(donnees):
            label = _cle(d, "labelId", "label_id")
            if label is None:
                continue
            activites[str(label)] = {
                "label_id": str(label),
                "sport_type": _cle(d, "sportType", "sport_type", "sportCode", "mode"),
                "date": _date_iso(_cle(d, "date", "happenDay", "day", "startDay", "startTime", "startTimestamp")),
                "duree_min": _duree_min(_cle(d, "duration", "totalTime", "workoutTime", "durationText")),
                "distance_km": _distance_json(_cle(d, "distanceText", "distanceKm", "distance")),
                "nom": _cle(d, "name", "title", "sportName"),
            }
        if activites:
            return list(activites.values())

    texte = texte_resultat(resultat)
    for bloc in re.split(r"\n(?=\s*\d+\.\s)", texte):
        label = None
        for motif in (r"label\s*id\s*[:=]\s*[\"']?([0-9A-Za-z_-]{4,})", r"\blabelId\b\W{0,3}([0-9A-Za-z_-]{4,})",
                      r"\bactivity\s*id\s*[:=]\s*[\"']?([0-9A-Za-z_-]{4,})"):
            m = re.search(motif, bloc, re.I)
            if m:
                label = m.group(1)
                break
        if not label:
            continue
        sport_type = None
        for motif in (r"sport\s*type\s*(?:code)?\s*[:=]\s*(\d+)", r"\bsportType\b\W{0,3}(\d+)",
                      r"sport\s*code\s*[:=]\s*(\d+)", r"\bSport\((\d+)\)"):
            m = re.search(motif, bloc, re.I)
            if m:
                sport_type = int(m.group(1))
                break
        entete = bloc.strip().splitlines()[0] if bloc.strip() else ""
        nom = re.sub(r"^\s*\d+\.\s*", "", entete)
        nom = re.split(r"\s+[—–-]\s+\d{4}-\d{2}-\d{2}", nom)[0].strip()
        duree = re.search(r"(?:duration|workout\s*time|time)\s*[:=]\s*([0-9:hmin ]+)", bloc, re.I)
        distance = re.search(r"distance\s*[:=]\s*([0-9.,\s]+(?:km|m)\b)", bloc, re.I)
        activites[label] = {
            "label_id": label,
            "sport_type": sport_type,
            "date": _date_iso(bloc),
            "duree_min": _duree_min(duree.group(1)) if duree else None,
            "distance_km": _distance_km(distance.group(1)) if distance else None,
            "nom": None if re.fullmatch(r"Sport\(\d+\)", nom or "") else (nom or None),
        }
    if not activites and re.search(r"\(\s*[1-9]\d*\s+records?\s*\)|^\s*1\.\s", texte, re.I | re.M):
        raise FormatCorosInattendu(
            "La liste des activités COROS n'a pas le format attendu (identifiants introuvables) : "
            "lance « Exporter un diagnostic » dans la fenêtre Montre et transmets le fichier."
        )
    return list(activites.values())


def analyser_detail(resultat: dict) -> dict:
    """Résumé d'une activité (getActivityDetail) : FC, puissance, durée, distance, dénivelé, charge."""
    donnees = donnees_resultat(resultat)
    if isinstance(donnees, (dict, list)):
        for d in _dictionnaires(donnees):
            if _cle(d, "avgHr", "avgHeartRate", "averageHeartRate") is not None:
                return {
                    "bpm_moy": int(float(_cle(d, "avgHr", "avgHeartRate", "averageHeartRate") or 0)),
                    "bpm_max": int(float(_cle(d, "maxHr", "maxHeartRate") or 0)),
                    "puissance_moy": int(float(_cle(d, "avgPower", "averagePower") or 0)),
                    "denivele_pos": int(float(_cle(d, "elevGain", "totalAscent", "ascent") or 0)),
                    "charge": float(_cle(d, "trainingLoad") or 0),
                    "duree_min": _duree_min(_cle(d, "totalTime", "workoutTime", "duration")),
                    "distance_km": None,
                }
    texte = texte_resultat(resultat)
    temps = re.search(r"(?:workout\s*time|duration|total\s*time)\s*[:=]\s*([0-9:hmin ]+)", texte, re.I)
    distance = re.search(r"distance\s*[:=]\s*([0-9.,\s]+(?:km|m)\b)", texte, re.I)
    return {
        "bpm_moy": int(_nombre([r"av(?:erage|g)\.?\s*heart\s*rate\s*[:=]\s*(\d{2,3})", r"av(?:erage|g)\.?\s*hr\s*[:=]\s*(\d{2,3})"], texte, 30, 230) or 0),
        "bpm_max": int(_nombre([r"max(?:imum)?\.?\s*heart\s*rate\s*[:=]\s*(\d{2,3})", r"max(?:imum)?\.?\s*hr\s*[:=]\s*(\d{2,3})"], texte, 30, 240) or 0),
        "puissance_moy": int(_nombre([r"av(?:erage|g)\.?\s*power\s*[:=]\s*(\d{1,4})"], texte, 1, 2000) or 0),
        "denivele_pos": int(_nombre([r"(?:elevation\s*gain|total\s*ascent|ascent)\s*[:=]\s*(\d{1,5})"], texte, 0, 20000) or 0),
        "charge": float(_nombre([r"training\s*load\s*[:=]\s*(\d{1,4}(?:\.\d+)?)"], texte, 0, 2000) or 0),
        "duree_min": _duree_min(temps.group(1)) if temps else None,
        "distance_km": _distance_km(distance.group(1)) if distance else None,
    }


# Motifs des valeurs quotidiennes de récupération (texte COROS), du plus précis au plus général.
_MOTIFS_JOUR = {
    "hrv": ([r"(?:average|avg|daily|night(?:ly)?|sleep)[^\n\d]{0,40}?(\d{2,3}(?:\.\d+)?)\s*ms",
             r"\bhrv\b[^\n\d]{0,30}?(\d{2,3}(?:\.\d+)?)\s*ms", r"(\d{2,3}(?:\.\d+)?)\s*ms"], 5, 300),
    "fc_repos": ([r"resting[^\n\d]{0,40}?(\d{2,3})\s*(?:bpm)?", r"\brhr\b[^\n\d]{0,20}?(\d{2,3})", r"(\d{2,3})\s*bpm"],
                 FC_REPOS_MIN_PLAUSIBLE, FC_REPOS_MAX_PLAUSIBLE),
    "sommeil": ([r"sleep\s*score\s*[:=]?\s*(\d{1,3})", r"\bscore\s*[:=]\s*(\d{1,3})"], 0, 100),
}
_CLES_JSON_JOUR = {
    "hrv": ("avgSleepHrv", "sleepHrv", "avgHrv", "hrv", "dailyHrv", "nightHrv"),
    "fc_repos": ("restingHeartRate", "rhr", "restingHr", "restHr"),
    "sommeil": ("sleepScore", "score"),
}
_MOTS_PLAGE = re.compile(r"range|normal|baseline|plage|référence|reference", re.I)


def valeurs_par_jour(resultat: dict, mesure: str) -> dict[str, int]:
    """Valeur quotidienne (hrv, fc_repos ou sommeil) par date ISO, lue dans une réponse COROS."""
    motifs, mini, maxi = _MOTIFS_JOUR[mesure]
    valeurs: dict[str, int] = {}
    donnees = donnees_resultat(resultat)
    if donnees is not None:
        for d in _dictionnaires(donnees):
            jour = _date_iso(_cle(d, "date", "happenDay", "day", "wakeUpDate", "dateTime", "timestamp"))
            brut = _cle(d, *_CLES_JSON_JOUR[mesure])
            try:
                valeur = float(brut)
            except (TypeError, ValueError):
                continue
            if jour and mini <= valeur <= maxi:
                valeurs[jour] = int(round(valeur))
        if valeurs:
            return valeurs

    texte = texte_resultat(resultat)
    reperes = [(m.start(), _date_iso(m.group(0))) for m in _RE_DATE.finditer(texte)]
    for i, (debut, jour) in enumerate(reperes):
        if not jour or jour in valeurs:
            continue
        fin = reperes[i + 1][0] if i + 1 < len(reperes) else len(texte)
        # Le bloc d'une date va jusqu'à la date suivante ; une fenêtre de sommeil « 00:28 - 08:30 » répète la même date
        bloc = texte[debut:fin]
        lignes = [l for l in bloc.splitlines() if not _MOTS_PLAGE.search(l)]
        valeur = _nombre(motifs, "\n".join(lignes), mini, maxi)
        if valeur is None:
            continue
        valeurs[jour] = int(round(valeur))
    return valeurs


def analyser_recuperation(resultat: dict) -> int | None:
    """Pourcentage de récupération actuel (queryRecoveryStatus)."""
    donnees = donnees_resultat(resultat)
    if donnees is not None:
        for d in _dictionnaires(donnees):
            brut = _cle(d, "recoveryPercent", "recoveryPct", "recovery", "percent", "value")
            try:
                valeur = float(brut)
            except (TypeError, ValueError):
                continue
            if 0 <= valeur <= 100:
                return int(round(valeur))
    valeur = _nombre([r"recover(?:y|ed)[^\n\d%]{0,40}?(\d{1,3}(?:\.\d+)?)\s*%", r"(\d{1,3}(?:\.\d+)?)\s*%"],
                     texte_resultat(resultat), 0, 100)
    return int(round(valeur)) if valeur is not None else None


def extraire_liens(resultat: dict) -> list[str]:
    """Liens de téléchargement (fichiers FIT d'abord) d'une réponse COROS."""
    candidats: list[str] = []
    for d in _dictionnaires(resultat.get("structuredContent") or {}):
        for valeur in d.values():
            if isinstance(valeur, str) and valeur.startswith(("http://", "https://")):
                candidats.append(valeur)
    for c in resultat.get("content") or []:
        if isinstance(c, dict) and c.get("type") == "resource_link" and isinstance(c.get("uri"), str):
            candidats.append(c["uri"])
    candidats += re.findall(r"https?://[^\s\"'<>()\[\]]+", texte_resultat(resultat))
    propres = []
    for lien in candidats:
        lien = lien.rstrip(".,;:")
        if lien not in propres:
            propres.append(lien)
    return sorted(propres, key=lambda l: (".fit" not in l.lower() and "fit" not in l.lower()))


def extraire_fichiers_joints(resultat: dict) -> list[bytes]:
    """Fichiers joints en base64 (contenu MCP de type « resource » avec blob)."""
    fichiers = []
    for c in resultat.get("content") or []:
        if not isinstance(c, dict):
            continue
        ressource = c.get("resource") if c.get("type") == "resource" else (c if c.get("type") == "blob" else None)
        blob = ressource.get("blob") if isinstance(ressource, dict) else None
        if isinstance(blob, str):
            try:
                fichiers.append(base64.b64decode(blob))
            except ValueError:
                continue
    return fichiers


# --------------------------------------------------------------------------- fichiers FIT et quota COROS

def _demandes_fit_24h() -> list[float]:
    contenu = _lire_json(FICHIER_QUOTA) or {}
    limite = time.time() - 24 * 3600
    return [t for t in contenu.get("demandes") or [] if isinstance(t, (int, float)) and t > limite]


def quota_fit_restant() -> int:
    return max(0, QUOTA_FIT_24H - len(_demandes_fit_24h()))


def _reserver_fichier_fit() -> None:
    with _verrou_quota:
        demandes = _demandes_fit_24h()
        if len(demandes) >= QUOTA_FIT_24H:
            raise QuotaFitAtteint(
                "Limite COROS de 50 fichiers détaillés par 24 h atteinte : les séances arrivent en résumé, "
                "« Enrichir les séances » (menu ⌚ de l'en-tête) les complétera plus tard."
            )
        demandes.append(time.time())
        _ecrire_json(FICHIER_QUOTA, {"demandes": demandes})


def _contenu_fit(donnees: bytes) -> bytes:
    """Octets FIT, extraits d'une archive zip si COROS en renvoie une."""
    if donnees[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(donnees)) as archive:
            for nom in archive.namelist():
                if nom.lower().endswith(".fit"):
                    return archive.read(nom)
        raise FitInvalide("Archive COROS sans fichier FIT.")
    return donnees


_RE_QUOTA = re.compile(r"quota|limit(?:e)?\s+(?:reached|exceeded|atteinte)|too many", re.I)
_RE_EN_COURS = re.compile(r"still in progress|status:\s*in progress", re.I)
MESSAGE_QUOTA_COROS = "COROS refuse de nouveaux fichiers détaillés aujourd'hui (limite de 50 par 24 h)."


def _outil_fit(client: ClientCoros, nom: str, arguments: dict) -> dict:
    """Appel d'un outil de fichiers FIT (compté dans la limite) ; la limite atteinte côté COROS lève QuotaFitAtteint."""
    _reserver_fichier_fit()
    try:
        resultat = client.outil(nom, arguments)
    except ErreurOutilCoros as exc:
        if _RE_QUOTA.search(str(exc)):
            raise QuotaFitAtteint(MESSAGE_QUOTA_COROS) from exc
        raise
    # Un texte qui parle de quota sans fournir de fichier : la limite est atteinte
    if _RE_QUOTA.search(texte_resultat(resultat)) and not extraire_liens(resultat) and not extraire_fichiers_joints(resultat):
        raise QuotaFitAtteint(MESSAGE_QUOTA_COROS)
    return resultat


def telecharger_fit(client: ClientCoros, label_id: str, sport_type: Any) -> bytes | None:
    """
    Fichier FIT d'une activité, None si elle est encore en cours. Lève QuotaFitAtteint au-delà de 50 par 24 h,
    ErreurOutilCoros si COROS refuse cette activité, FormatCorosInattendu s'il ne fournit aucun fichier.
    """
    arguments = {"labelId": str(label_id), "sportType": int(sport_type) if sport_type is not None else 0}
    resultat = _outil_fit(client, "queryActivityFitFileDownloadUrls", arguments)
    if _RE_EN_COURS.search(texte_resultat(resultat)):
        return None
    for lien in extraire_liens(resultat):
        if not _adresse_autorisee(lien):
            continue
        try:
            # Lien signé : surtout pas de jeton COROS dans cette requête (hôte de stockage tiers)
            reponse = requests.get(lien, timeout=DELAI_FIT_S)
        except requests.RequestException:
            continue
        if reponse.status_code == 200 and reponse.content:
            return _contenu_fit(reponse.content)
    joints = extraire_fichiers_joints(resultat)
    if not joints:
        resultat = _outil_fit(client, "downloadActivityFitFiles", arguments)
        if _RE_EN_COURS.search(texte_resultat(resultat)):
            return None
        joints = extraire_fichiers_joints(resultat)
    if joints:
        return _contenu_fit(joints[0])
    raise FormatCorosInattendu("COROS n'a fourni ni lien ni fichier FIT pour cette activité.")


# --------------------------------------------------------------------------- activités

def identifiant_activite(label_id: Any, sport_type: Any) -> str:
    """Identifiant d'une activité COROS dans la base : coros_<code sport>_<labelId>."""
    try:
        code = int(sport_type)
    except (TypeError, ValueError):
        code = 0
    return f"coros_{code}_{label_id}"


def lire_identifiant(activity_id: str) -> tuple[str, int] | None:
    """(labelId, code sport) d'un identifiant coros_..., None pour une activité d'une autre source."""
    m = re.fullmatch(r"coros_(-?\d+)_(.+)", str(activity_id or ""))
    return (m.group(2), int(m.group(1))) if m else None


def lister_activites(client: ClientCoros, debut: date, fin: date) -> list[dict]:
    """Activités COROS entre deux dates (par tranches de 10 jours), de la plus ancienne à la plus récente."""
    activites: dict[str, dict] = {}
    jour = debut
    while jour <= fin:
        fin_tranche = min(fin, jour + timedelta(days=JOURS_PAR_REQUETE_ACTIVITES - 1))
        resultat = client.outil("querySportRecords", {
            "startDate": jour.strftime("%Y%m%d"),
            "endDate": fin_tranche.strftime("%Y%m%d"),
            "limit": ACTIVITES_PAR_REQUETE,
        })
        for activite in analyser_activites(resultat):
            activites[activite["label_id"]] = activite
        jour = fin_tranche + timedelta(days=1)
    return sorted(activites.values(), key=lambda a: (a.get("date") or "", a["label_id"]))


def activite_depuis_resume(enregistrement: dict, detail: dict | None, profil: dict) -> dict:
    """Séance sans fichier FIT (quota atteint, fichier indisponible) : résumé de la liste et du détail COROS."""
    detail = detail or {}
    sport = type_sport_coros(enregistrement.get("sport_type"))
    canon = canoniser_discipline(sport)
    duree_min = float(enregistrement.get("duree_min") or detail.get("duree_min") or 0.0)
    bpm_moy = int(detail.get("bpm_moy") or 0)
    puissance = int(detail.get("puissance_moy") or 0)
    estimation_fc = profil.get("estimation_z2_auto") or {}
    temps_z2, temps_z3 = repartir_temps_zones([], duree_min, bpm_moy, int(profil.get("plafond_z2_bpm") or 149))
    charge = float(detail.get("charge") or 0.0) or (
        estimer_charge_si_absente(
            duree_min, bpm_moy, puissance, int(profil.get("ftp_velo_w") or 220), sport,
            float(estimation_fc.get("fc_repos_bpm") or 52.0), float(estimation_fc.get("fc_max_estimee_bpm") or 195.0),
        ) if duree_min > 0 else 0.0
    )
    return {
        "date_act": enregistrement.get("date") or date.today().isoformat(),
        "sport": sport,
        "nom_seance": enregistrement.get("nom") or LIBELLES_DISCIPLINE.get(canon, "Séance"),
        "distance_km": float(enregistrement.get("distance_km") or detail.get("distance_km") or 0.0),
        "duree_min": round(duree_min, 2),
        "bpm_moy": bpm_moy,
        "bpm_max": int(detail.get("bpm_max") or 0),
        "temps_z2_min": temps_z2,
        "temps_z3_plus_min": temps_z3,
        "decouplage_pct": 0.0,
        "puissance_moy": puissance,
        "np_watts": 0,
        "variability_index": 0.0,
        "cadence_moy": 0,
        "te_aerobie": 0.0,
        "te_anaerobie": 0.0,
        "training_load": round(charge, 1),
        "tss": 0.0,
        "denivele_pos": int(detail.get("denivele_pos") or 0),
        "swolf": 0,
        "dynamiques": {},
        "laps": [],
        "zones_fc": [],
        "courbe": [],
        "source_donnees": "coros_resume",
    }


def seance_depuis_fichier_fit(contenu: bytes, profil: dict, nom_seance: str | None = None) -> dict | None:
    """Séance complète lue dans un fichier FIT COROS ; None si le fichier est illisible (la séance reste en résumé)."""
    try:
        seance = activite_depuis_fit(decoder_fit(contenu), profil, nom_seance=nom_seance)
    except Exception as exc:  # fichier abîmé ou cas non prévu : ne bloque pas le reste de la synchro
        print(f"[COROS] Fichier FIT illisible ({type(exc).__name__} : {exc})", flush=True)
        return None
    seance["source_donnees"] = "coros_fit"
    return seance


def collecter_activite(client: ClientCoros, enregistrement: dict, profil: dict, fit_autorise: bool = True) -> dict:
    """
    Séance complète depuis le fichier FIT ; en résumé si le fichier manque (activité en cours, quota atteint, fichier
    illisible). La clé « quota_atteint » signale que la limite COROS de fichiers FIT a été atteinte pendant l'appel.
    """
    quota_atteint = False
    if fit_autorise:
        contenu = None
        try:
            contenu = telecharger_fit(client, enregistrement["label_id"], enregistrement.get("sport_type"))
        except QuotaFitAtteint:
            quota_atteint = True
        except (FitInvalide, FormatCorosInattendu, ErreurOutilCoros) as exc:
            # Problème propre à cette activité : elle arrive en résumé. Une panne (réseau, connexion) interrompt
            # la synchro (les séances déjà enregistrées sont gardées).
            print(f"[COROS] Fichier FIT indisponible pour {enregistrement['label_id']} : {exc}", flush=True)
        if contenu:
            seance = seance_depuis_fichier_fit(contenu, profil, enregistrement.get("nom"))
            if seance:
                return seance
    detail = None
    try:
        detail = analyser_detail(client.outil("getActivityDetail", {
            "labelId": str(enregistrement["label_id"]),
            "sportType": int(enregistrement.get("sport_type") or 0),
        }))
    except ErreurOutilCoros as exc:
        print(f"[COROS] Détail indisponible pour {enregistrement['label_id']} : {exc}", flush=True)
    seance = activite_depuis_resume(enregistrement, detail, profil)
    seance["quota_atteint"] = quota_atteint
    return seance


# --------------------------------------------------------------------------- récupération (HRV, FC de repos, sommeil)

def synchroniser_recuperation(client: ClientCoros, jours: int = 7) -> dict:
    """
    HRV de nuit, FC de repos et score de sommeil des derniers jours, récupération du jour (en « Training Readiness »).
    Même bilan que la synchro Garmin : {'jours', 'hrv', 'fc_repos', 'sommeil', 'readiness', 'erreurs'}.
    """
    par_jour: dict[str, dict[str, int]] = {}
    erreurs: dict[str, str] = {}
    for mesure, outil, arguments in (
        ("hrv", "querySleepHrv", {"days": min(7, jours)}),
        ("fc_repos", "queryRestingHeartRate", {"days": jours}),
        ("sommeil", "querySleepOverview", {"days": jours}),
    ):
        try:
            for jour, valeur in valeurs_par_jour(client.outil(outil, arguments), mesure).items():
                par_jour.setdefault(jour, {})[mesure] = valeur
        except ErreurCoros as exc:
            erreurs[mesure] = str(exc)[:200]
    try:
        recuperation = analyser_recuperation(client.outil("queryRecoveryStatus"))
        if recuperation is not None:
            par_jour.setdefault(date.today().isoformat(), {})["readiness"] = recuperation
    except ErreurCoros as exc:
        erreurs["readiness"] = str(exc)[:200]

    with get_connection() as conn:
        for jour, valeurs in par_jour.items():
            sauvegarder_etat_physiologique(
                conn, jour, valeurs.get("hrv"), valeurs.get("fc_repos"), valeurs.get("sommeil"),
                valeurs.get("readiness"), None,
            )
    bilan = {
        "jours": jours,
        "hrv": sum(1 for v in par_jour.values() if "hrv" in v),
        "fc_repos": sum(1 for v in par_jour.values() if "fc_repos" in v),
        "sommeil": sum(1 for v in par_jour.values() if "sommeil" in v),
        "readiness": sum(1 for v in par_jour.values() if "readiness" in v),
        "erreurs": erreurs,
    }
    print(
        f"[Sync récupération COROS] {jours} jour(s) : HRV {bilan['hrv']}, FC repos {bilan['fc_repos']}, "
        f"sommeil {bilan['sommeil']}, récupération {bilan['readiness']}",
        flush=True,
    )
    for mesure, detail in erreurs.items():
        print(f"[Sync récupération COROS] Échec lecture {mesure} -> {detail}", flush=True)
    return bilan


# --------------------------------------------------------------------------- diagnostic

def exporter_diagnostic(chemin: str) -> dict:
    """
    Enregistre les réponses brutes de COROS (liste des outils et de leurs paramètres, réponses des lectures, ce que
    l'application en a compris) pour adapter la lecture à un vrai compte. Aucun jeton, aucun fichier FIT demandé.
    """
    aujourd_hui = date.today()
    rapport: dict[str, Any] = {"genere_le": _maintenant_iso(), "application": NOM_CLIENT, "reponses": {}, "lecture": {}}
    with ClientCoros() as client:
        rapport["serveur"] = client.jetons.get("issuer")
        try:
            rapport["outils"] = [
                {cle: outil.get(cle) for cle in ("name", "description", "inputSchema", "outputSchema") if cle in outil}
                for outil in client.lister_outils()
            ]
        except ErreurCoros as exc:
            rapport["outils"] = {"erreur": str(exc)}
        lectures = (
            ("querySportRecords", {"startDate": (aujourd_hui - timedelta(days=14)).strftime("%Y%m%d"),
                                   "endDate": aujourd_hui.strftime("%Y%m%d"), "limit": 5}),
            ("querySleepHrv", {"days": 3}),
            ("queryRestingHeartRate", {"days": 3}),
            ("querySleepOverview", {"days": 3}),
            ("queryRecoveryStatus", {}),
            ("queryDevices", {}),
            # Calendrier des 7 prochains jours : format des séances planifiées (envoi des séances du plan)
            ("queryTrainingSchedule", {"startDate": aujourd_hui.strftime("%Y%m%d"),
                                       "endDate": (aujourd_hui + timedelta(days=7)).strftime("%Y%m%d")}),
        )
        resultats: dict[str, dict] = {}
        for nom, arguments in lectures:
            try:
                resultats[nom] = client.outil(nom, arguments)
                rapport["reponses"][nom] = {"arguments": arguments, "resultat": resultats[nom]}
            except ErreurCoros as exc:
                rapport["reponses"][nom] = {"arguments": arguments, "erreur": str(exc)}
        activites: list[dict] = []
        if "querySportRecords" in resultats:
            try:
                activites = analyser_activites(resultats["querySportRecords"])
            except FormatCorosInattendu as exc:
                rapport["lecture"]["activites_erreur"] = str(exc)
        rapport["lecture"]["activites"] = activites
        if activites:
            premiere = {"labelId": str(activites[0]["label_id"]), "sportType": int(activites[0].get("sport_type") or 0)}
            for nom in ("getActivityDetail", "queryActivityLapData"):
                try:
                    resultats[nom] = client.outil(nom, premiere)
                    rapport["reponses"][nom] = {"arguments": premiere, "resultat": resultats[nom]}
                except ErreurCoros as exc:
                    rapport["reponses"][nom] = {"arguments": premiere, "erreur": str(exc)}
            if "getActivityDetail" in resultats:
                rapport["lecture"]["detail_premiere_activite"] = analyser_detail(resultats["getActivityDetail"])
        for mesure, nom in (("hrv", "querySleepHrv"), ("fc_repos", "queryRestingHeartRate"), ("sommeil", "querySleepOverview")):
            if nom in resultats:
                rapport["lecture"][mesure] = valeurs_par_jour(resultats[nom], mesure)
        if "queryRecoveryStatus" in resultats:
            rapport["lecture"]["recuperation"] = analyser_recuperation(resultats["queryRecoveryStatus"])

    Path(chemin).parent.mkdir(parents=True, exist_ok=True)
    Path(chemin).write_text(json.dumps(rapport, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return {
        "chemin": str(chemin),
        "nb_outils": len(rapport["outils"]) if isinstance(rapport.get("outils"), list) else 0,
        "activites_reconnues": len(activites),
    }
