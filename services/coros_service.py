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
import json
import os
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import requests

import config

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


# --------------------------------------------------------------------------- activités


# --------------------------------------------------------------------------- récupération (HRV, FC de repos, sommeil)


# --------------------------------------------------------------------------- diagnostic

