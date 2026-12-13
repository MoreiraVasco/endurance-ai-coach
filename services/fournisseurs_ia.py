"""
Fournisseurs d'IA acceptés par le coach : catalogue affiché dans la fenêtre ⚙, contrôle des adresses, vérification des
clés et liste des modèles disponibles. Rien ici ne demande de génération : aucun quota n'est consommé.

Trois manières d'appeler une IA (« protocoles »), en plus du SDK de Google pour Gemini :
- « openai » : POST /chat/completions, le format commun à OpenAI, Mistral, OpenRouter et à la plupart des autres
  services et serveurs locaux (llama.cpp, LM Studio, vLLM) ;
- « ollama » : l'API propre à Ollama, la seule qui permette de choisir la taille du contexte. Avec sa taille par défaut
  (4 096 tokens sur une petite carte), la demande du coach ne tiendrait pas ;
- « anthropic » : le SDK officiel d'Anthropic, pour Claude.
"""
from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

import anthropic
import requests

from services import gemini_client
from services.gemini_client import ErreurIA

URL_ANTHROPIC = "https://api.anthropic.com"
PORT_OLLAMA = 11434
DELAI_VERIFICATION_SEC = 15
CONTEXTE_MIN_CONSEILLE = 20480  # tokens : demande du coach (6 000 environ) et sa réponse

# « conseilles » : présélectionnés dans cet ordre s'ils sont dans la liste renvoyée par le service.
FOURNISSEURS: dict[str, dict[str, Any]] = {
    "gemini": {
        "libelle": "Google Gemini",
        "destinataire": "Google",
        "lien_cle": "https://aistudio.google.com/apikey",
        "exemple_cle": "AIza...",
        "note": "Clé gratuite sur Google AI Studio. Les quotas gratuits sont comptés par projet Google : deux clés d'un "
                "même projet partagent le même quota.",
    },
    "mistral": {
        "libelle": "Mistral",
        "destinataire": "Mistral AI",
        "protocole": "openai",
        "adresse": "https://api.mistral.ai/v1",
        "lien_cle": "https://console.mistral.ai/api-keys",
        "conseilles": ("mistral-large-latest", "mistral-medium-latest"),
        "note": "Clé à créer sur console.mistral.ai.",
    },
    "openai": {
        "libelle": "OpenAI (GPT)",
        "destinataire": "OpenAI",
        "protocole": "openai",
        "adresse": "https://api.openai.com/v1",
        "lien_cle": "https://platform.openai.com/api-keys",
        "exemple_cle": "sk-...",
        "conseilles": ("gpt-6.2-sol", "gpt-6.3-astra"),
        "note": "Payant à l'usage. L'abonnement ChatGPT ne comprend pas l'API : il faut une clé et du crédit sur "
                "platform.openai.com.",
    },
    "anthropic": {
        "libelle": "Anthropic (Claude)",
        "destinataire": "Anthropic",
        "protocole": "anthropic",
        "lien_cle": "https://platform.claude.com/settings/keys",
        "exemple_cle": "sk-ant-...",
        "conseilles": ("claude-opus-5-5",),
        "note": "Payant à l'usage. L'abonnement Claude ne comprend pas l'API : il faut une clé et du crédit sur "
                "platform.claude.com.",
    },
    "openrouter": {
        "libelle": "OpenRouter (plusieurs IA)",
        "destinataire": "OpenRouter et au fournisseur du modèle choisi",
        "protocole": "openai",
        "adresse": "https://openrouter.ai/api/v1",
        "lien_cle": "https://openrouter.ai/settings/keys",
        "exemple_cle": "sk-or-...",
        "note": "Une seule clé pour de nombreux modèles, dont certains gratuits (nombre d'essais par jour limité).",
    },
    "locale": {
        "libelle": "IA locale (Ollama, LM Studio...)",
        "destinataire": None,
        "adresse_requise": True,
        "cle_facultative": True,
        "exemple_adresse": "192.168.1.20:11434",
        "note": "Adresse de la machine qui fait tourner l'IA (ce PC : localhost). Sans port, celui d'Ollama (11434) est "
                "utilisé. Sur une autre machine, Ollama doit accepter les connexions du réseau (OLLAMA_HOST=0.0.0.0).",
    },
    "autre": {
        "libelle": "Autre service (compatible OpenAI)",
        "destinataire": "ce service",
        "protocole": "openai",
        "adresse_requise": True,
        "exemple_adresse": "https://api.exemple.com/v1",
        "note": "Pour tout service compatible avec l'API d'OpenAI (Groq, DeepSeek, xAI, Together...) : son adresse "
                "figure dans sa documentation, sous le nom « base URL ».",
    },
}

# Clé recopiée dans un en-tête HTTP : caractères imprimables, sans espace
_FORMAT_CLE = re.compile(r"[\x21-\x7e]{8,500}")
# Modèles sans rapport avec l'écriture d'un programme, ou absents de /chat/completions (« -pro » d'OpenAI)
_HORS_SUJET = re.compile(
    r"(?i)embed|tts|whisper|dall-e|image|audio|realtime|moderation|transcribe|sora|search|davinci|babbage|instruct|"
    r"codex|ocr|veo|live|robotics|computer-use"
)
_PRO_OPENAI = re.compile(r"-pro\b")
_SUFFIXES_LOCAUX = (".local", ".lan", ".home", ".internal", ".home.arpa", ".ts.net")
_RESEAU_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
_MESSAGE_ADRESSE = "Adresse invalide : vérifie-la, par exemple http://192.168.1.20:11434."


def catalogue_public() -> list[dict]:
    """Fournisseurs proposés dans la fenêtre ⚙."""
    return [
        {
            "id": ident,
            "libelle": f["libelle"],
            "destinataire": f["destinataire"],
            "lien_cle": f.get("lien_cle"),
            "exemple_cle": f.get("exemple_cle") or "",
            "exemple_adresse": f.get("exemple_adresse") or "",
            "adresse_requise": bool(f.get("adresse_requise")),
            "cle_facultative": bool(f.get("cle_facultative")),
            "note": f["note"],
        }
        for ident, f in FOURNISSEURS.items()
    ]


def libelle_court(fournisseur: str) -> str:
    """« Mistral », « OpenAI », « IA locale » : nom par défaut d'une connexion et messages."""
    return FOURNISSEURS[fournisseur]["libelle"].split(" (")[0]


# ------------------------------------------------------------------------------------------------ saisies
def _hote_prive(hote: str) -> bool:
    try:
        ip = ipaddress.ip_address(hote)
    except ValueError:
        return "." not in hote or hote.endswith(_SUFFIXES_LOCAUX)
    return ip.is_private or ip.is_loopback or (ip.version == 4 and ip in _RESEAU_TAILSCALE)


def normaliser_adresse(fournisseur: str, saisie: str) -> str:
    """
    Adresse de base du service, prête à l'emploi. Une adresse sans https n'est acceptée que sur le réseau privé ou
    Tailscale : la clé et les données de santé ne doivent pas circuler en clair sur Internet.
    """
    texte = (saisie or "").strip()
    if not texte:
        raise ValueError("Indique l'adresse du service.")
    locale = fournisseur == "locale"
    sans_schema = "://" not in texte
    try:
        url = urlsplit(("http://" if locale else "https://") + texte if sans_schema else texte)
        hote, port = (url.hostname or "").lower(), url.port
    except ValueError:
        raise ValueError(_MESSAGE_ADRESSE) from None
    if url.scheme not in ("http", "https") or not re.fullmatch(r"[a-z0-9._:-]+", hote) or url.username or url.query:
        raise ValueError(_MESSAGE_ADRESSE)
    if url.scheme == "http" and not _hote_prive(hote):
        raise ValueError("Adresse refusée : hors de ton réseau, elle doit commencer par https://.")
    if locale and sans_schema and port is None:
        port = PORT_OLLAMA
    chemin = re.sub(r"/(chat/completions|models|api/chat|api/tags|api)$", "", url.path.rstrip("/"))
    hote = f"[{hote}]" if ":" in hote else hote
    return f"{url.scheme}://{hote}{f':{port}' if port else ''}{chemin}"


def controler_saisie(fournisseur: str, cle: str, adresse: str) -> tuple[str, str]:
    """(clé, adresse) nettoyées ; ValueError avec un message clair si la saisie ne convient pas."""
    infos = FOURNISSEURS.get(fournisseur)
    if infos is None:
        raise ValueError("Fournisseur d'IA inconnu.")
    cle = (cle or "").strip()
    if fournisseur == "gemini":
        if not gemini_client.FORMAT_CLE_GEMINI.fullmatch(cle):
            raise ValueError("Clé API Gemini invalide : colle la clé complète copiée depuis Google AI Studio.")
    elif cle or not infos.get("cle_facultative"):
        if not _FORMAT_CLE.fullmatch(cle):
            raise ValueError(f"Clé API invalide ({libelle_court(fournisseur)}) : colle la clé complète, sans espace.")
    return cle, normaliser_adresse(fournisseur, adresse) if infos.get("adresse_requise") else ""


# ------------------------------------------------------------------------------------------------ requêtes
class _Porteur(requests.auth.AuthBase):
    """En-tête Authorization posé ici pour qu'un fichier .netrc ne puisse pas le remplacer."""

    def __init__(self, cle: str):
        self.cle = cle

    def __call__(self, requete_preparee):
        if self.cle:
            requete_preparee.headers["Authorization"] = f"Bearer {self.cle}"
        return requete_preparee


def requete(methode: str, url: str, cle: str, delai: float, corps: dict | None = None) -> requests.Response:
    """Requête JSON vers un service ; redirections refusées, pour ne pas envoyer les données à un autre hôte."""
    return requests.request(
        methode, url, json=corps, auth=_Porteur(cle), timeout=(min(delai, 10), delai), allow_redirects=False
    )


def racine(adresse: str) -> str:
    """« http://xavier:11434/v1 » -> « http://xavier:11434 » (racine de l'API d'Ollama)."""
    url = urlsplit(adresse)
    return f"{url.scheme}://{url.netloc}"


def base_openai(connexion: dict) -> str:
    """Adresse à laquelle ajouter /chat/completions ou /models."""
    adresse = FOURNISSEURS[connexion["fournisseur"]].get("adresse") or connexion["adresse"]
    return adresse if urlsplit(adresse).path else f"{adresse}/v1"


def protocole(connexion: dict) -> str:
    """Protocole d'une connexion ; pour une IA locale, demande au serveur s'il s'agit d'Ollama."""
    connu = FOURNISSEURS[connexion["fournisseur"]].get("protocole") or connexion.get("protocole")
    if connu:
        return connu
    reponse = requete("GET", f"{racine(connexion['adresse'])}/api/version", connexion["cle"], DELAI_VERIFICATION_SEC)
    try:
        ollama = reponse.status_code == 200 and "version" in reponse.json()
    except (ValueError, TypeError):
        ollama = False
    return "ollama" if ollama else "openai"


def _lire_json(reponse: requests.Response) -> Any:
    if reponse.status_code in (401, 403):
        raise ErreurIA("clé refusée", "cle")
    if reponse.status_code != 200:
        nature = "serveur" if reponse.status_code >= 500 or reponse.status_code == 429 else "autre"
        raise ErreurIA(f"le service répond par une erreur {reponse.status_code}", nature)
    try:
        return reponse.json()
    except ValueError:
        raise ErreurIA("ce n'est pas l'adresse d'une API d'IA", "autre") from None


def _modeles_openrouter(connexion: dict, liste: list[dict]) -> list[dict]:
    """Modèles d'OpenRouter qui savent répondre en JSON, les gratuits d'abord."""
    resultat = []
    for m in liste:
        if not {"structured_outputs", "response_format"} & set(m.get("supported_parameters") or []):
            continue
        prix = m.get("pricing") or {}
        gratuit = all(str(prix.get(k)) == "0" for k in ("prompt", "completion"))
        nom = m.get("name") or m["id"]
        resultat.append((not gratuit, nom.casefold(), {"id": m["id"], "libelle": f"{nom} — gratuit" if gratuit else nom}))
    return [m for *_tri, m in sorted(resultat, key=lambda t: t[:2])]


def _modeles_openai(connexion: dict) -> list[dict]:
    base, cle, fournisseur = base_openai(connexion), connexion["cle"], connexion["fournisseur"]
    if fournisseur == "openrouter":  # sa liste de modèles est publique : la clé se vérifie à part
        _lire_json(requete("GET", f"{base}/key", cle, DELAI_VERIFICATION_SEC))
    donnees = _lire_json(requete("GET", f"{base}/models", cle, DELAI_VERIFICATION_SEC))
    liste = donnees.get("data") if isinstance(donnees, dict) else donnees
    if not isinstance(liste, list):
        raise ErreurIA("ce n'est pas l'adresse d'une API d'IA", "autre")
    modeles = [m for m in liste if isinstance(m, dict) and m.get("id")]
    if fournisseur == "openrouter":
        return _modeles_openrouter(connexion, modeles)
    if fournisseur == "mistral":
        modeles = [
            m for m in modeles
            if (m.get("capabilities") or {}).get("completion_chat", True) and not m.get("deprecation")
        ]
    if fournisseur == "openai":
        modeles.sort(key=lambda m: -(m.get("created") or 0))  # les plus récents d'abord
        modeles = [m for m in modeles if not _PRO_OPENAI.search(m["id"])]
    else:
        modeles.sort(key=lambda m: m["id"])
    noms = [m["id"] for m in modeles if fournisseur in ("locale", "autre") or not _HORS_SUJET.search(m["id"])]
    return [{"id": n, "libelle": n} for n in dict.fromkeys(noms)]


def _modeles_ollama(connexion: dict) -> list[dict]:
    url = f"{racine(connexion['adresse'])}/api/tags"
    donnees = _lire_json(requete("GET", url, connexion["cle"], DELAI_VERIFICATION_SEC))
    resultat = []
    for m in (donnees.get("models") or []) if isinstance(donnees, dict) else []:
        nom = m.get("name") or m.get("model")
        details = m.get("details") or {}
        precisions = " ".join(str(v) for v in (details.get("parameter_size"), details.get("quantization_level")) if v)
        if nom:
            resultat.append({"id": nom, "libelle": f"{nom} ({precisions})" if precisions else nom})
    return resultat


def client_anthropic(cle: str, delai: float) -> anthropic.Anthropic:
    """Client Claude ; l'adresse est fixée ici : une variable d'environnement ne peut pas la détourner."""
    return anthropic.Anthropic(api_key=cle, base_url=URL_ANTHROPIC, timeout=delai, max_retries=0)


def _modeles_anthropic(connexion: dict) -> list[dict]:
    client = client_anthropic(connexion["cle"], DELAI_VERIFICATION_SEC)
    return [{"id": m.id, "libelle": m.display_name or m.id} for m in client.models.list(limit=100)]


def lister_modeles(connexion: dict) -> dict:
    """
    Vérifie la clé ou l'adresse et liste les modèles utilisables.
    {"verifiee": True | None, "modeles": [{"id", "libelle"}], "conseille": id ou None, "protocole", "message"} ;
    verifiee None : service injoignable, le nom du modèle se saisit alors à la main. ValueError : clé refusée.
    """
    fournisseur = connexion["fournisseur"]
    nom = libelle_court(fournisseur)
    resultat = {"verifiee": None, "modeles": [], "conseille": None, "protocole": None, "message": ""}
    if fournisseur == "gemini":
        verifiee, message = gemini_client.verifier_cle_gemini(connexion["cle"])
        if verifiee is False:
            raise ValueError(message)
        modeles = gemini_client.lister_modeles_gemini(connexion["cle"]) if verifiee else []
        modeles = [m for m in modeles if not _HORS_SUJET.search(m["id"])]
        return {**resultat, "verifiee": verifiee, "message": message, "modeles": modeles}
    refus = f"{nom} refuse cette clé : copie-la en entier et réessaie."
    try:
        resultat["protocole"] = protocole(connexion)
        lecteurs = {"ollama": _modeles_ollama, "anthropic": _modeles_anthropic, "openai": _modeles_openai}
        modeles = lecteurs[resultat["protocole"]](connexion)
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        raise ValueError(refus) from None
    except ErreurIA as exc:
        if exc.nature == "cle":
            raise ValueError(refus) from None
        if exc.nature != "serveur":
            raise ValueError(f"Adresse ou service à vérifier : {exc}.") from None
        return {**resultat, "message": f"{nom} est indisponible pour le moment ({exc}) : rien n'a pu être vérifié."}
    except (requests.RequestException, anthropic.APIError) as exc:
        if fournisseur == "locale":
            message = (f"Aucune réponse à l'adresse {connexion['adresse']} : vérifie que la machine est allumée, que l'IA "
                       "est lancée et qu'elle accepte les connexions du réseau.")
        else:
            message = f"{nom} est injoignable pour le moment ({type(exc).__name__}) : rien n'a pu être vérifié."
        return {**resultat, "message": message}
    if not modeles:
        raise ValueError(
            "L'IA locale répond, mais aucun modèle n'y est installé (avec Ollama : ollama pull nom-du-modèle)."
            if fournisseur == "locale" else f"{nom} ne propose aucun modèle utilisable avec cette clé."
        )
    ids = {m["id"] for m in modeles}
    conseille = next((m for m in FOURNISSEURS[fournisseur].get("conseilles", ()) if m in ids), None)
    s = "s" if len(modeles) > 1 else ""
    return {**resultat, "verifiee": True, "modeles": modeles, "conseille": conseille,
            "message": f"{nom} répond : {len(modeles)} modèle{s} disponible{s}."}


def avertissement_modele(connexion: dict) -> str:
    """Mise en garde sur un modèle local qui ne peut pas lire toute la demande du coach ; vide si tout va bien."""
    if connexion.get("protocole") != "ollama":
        return ""
    try:
        reponse = requete("POST", f"{racine(connexion['adresse'])}/api/show", connexion["cle"], DELAI_VERIFICATION_SEC,
                          {"model": connexion["modele"]})
        infos = reponse.json().get("model_info") or {}
        contexte = next((int(v) for k, v in infos.items() if k.endswith(".context_length")), None)
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        return ""
    if contexte is None or contexte >= CONTEXTE_MIN_CONSEILLE:
        return ""
    return (f"Attention : ce modèle ne lit que {contexte} tokens, il en faut environ {CONTEXTE_MIN_CONSEILLE}. Ses "
            "programmes ignoreraient une partie de tes données : choisis un modèle à plus grand contexte.")
