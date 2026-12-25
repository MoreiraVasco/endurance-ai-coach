"""
Appels à Gemini (services/ia_client.py aiguille les deux coachs vers l'IA choisie) : choix du modèle et de la clé API,
cadence (une requête à la fois, espacement minimal), réponse JSON contrainte par un schéma, relances sur saturation ou
quota, bascule vers le modèle général, messages d'erreur clairs ; aides pour écrire les schémas de réponse.
"""
import json
import os
import re
import threading
import time
from datetime import datetime
from typing import Any

from google import genai
from google.genai import types

import config
from core import connexions_ia
from services import progression


_LOCK_GEMINI = threading.Lock()
_DERNIER_APPEL_TS = 0.0
INTERVALLE_MIN_RPM_SEC = 15.0
MODELE_GEMINI_PAR_DEFAUT = "gemini-2.5-flash"
# Modèle dédié à chaque coach (facultatif, dans le .env) ; sans lui : GEMINI_MODEL
VARIABLES_MODELE_GEMINI = {"macro": "GEMINI_MODEL_MACRO", "hebdo": "GEMINI_MODEL_HEBDO"}
# Une relance automatique pour ces erreurs, après une attente (le délai suggéré par Google prime, plafonné). Une
# saturation de Google (503 « high demand ») dure souvent plus de quelques secondes et chaque essai peut compter dans
# le quota journalier de l'offre gratuite : l'unique relance attend donc une minute.
DELAI_RELANCE_SERVEUR_SEC = 60.0
DELAI_RELANCE_QUOTA_MINUTE_SEC = 30.0
DELAI_RELANCE_MAX_SEC = 60.0
NATURES_RELANCABLES = {"serveur", "quota_minute", "reponse"}
# Erreurs pour lesquelles un modèle dédié qui reste indisponible cède la place à GEMINI_MODEL
NATURES_BASCULE = {"serveur", "quota_minute", "quota_jour", "reponse", "modele"}
LIBELLES_NATURE_ERREUR = {
    "serveur": "erreur temporaire de Google ou du réseau",
    "quota_minute": "limite de requêtes par minute atteinte",
    "quota_jour": "quota journalier atteint",
    "reponse": "réponse vide ou JSON invalide",
    "schema": "schéma de réponse refusé",
    "modele": "modèle introuvable ou non autorisé",
    "cle": "clé API refusée",
    "autre": "erreur",
}
# Imprévus affichés dans l'avancement d'une génération (services/progression.py), aussi pour les autres IA (ia_client)
PHRASES_RELANCE = {
    "serveur": "{nom} ne répond pas (saturation ou réseau) : nouvel essai automatique",
    "quota_minute": "Trop de demandes en une minute chez {nom} : nouvel essai automatique",
    "reponse": "Réponse de {nom} inexploitable : nouvelle demande",
}
_NOMS_ERREURS_RESEAU = {"ConnectError", "ConnectTimeout", "ReadTimeout", "ReadError", "RemoteProtocolError", "Timeout"}


class ErreurIA(RuntimeError):
    """Échec d'un appel à une IA ; `nature` dit pourquoi (clés de LIBELLES_NATURE_ERREUR et d'ia_client)."""

    def __init__(self, message: str, nature: str = "autre"):
        super().__init__(message)
        self.nature = nature


class ReponseGeminiInvalide(ValueError):
    """Réponse Gemini vide, tronquée ou qui n'est pas un objet JSON valide."""


def _pause(secondes: float) -> None:
    if secondes > 0:
        time.sleep(secondes)


def _attendre_fenetre_rpm() -> None:
    global _DERNIER_APPEL_TS
    ecoule = time.monotonic() - _DERNIER_APPEL_TS
    if _DERNIER_APPEL_TS > 0 and ecoule < INTERVALLE_MIN_RPM_SEC:
        attente = round(INTERVALLE_MIN_RPM_SEC - ecoule, 1)
        progression.journal(f"[Régulation RPM] Pause de {attente}s avant appel Gemini...")
        progression.preciser("Courte pause : Google limite le nombre de demandes par minute", attente)
        _pause(attente)
    _DERNIER_APPEL_TS = time.monotonic()


def extraire_bloc_json(texte_brut: str) -> dict[str, Any]:
    """Extrait proprement un objet JSON valide depuis la réponse texte d'une IA."""
    propre = (texte_brut or "").strip()
    if propre.startswith("```"):
        propre = re.sub(r"^```(?:json)?\s*", "", propre)
        propre = re.sub(r"\s*```$", "", propre)

    debut_obj = propre.find("{")
    fin_obj = propre.rfind("}")
    if debut_obj != -1 and fin_obj != -1 and fin_obj > debut_obj:
        propre = propre[debut_obj : fin_obj + 1]

    data = json.loads(propre)
    if not isinstance(data, dict):
        raise ValueError("La réponse JSON reçue de l'IA n'est pas un objet valide.")
    return data


def _parametre_config(nom: str) -> str:
    return str(getattr(config, nom, None) or os.getenv(nom) or "").strip()


def modele_gemini(usage: str | None = None) -> str:
    """
    Modèle Gemini d'un usage : 'macro' -> GEMINI_MODEL_MACRO, 'hebdo' -> GEMINI_MODEL_HEBDO s'il est renseigné ;
    sinon (et sans usage) GEMINI_MODEL, sinon le modèle par défaut.
    """
    dedie = _parametre_config(VARIABLES_MODELE_GEMINI[usage]) if usage in VARIABLES_MODELE_GEMINI else ""
    return dedie or _parametre_config("GEMINI_MODEL") or MODELE_GEMINI_PAR_DEFAUT


def _texte_erreur(exc: Exception) -> str:
    """Texte court d'une erreur (message de l'API Google s'il existe), pour les journaux."""
    return str(getattr(exc, "message", None) or exc)[:300]


def _nature_erreur_gemini(exc: Exception) -> str:
    """Nature d'une erreur d'appel Gemini (clés de LIBELLES_NATURE_ERREUR), d'après son code HTTP ou son texte."""
    if isinstance(exc, ReponseGeminiInvalide):
        return "reponse"
    texte = str(exc)
    code = getattr(exc, "code", None)
    if "PerDay" in texte:
        return "quota_jour"
    if code == 429 or "RESOURCE_EXHAUSTED" in texte:
        return "quota_minute"
    if (
        code in (500, 502, 503, 504)
        or "UNAVAILABLE" in texte
        or re.search(r"\b503\b", texte)
        or isinstance(exc, (ConnectionError, TimeoutError))
        or type(exc).__name__ in _NOMS_ERREURS_RESEAU
    ):
        return "serveur"
    if "API_KEY_INVALID" in texte or "API key not valid" in texte or "API key expired" in texte:
        return "cle"
    if code in (400, None) and re.search(r"(?i)schema", texte):
        return "schema"
    # 403/404 : modèle inconnu ou refusé ; FAILED_PRECONDITION : modèle non ouvert à ce niveau de compte
    # (ex. modèle payant appelé avec une clé gratuite) -> le modèle de secours peut prendre le relais
    if (code in (403, 404) and "API_KEY" not in texte) or "FAILED_PRECONDITION" in texte:
        return "modele"
    return "autre"


def _delai_relance(nature: str, exc: Exception) -> float:
    """Attente avant la relance : délai suggéré par Google s'il figure dans l'erreur (plafonné), sinon selon la nature."""
    if nature == "reponse":
        return 0.0
    suggere = re.search(r"(?i)retry(?:delay| in)\W{0,6}(\d+(?:\.\d+)?)\s*s", str(exc))
    if suggere:
        return min(DELAI_RELANCE_MAX_SEC, float(suggere.group(1)) + 1.0)
    return DELAI_RELANCE_QUOTA_MINUTE_SEC if nature == "quota_minute" else DELAI_RELANCE_SERVEUR_SEC


def _precision_fin_reponse(response: Any) -> str:
    """Pourquoi Gemini a arrêté sa réponse, quand ce n'est pas une fin normale (tronquée, bloquée...)."""
    try:
        raison = response.candidates[0].finish_reason
    except (AttributeError, IndexError, TypeError):
        blocage = getattr(getattr(response, "prompt_feedback", None), "block_reason", None)
        return f" (bloquée : {getattr(blocage, 'name', blocage)})" if blocage else ""
    nom = str(getattr(raison, "name", raison) or "")
    if nom == "MAX_TOKENS":
        return " (réponse tronquée : limite de longueur atteinte)"
    return f" (fin : {nom})" if nom and nom != "STOP" else ""


def _generer_json_une_fois(
    client: Any, modele: str, prompt: str, temperature: float, schema: types.Schema | None
) -> dict[str, Any]:
    """Un appel Gemini en mode JSON, avec la structure `schema` imposée s'il est fourni."""
    reglages: dict[str, Any] = {"response_mime_type": "application/json", "temperature": temperature}
    if schema is not None:
        reglages["response_schema"] = schema
    response = client.models.generate_content(
        model=modele, contents=prompt, config=types.GenerateContentConfig(**reglages)
    )
    texte = (response.text or "").strip()
    if not texte:
        raise ReponseGeminiInvalide(f"réponse vide{_precision_fin_reponse(response)}")
    try:
        return extraire_bloc_json(texte)
    except ValueError as exc:
        raise ReponseGeminiInvalide(f"JSON invalide{_precision_fin_reponse(response)} : {exc}") from exc


def _erreur_gemini_finale(
    nature: str, modele: str, exc: Exception | None, libelle_cle: str | None = None, relance_faite: bool = True
) -> ErreurIA:
    """
    Message affiché dans l'application quand la relance (et le modèle de secours) n'ont pas suffi.
    `libelle_cle` nomme la clé utilisée (« « Perso » », « du fichier .env ») quand elle est en cause.
    """
    detail = _texte_erreur(exc) if exc is not None else ""
    avec_cle = f" avec la clé {libelle_cle}" if libelle_cle else ""
    relance = ", même après une relance automatique" if relance_faite else ""
    messages = {
        "quota_jour": (
            f"Quota journalier (RPD) Gemini atteint pour '{modele}'{avec_cle}. Réessaie après sa réinitialisation, "
            "à minuit heure du Pacifique (9 h à Paris)."
        ),
        "quota_minute": (
            f"Limite de requêtes par minute de Gemini atteinte pour '{modele}'{relance}. "
            "Réessaie dans une minute."
        ),
        "serveur": (
            f"Modèle '{modele}' temporairement saturé ou injoignable côté Google{relance}. "
            "Réessaie dans quelques minutes."
        ),
        "reponse": (
            f"Réponse de Gemini inexploitable avec '{modele}' ({detail}){relance}. "
            "Relance la génération."
        ),
        "modele": (
            f"Modèle '{modele}' introuvable ou non autorisé pour ta clé API ({detail}) : vérifie GEMINI_MODEL, "
            "GEMINI_MODEL_MACRO et GEMINI_MODEL_HEBDO dans le .env."
        ),
        "cle": (
            f"Clé API Gemini{f' {libelle_cle}' if libelle_cle else ''} refusée par Google (invalide, expirée ou "
            "supprimée) : remplace-la ou choisis une autre clé dans la fenêtre « Connexions » (bouton ⚙ en haut "
            "de la page)."
        ),
    }
    return ErreurIA(messages.get(nature) or f"Échec génération Gemini ({modele}) : {exc}", nature)


# Clé copiée depuis Google AI Studio (AIza...) ou Vertex AI (AQ....) : lettres, chiffres, « . », « _ » et « - »
FORMAT_CLE_GEMINI = re.compile(r"[A-Za-z0-9._-]{20,200}")


def cle_env_gemini() -> str:
    """Clé du fichier .env ou des variables d'environnement GEMINI_API_KEY / GOOGLE_API_KEY (vide si aucune)."""
    return (
        getattr(config, "GEMINI_API_KEY", None)
        or getattr(config, "GOOGLE_API_KEY", None)
        or os.getenv("GEMINI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or ""
    ).strip()


def cle_gemini_utilisee() -> tuple[str, str | None, str | None]:
    """
    (clé, origine, libellé) de la clé API Gemini utilisée : celle de l'IA choisie sur le site, si c'est Gemini
    (origine « application », prioritaire, libellé « « Perso » »), sinon celle du fichier .env ou des variables
    d'environnement (origine « env », libellé « du fichier .env »), sinon ("", None, None).
    """
    active = next(iter(connexions_ia.chaine()), None)
    if active and active["fournisseur"] == "gemini":
        return active["cle"], "application", f"« {active['nom']} »"
    cle = cle_env_gemini()
    return (cle, "env", "du fichier .env") if cle else ("", None, None)


def verifier_cle_gemini(cle: str) -> tuple[bool | None, str]:
    """
    Vérifie une clé auprès de Google en listant les modèles (aucune génération : rien n'est décompté du quota
    journalier). True : clé acceptée ; False : clé refusée ; None : vérification impossible (réseau, clé Vertex AI).
    """
    try:
        client = genai.Client(api_key=cle, http_options=types.HttpOptions(timeout=15_000))
        next(iter(client.models.list(config={"page_size": 1})), None)
        return True, "Clé vérifiée auprès de Google."
    except Exception as exc:  # la nature de l'erreur décide : clé refusée ou simple vérification impossible
        texte = str(exc)
        if "API_KEY_INVALID" in texte or "API key not valid" in texte or "PERMISSION_DENIED" in texte:
            if cle.startswith("AQ."):
                return None, "Clé Vertex AI enregistrée : elle sera vérifiée à la première génération."
            return False, "Google refuse cette clé : copie-la en entier depuis Google AI Studio et réessaie."
        return None, f"Clé enregistrée sans vérification : Google est injoignable pour le moment ({type(exc).__name__})."


def lister_modeles_gemini(cle: str) -> list[dict[str, str]]:
    """Modèles Gemini capables de générer du texte avec cette clé ; liste vide si Google ne répond pas."""
    try:
        client = genai.Client(api_key=cle, http_options=types.HttpOptions(timeout=15_000))
        modeles = [m for m in client.models.list(config={"page_size": 1000})
                   if "generateContent" in (getattr(m, "supported_actions", None) or [])]
    except Exception as exc:  # le modèle automatique reste proposé
        print(f"[Connexions] Liste des modèles Gemini indisponible ({type(exc).__name__}).", flush=True)
        return []
    return [{"id": str(m.name).removeprefix("models/"), "libelle": str(m.name).removeprefix("models/")} for m in modeles]


def appeler_gemini_json(
    prompt: str,
    etiquette: str = "Coach IA",
    temperature: float = 0.2,
    schema: types.Schema | None = None,
    usage: str | None = None,
    connexion: dict | None = None,
    relancer: bool = True,
    suivi: dict | None = None,
) -> dict[str, Any]:
    """
    Point d'entrée unique et régulé vers Gemini.

    - `schema` : structure imposée à la réponse (sortie structurée). Si l'API refuse le schéma, l'appel est
      refait sans lui ; la réponse reste de toute façon nettoyée par les garde-fous.
    - Une relance automatique après une erreur temporaire de Google ou du réseau (500, 502, 503, 504), une
      limite de requêtes par minute (429) ou une réponse vide / JSON invalide. Pas de relance sur un quota
      journalier épuisé.
    - `usage` ('macro' ou 'hebdo') choisit le modèle (`modele_gemini`). Si ce modèle dédié reste indisponible
      (quota, saturation, réponse inexploitable, modèle introuvable), l'appel bascule sur GEMINI_MODEL.
    - `connexion` : connexion de la fenêtre ⚙ à utiliser (clé, nom et modèle éventuel, qui prime alors sur `usage`) ;
      sans elle, la clé active ou celle du .env.
    - `relancer` False : une IA de secours attend, seule une réponse inexploitable est redemandée.
    - `suivi` reçoit le nom du modèle qui a répondu.
    """
    if connexion is not None:
        cle_api, libelle_cle = connexion["cle"], f"« {connexion['nom']} »"
    else:
        # Clé lue à chaque appel : passer sur une autre clé dans la fenêtre ⚙ vaut dès l'appel suivant
        cle_api, _origine, libelle_cle = cle_gemini_utilisee()
    if not cle_api:
        raise ErreurIA(
            "Clé API Gemini manquante : ajoute-la dans la fenêtre « Connexions » (bouton ⚙ en haut de la page).", "cle"
        )

    choisi = (connexion or {}).get("modele") or modele_gemini(usage)
    modeles = list(dict.fromkeys((choisi, modele_gemini())))
    vertex = False
    if _LOCK_GEMINI.locked():
        progression.preciser("En attente : une autre demande à l'IA est en cours")
    with _LOCK_GEMINI:
        for rang, modele in enumerate(modeles):
            schema_actif = schema
            relance_faite = False
            nature: str = "autre"
            derniere: Exception | None = None
            while True:
                _attendre_fenetre_rpm()
                client = genai.Client(api_key=cle_api, vertexai=vertex)
                mentions = (
                    (" • sans schéma" if schema is not None and schema_actif is None else "")
                    + (" • relance" if relance_faite else "")
                    + (" • Vertex AI" if vertex else "")
                )
                progression.journal(
                    f"[{datetime.now().strftime('%H:%M:%S')}] Appel Gemini ({etiquette}) • modèle='{modele}'{mentions}..."
                )
                progression.preciser(
                    f"{'Nouvel essai envoyé' if relance_faite else 'Demande envoyée'} à Gemini ({modele}) : "
                    "en attente de sa réponse"
                )
                debut = time.time()
                try:
                    resultat = _generer_json_une_fois(client, modele, prompt, temperature, schema_actif)
                except Exception as exc:  # classée ci-dessous : relance, essai sans schéma, bascule ou erreur finale
                    nature, derniere = _nature_erreur_gemini(exc), exc
                    if not vertex and "API_KEY_INVALID" in str(exc) and cle_api.startswith("AQ."):
                        vertex = True  # clé Vertex AI : même essai, côté Vertex
                        continue
                    if nature == "schema" and schema_actif is not None:
                        progression.journal(f"[{etiquette}] Schéma de réponse refusé ({_texte_erreur(exc)}) : nouvel essai sans schéma.")
                        schema_actif = None
                        continue
                    if nature in NATURES_RELANCABLES and not relance_faite and (relancer or nature == "reponse"):
                        relance_faite = True
                        delai = _delai_relance(nature, exc)
                        libelle = LIBELLES_NATURE_ERREUR[nature]
                        progression.journal(
                            f"[{etiquette}] {libelle[0].upper()}{libelle[1:]} ({_texte_erreur(exc)}) : "
                            f"relance automatique{f' dans {round(delai)} s' if delai else ''}."
                        )
                        progression.alerter(PHRASES_RELANCE[nature].format(nom="Gemini"), delai)
                        _pause(delai)
                        continue
                    break
                duree = round(time.time() - debut, 1)
                progression.journal(f"[{datetime.now().strftime('%H:%M:%S')}] Succès ({etiquette}) en {duree} s.")
                progression.preciser(f"Réponse reçue de Gemini ({modele}) en {round(duree)} s")
                if suivi is not None:
                    suivi["modele"] = modele
                return resultat
            if nature in NATURES_BASCULE and rang + 1 < len(modeles):
                progression.journal(
                    f"[{etiquette}] Modèle '{modele}' indisponible ({LIBELLES_NATURE_ERREUR[nature]}) : "
                    f"bascule sur '{modeles[rang + 1]}'."
                )
                progression.alerter(f"Modèle « {modele} » indisponible : passage au modèle « {modeles[rang + 1]} »")
                continue
            progression.preciser(f"Pas de réponse utilisable de Gemini ({modele})")
            raise _erreur_gemini_finale(nature, modele, derniere, libelle_cle, relance_faite) from derniere
    raise RuntimeError("Aucun modèle Gemini configuré.")  # inatteignable : `modeles` n'est jamais vide


# ---------------------------------------------------------------- schémas de réponse (communs à toutes les IA)
def schema_texte(description: str | None = None, enum: list[str] | None = None, nullable: bool = False) -> types.Schema:
    return types.Schema(type=types.Type.STRING, description=description, enum=enum, nullable=nullable or None)


def schema_entier(description: str | None = None, nullable: bool = False) -> types.Schema:
    return types.Schema(type=types.Type.INTEGER, description=description, nullable=nullable or None)


def schema_nombre(description: str | None = None, nullable: bool = False) -> types.Schema:
    return types.Schema(type=types.Type.NUMBER, description=description, nullable=nullable or None)


def schema_booleen(description: str | None = None) -> types.Schema:
    return types.Schema(type=types.Type.BOOLEAN, description=description)


def schema_liste(items: types.Schema, min_items: int | None = None, max_items: int | None = None) -> types.Schema:
    return types.Schema(type=types.Type.ARRAY, items=items, min_items=min_items, max_items=max_items)


def schema_objet(proprietes: dict[str, types.Schema], facultatifs: tuple[str, ...] = ()) -> types.Schema:
    """Objet dont les champs sont produits dans l'ordre donné, tous obligatoires sauf `facultatifs`."""
    return types.Schema(
        type=types.Type.OBJECT,
        properties=proprietes,
        property_ordering=list(proprietes),
        required=[k for k in proprietes if k not in facultatifs],
    )
