"""
Appels à l'IA du coach, quel que soit son fournisseur : point d'entrée unique des deux coachs (appeler_ia_json).

L'IA choisie dans la fenêtre ⚙ répond ; si elle est en panne, saturée ou à court de quota, l'IA de secours prend le
relais aussitôt, quand il y en a une. Toutes reçoivent la même demande et la même structure de réponse, et leurs séances
passent par les mêmes garde-fous. Gemini garde son propre client (services/gemini_client.py) ; ce module s'occupe de
toutes les autres (services/fournisseurs_ia.py décrit les protocoles).
"""
from __future__ import annotations

import math
import re
import threading
import time
from datetime import datetime
from typing import Any

import anthropic
import requests
from google.genai import types

from core import connexions_ia
from services import fournisseurs_ia as fournisseurs
from services import gemini_client, progression
from services.gemini_client import ErreurIA, extraire_bloc_json, schema_objet, schema_texte

_LOCK_IA = threading.Lock()  # une demande à la fois : une IA locale n'en traite qu'une, et les quotas sont comptés

DELAI_REPONSE_SEC = 600.0
DELAI_REPONSE_LOCALE_SEC = 2 * 3600.0  # petite machine : plusieurs dizaines de minutes par réponse
DELAI_RELANCE_SERVEUR_SEC = 15.0
DELAI_RELANCE_QUOTA_MINUTE_SEC = 30.0
DELAI_RELANCE_MAX_SEC = 60.0

# Contexte demandé à Ollama : la demande (en comptant large : 3 caractères par token) et la place de la réponse
CARACTERES_PAR_TOKEN = 3
TOKENS_REPONSE_LOCALE = 12288
MAX_TOKENS_CLAUDE = 32000
# Modèles de Claude qui acceptent le repli côté serveur quand leurs filtres de sécurité bloquent une demande
MODELES_REPLI_CLAUDE = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
BETA_REPLI_CLAUDE = "server-side-fallback-2026-07-01"

TOKENS_PROGRAMME_SEMAINE = 5000  # taille constatée d'un programme hebdomadaire, pour estimer la durée d'une IA locale

# Échecs pour lesquels l'IA de secours prend le relais. Une clé refusée n'en fait pas partie : c'est à corriger.
LIBELLES_SECOURS = {
    "serveur": "en panne, saturée ou injoignable",
    "quota_minute": "limite de requêtes par minute atteinte",
    "quota_jour": "quota du jour épuisé",
    "credit": "crédit épuisé",
    "reponse": "réponse inexploitable",
    "modele": "modèle introuvable ou non autorisé",
    "refus": "demande refusée",
    "contexte": "demande trop longue pour ce modèle",
    "memoire": "mémoire insuffisante",
}
NATURES_RELANCABLES = {"serveur", "quota_minute", "reponse"}

MESSAGE_AUCUNE_IA = (
    "Aucune IA n'est connectée : ajoute une clé (Gemini, GPT, Claude, Mistral...) ou une IA locale dans la fenêtre "
    "« Connexions » (bouton ⚙ en haut de la page)."
)


def ia_configuree() -> bool:
    """Une IA est-elle disponible (fenêtre ⚙, ou clé Gemini du fichier .env) ?"""
    return bool(connexions_ia.chaine() or gemini_client.cle_env_gemini())


def nom_complet(connexion: dict) -> str:
    """« « Mistral » (mistral-large-latest) »."""
    return f"« {connexion['nom']} »" + (f" ({connexion['modele']})" if connexion["modele"] else "")


# ------------------------------------------------------------------------------------------------ schémas JSON
def schema_json(schema: types.Schema, bornes: bool = True) -> dict[str, Any]:
    """
    JSON Schema équivalent à un schéma de réponse Gemini, dans la forme stricte demandée par OpenAI et Claude : objets
    fermés et tous les champs obligatoires, les facultatifs acceptant null. `bornes` False retire les tailles de liste
    que Claude n'accepte pas (seuls 0 et 1 le sont) : la demande les rappelle de toute façon.
    """
    genre = schema.type.value.lower()
    sortie: dict[str, Any] = {"type": [genre, "null"] if schema.nullable else genre}
    if schema.description:
        sortie["description"] = schema.description
    if schema.enum:
        sortie["enum"] = [*schema.enum, None] if schema.nullable else list(schema.enum)
    if genre == "array":
        sortie["items"] = schema_json(schema.items, bornes)
        if schema.min_items is not None and (bornes or schema.min_items <= 1):
            sortie["minItems"] = int(schema.min_items)
        if schema.max_items is not None and bornes:
            sortie["maxItems"] = int(schema.max_items)
    if genre == "object":
        obligatoires = set(schema.required or [])
        proprietes = {}
        for nom in schema.property_ordering or schema.properties:
            champ = schema_json(schema.properties[nom], bornes)
            if nom not in obligatoires and not isinstance(champ["type"], list):
                champ["type"] = [champ["type"], "null"]
            proprietes[nom] = champ
        sortie.update(properties=proprietes, required=list(proprietes), additionalProperties=False)
    return sortie


def _verifier_champs(donnees: dict, schema: types.Schema | None) -> None:
    """Une IA qui ignore la structure demandée ne doit pas remplacer le programme par un plan vide."""
    if schema is None:
        return
    for nom in schema.required or []:
        if nom not in donnees:
            raise ErreurIA(f"champ « {nom} » absent de la réponse", "reponse")
        if schema.properties[nom].min_items and not (isinstance(donnees[nom], list) and donnees[nom]):
            raise ErreurIA(f"liste « {nom} » vide dans la réponse", "reponse")


def _lire_reponse(texte: str | None, schema: types.Schema | None, tronquee: bool) -> dict:
    suite = " (réponse tronquée : limite de longueur atteinte)" if tronquee else ""
    texte = re.sub(r"(?s)^.*?</think>", "", texte or "").strip()  # réflexion écrite en clair par certains modèles
    if not texte:
        raise ErreurIA(f"réponse vide{suite}", "reponse")
    try:
        donnees = extraire_bloc_json(texte)
    except ValueError as exc:
        raise ErreurIA(f"JSON invalide{suite} : {exc}", "reponse") from exc
    _verifier_champs(donnees, schema)
    return donnees


# ------------------------------------------------------------------------------------------------ erreurs
def _nature_http(code: int, texte: str) -> str:
    """Nature d'une erreur HTTP : clé de LIBELLES_SECOURS, ou « cle », « schema », « temperature », « autre »."""
    t = texte.lower()
    if code == 402 or re.search(
        r"insufficient_quota|exceeded your current quota|credit balance|insufficient (balance|credit|funds)|billing details", t
    ):
        return "credit"
    if code in (401, 403):
        return "cle"
    if re.search(r"system memory|out of memory", t):
        return "memoire"
    if code == 413 or re.search(
        r"context.?(length|size|window)|maximum context|prompt is too long|too many tokens|request too large", t
    ):
        return "contexte"
    if code == 429:
        return "quota_jour" if re.search(r"per.?day|daily|\brpd\b|\btpd\b", t) else "quota_minute"
    if code == 408 or code >= 500:
        return "serveur"
    if code in (400, 422):
        if "temperature" in t:
            return "temperature"
        if re.search(r"schema|response_format|structured output|grammar|json_object|output_config", t):
            return "schema"
    if code == 404 or re.search(r"model.{0,80}(not found|not exist|unknown)|(invalid|unknown) model", t):
        return "modele"
    return "autre"


def _erreur_http(code: int, texte: str, attente: str | None = None) -> ErreurIA:
    """Erreur classée ; `attente` (secondes) vient de l'en-tête Retry-After."""
    erreur = ErreurIA(f"{code} {texte}".strip()[:300], _nature_http(code, texte))
    try:
        erreur.attente = float(attente or 0)
    except ValueError:  # date au lieu d'un nombre de secondes
        erreur.attente = 0.0
    return erreur


def _message_erreur(corps: Any) -> str:
    """Message utile d'un corps d'erreur ({"error": {...}}, {"message": ...}, {"detail": ...} ou texte)."""
    if not isinstance(corps, dict):
        return str(corps)
    erreur = corps.get("error") or corps
    if not isinstance(erreur, dict):
        return str(erreur)
    metadonnees = erreur.get("metadata") if isinstance(erreur.get("metadata"), dict) else {}
    morceaux = (erreur.get("message") or erreur.get("detail"), erreur.get("code") or erreur.get("type"), metadonnees.get("raw"))
    return " ".join(str(m) for m in morceaux if m) or str(corps)


def _poster(url: str, connexion: dict, corps: dict) -> dict:
    """Envoie la demande et renvoie la réponse JSON du service ; ErreurIA classée sinon."""
    delai = DELAI_REPONSE_LOCALE_SEC if connexion["fournisseur"] == "locale" else DELAI_REPONSE_SEC
    try:
        reponse = fournisseurs.requete("POST", url, connexion["cle"], delai, corps)
    except requests.RequestException as exc:
        raise ErreurIA(type(exc).__name__, "serveur") from exc
    try:
        donnees = reponse.json()
    except ValueError:
        donnees = None
    if reponse.status_code != 200:
        texte = _message_erreur(donnees if donnees is not None else reponse.text[:300])
        raise _erreur_http(reponse.status_code, texte, reponse.headers.get("Retry-After"))
    if not isinstance(donnees, dict):
        raise ErreurIA("le service n'a pas répondu en JSON", "reponse")
    if donnees.get("error"):  # OpenRouter peut annoncer une erreur dans une réponse 200
        raise _erreur_dans_reponse(donnees)
    return donnees


def _erreur_dans_reponse(corps: dict) -> ErreurIA:
    code = corps["error"].get("code") if isinstance(corps["error"], dict) else None
    return _erreur_http(code if isinstance(code, int) else 500, _message_erreur(corps))


# ------------------------------------------------------------------------------------------------ protocoles
def _appel_openai(connexion: dict, prompt: str, temperature: float | None, schema: types.Schema | None,
                  suivi: dict) -> dict:
    corps: dict[str, Any] = {"model": connexion["modele"], "messages": [{"role": "user", "content": prompt}]}
    if temperature is not None:
        corps["temperature"] = temperature
    if schema is not None:
        corps["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "reponse_coach", "strict": True, "schema": schema_json(schema)},
        }
    donnees = _poster(f"{fournisseurs.base_openai(connexion)}/chat/completions", connexion, corps)
    try:
        choix = donnees["choices"][0]
        if choix.get("error"):
            raise _erreur_dans_reponse(choix)
        message = choix["message"]
        contenu, refus = message.get("content"), message.get("refusal")
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ErreurIA("réponse sans contenu", "reponse") from None
    if refus or choix.get("finish_reason") == "content_filter":
        raise ErreurIA(str(refus or "filtre de contenu")[:200], "refus")
    if isinstance(contenu, list):  # modèles à réflexion de Mistral : seuls les morceaux de texte comptent
        contenu = "".join(m.get("text") or "" for m in contenu if isinstance(m, dict) and m.get("type") == "text")
    suivi["modele"] = connexion["modele"]
    return _lire_reponse(contenu, schema, choix.get("finish_reason") in ("length", "model_length"))


def _appel_ollama(connexion: dict, prompt: str, temperature: float | None, schema: types.Schema | None,
                  suivi: dict) -> dict:
    besoin = len(prompt) / CARACTERES_PAR_TOKEN + TOKENS_REPONSE_LOCALE
    contexte = max(fournisseurs.CONTEXTE_MIN_CONSEILLE, math.ceil(besoin / 4096) * 4096)
    corps: dict[str, Any] = {
        "model": connexion["modele"],
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"num_ctx": contexte, **({"temperature": temperature} if temperature is not None else {})},
    }
    if schema is not None:
        corps["format"] = schema_json(schema)
    donnees = _poster(f"{fournisseurs.racine(connexion['adresse'])}/api/chat", connexion, corps)
    suivi["modele"] = connexion["modele"]
    if donnees.get("eval_count") and donnees.get("eval_duration"):
        suivi["debit"] = donnees["eval_count"] / (donnees["eval_duration"] / 1e9)  # tokens par seconde
    return _lire_reponse((donnees.get("message") or {}).get("content"), schema, donnees.get("done_reason") == "length")


def _appel_anthropic(connexion: dict, prompt: str, _temperature: float | None, schema: types.Schema | None,
                     suivi: dict) -> dict:
    # Pas de température : l'API de Claude ne l'accepte plus
    reglages: dict[str, Any] = {
        "model": connexion["modele"],
        "max_tokens": MAX_TOKENS_CLAUDE,
        "messages": [{"role": "user", "content": prompt}],
    }
    if schema is not None:
        reglages["output_config"] = {"format": {"type": "json_schema", "schema": schema_json(schema, bornes=False)}}
    if connexion["modele"] in MODELES_REPLI_CLAUDE:
        reglages.update(betas=[BETA_REPLI_CLAUDE], fallbacks="default")
    client = fournisseurs.client_anthropic(connexion["cle"], DELAI_REPONSE_SEC)
    try:
        with client.beta.messages.stream(**reglages) as flux:
            message = flux.get_final_message()
    except anthropic.APIConnectionError as exc:
        raise ErreurIA(type(exc).__name__, "serveur") from exc
    except anthropic.APIStatusError as exc:
        # Erreur annoncée pendant la réponse : le code HTTP était déjà 200
        code = exc.status_code if exc.status_code >= 400 else 500
        raise _erreur_http(code, _message_erreur(exc.body or exc.message), exc.response.headers.get("retry-after")) from exc
    if message.stop_reason == "refusal":
        raise ErreurIA("filtres de sécurité de Claude", "refus")
    suivi["modele"] = message.model
    texte = "".join(bloc.text for bloc in message.content if bloc.type == "text")
    return _lire_reponse(texte, schema, message.stop_reason == "max_tokens")


_APPELS = {"openai": _appel_openai, "ollama": _appel_ollama, "anthropic": _appel_anthropic}


# ------------------------------------------------------------------------------------------------ appel régulé
def _erreur_finale(connexion: dict, erreur: ErreurIA, relance_faite: bool) -> ErreurIA:
    """Message affiché dans l'application quand l'IA n'a pas pu répondre."""
    nom, modele = nom_complet(connexion), connexion["modele"]
    detail = str(erreur)
    if connexion["cle"]:
        detail = detail.replace(connexion["cle"], "•••")
    reglage = "dans la fenêtre « Connexions » (bouton ⚙ en haut de la page)"
    relance = ", même après une relance automatique" if relance_faite else ""
    panne = f"{nom} est en panne, saturée ou injoignable pour le moment{relance} ({detail}). Réessaie dans quelques minutes."
    if connexion["fournisseur"] == "locale":
        panne = (f"L'IA locale {nom} ne répond pas à l'adresse {connexion['adresse']} ({detail}) : vérifie que la machine "
                 "est allumée et que l'IA est lancée.")
    messages = {
        "serveur": panne,
        "quota_minute": f"Limite de requêtes par minute atteinte avec {nom}{relance}. Réessaie dans une minute.",
        "quota_jour": f"Quota du jour épuisé avec {nom}. Réessaie demain, ou choisis une autre IA {reglage}.",
        "credit": f"Crédit épuisé ou paiement à activer pour {nom} ({detail}). Recharge ton compte, ou choisis une autre "
                  f"IA {reglage}.",
        "reponse": f"Réponse inexploitable de {nom} ({detail}){relance}. Relance la génération, ou choisis un autre "
                   f"modèle {reglage}.",
        "modele": f"Modèle « {modele} » introuvable ou non autorisé ({detail}) : choisis-en un autre {reglage}.",
        "refus": f"{nom} a refusé de répondre ({detail}). Choisis une autre IA {reglage}.",
        "contexte": f"La demande du coach est trop longue pour {nom} ({detail}) : choisis un modèle à plus grand "
                    f"contexte {reglage}.",
        "memoire": f"La machine n'a pas assez de mémoire pour {nom} ({detail}) : choisis un modèle plus petit {reglage}.",
        "cle": f"Clé refusée pour {nom} ({detail}) : remplace-la ou choisis une autre IA {reglage}.",
    }
    return ErreurIA(messages.get(erreur.nature) or f"Échec de la génération avec {nom} : {detail}", erreur.nature)


def _appeler_connexion(connexion: dict, prompt: str, etiquette: str, temperature: float, schema: types.Schema | None,
                       relancer: bool, suivi: dict) -> dict:
    """
    Un appel à une IA autre que Gemini, avec au plus une relance (erreur temporaire, limite par minute, réponse
    inexploitable). Sans `relancer` (une IA de secours attend), seule une réponse inexploitable est redemandée. Une
    structure ou une température refusée par le service est retirée, et l'appel refait.
    """
    # Les modèles à réflexion d'OpenAI refusent toute température autre que celle par défaut
    temperature_active = None if connexion["fournisseur"] == "openai" else temperature
    schema_actif = schema
    relance_faite = False
    if _LOCK_IA.locked():
        progression.preciser("En attente : une autre demande à l'IA est en cours")
    with _LOCK_IA:
        while True:
            mentions = (" • sans schéma" if schema is not None and schema_actif is None else "") + (
                " • relance" if relance_faite else "")
            progression.journal(
                f"[{datetime.now().strftime('%H:%M:%S')}] Appel IA ({etiquette}) • {nom_complet(connexion)}{mentions}..."
            )
            progression.preciser(
                f"{'Nouvel essai envoyé' if relance_faite else 'Demande envoyée'} à {nom_complet(connexion)} : en attente "
                "de sa réponse" + (" (une IA locale peut mettre plusieurs minutes)" if connexion["fournisseur"] == "locale" else "")
            )
            debut = time.monotonic()
            try:
                try:
                    protocole = fournisseurs.protocole(connexion)
                except requests.RequestException as exc:
                    raise ErreurIA(type(exc).__name__, "serveur") from exc
                resultat = _APPELS[protocole](connexion, prompt, temperature_active, schema_actif, suivi)
            except ErreurIA as exc:
                finale = _erreur_finale(connexion, exc, relance_faite)
                progression.journal(f"[{etiquette}] Échec ({exc.nature}) : {finale}")
                if exc.nature == "temperature" and temperature_active is not None:
                    temperature_active = None
                    continue
                if exc.nature == "schema" and schema_actif is not None:
                    schema_actif = None
                    continue
                # Machine locale éteinte : attendre n'y changerait rien
                temporaire = relancer and connexion["fournisseur"] != "locale" and exc.nature in NATURES_RELANCABLES
                if not relance_faite and (temporaire or exc.nature == "reponse"):
                    relance_faite = True
                    delai = 0.0
                    if exc.nature != "reponse":
                        defaut = DELAI_RELANCE_SERVEUR_SEC if exc.nature == "serveur" else DELAI_RELANCE_QUOTA_MINUTE_SEC
                        delai = min(DELAI_RELANCE_MAX_SEC, getattr(exc, "attente", 0) or defaut)
                    progression.alerter(
                        gemini_client.PHRASES_RELANCE[exc.nature].format(nom=f"« {connexion['nom']} »"), delai
                    )
                    if delai:
                        gemini_client._pause(delai)
                    continue
                progression.preciser(f"Pas de réponse utilisable de {nom_complet(connexion)}")
                raise finale from exc
            duree = round(time.monotonic() - debut, 1)
            progression.journal(f"[{datetime.now().strftime('%H:%M:%S')}] Succès ({etiquette}) en {duree} s.")
            progression.preciser(f"Réponse reçue de {nom_complet(connexion)} en {round(duree)} s")
            return resultat


def _appeler(connexion: dict | None, prompt: str, etiquette: str, temperature: float, schema: types.Schema | None,
             usage: str | None, relancer: bool, suivi: dict) -> dict:
    """Aiguille vers Gemini (connexion None : clé du fichier .env) ou vers une autre IA."""
    if connexion is None or connexion["fournisseur"] == "gemini":
        resultat = gemini_client.appeler_gemini_json(
            prompt, etiquette, temperature, schema, usage, connexion=connexion, relancer=relancer, suivi=suivi
        )
    else:
        resultat = _appeler_connexion(connexion, prompt, etiquette, temperature, schema, relancer, suivi)
    suivi["nom"] = connexion["nom"] if connexion else "Gemini"
    suivi["fournisseur"] = connexion["fournisseur"] if connexion else "gemini"
    return resultat


def appeler_ia_json(
    prompt: str,
    etiquette: str = "Coach IA",
    temperature: float = 0.2,
    schema: types.Schema | None = None,
    usage: str | None = None,
    suivi: dict | None = None,
) -> dict[str, Any]:
    """
    Demande au coach IA une réponse JSON conforme à `schema`, par l'IA choisie dans la fenêtre ⚙ puis, si elle n'est pas
    disponible, par celle de secours. `usage` (« macro » ou « hebdo ») ne sert qu'à Gemini (modèle dédié du .env).
    `suivi`, s'il est fourni, reçoit l'IA qui a répondu : {"nom", "fournisseur", "modele"}, et "secours_de" (nom de l'IA
    remplacée) si le secours a servi.
    """
    chaine: list[dict | None] = list(connexions_ia.chaine())  # lue à chaque appel : un changement vaut dès le suivant
    if not chaine and gemini_client.cle_env_gemini():
        chaine = [None]
    if not chaine:
        raise ErreurIA(MESSAGE_AUCUNE_IA, "cle")
    suivi = suivi if suivi is not None else {}
    suivi.clear()
    principale, secours = chaine[0], chaine[1] if len(chaine) > 1 else None
    try:
        return _appeler(principale, prompt, etiquette, temperature, schema, usage, secours is None, suivi)
    except ErreurIA as exc:
        if secours is None or exc.nature not in LIBELLES_SECOURS:
            raise
        motif = LIBELLES_SECOURS[exc.nature]
        progression.journal(f"[{etiquette}] « {principale['nom']} » : {motif}. Relais par l'IA de secours « {secours['nom']} ».")
        progression.alerter(f"« {principale['nom']} » : {motif}. L'IA de secours « {secours['nom']} » prend le relais")
    try:
        resultat = _appeler(secours, prompt, etiquette, temperature, schema, usage, True, suivi)
    except ErreurIA as exc:
        raise ErreurIA(
            f"« {principale['nom']} » n'a pas pu répondre ({motif}), et l'IA de secours non plus. {exc}", exc.nature
        ) from exc
    suivi["secours_de"] = principale["nom"]
    return resultat


# ------------------------------------------------------------------------------------------------ essai d'une connexion
_SCHEMA_ESSAI = schema_objet({"reponse": schema_texte(enum=["pret"])})


def essayer(id_cle: str) -> dict:
    """Petite génération réelle pour vérifier qu'une IA répond au bon format : {"duree_s", "message"}."""
    connexion = connexions_ia.lire(id_cle)
    suivi: dict[str, Any] = {}
    debut = time.monotonic()
    _appeler(connexion, 'Réponds uniquement par ce JSON : {"reponse": "pret"}', "Essai de connexion", 0.0,
             _SCHEMA_ESSAI, None, False, suivi)
    duree = round(time.monotonic() - debut, 1)
    message = f"« {connexion['nom']} » répond au bon format en {str(duree).replace('.', ',')} s."
    if suivi.get("debit"):
        minutes = max(1, round(TOKENS_PROGRAMME_SEMAINE / suivi["debit"] / 60))
        message += (f" Vitesse : {str(round(suivi['debit'], 1)).replace('.', ',')} tokens par seconde, soit au moins "
                    f"{minutes} min pour le programme d'une semaine.")
    return {"duree_s": duree, "message": message}
