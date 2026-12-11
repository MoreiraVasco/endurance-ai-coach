import json
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any

from google import genai
from google.genai import types

import config
from core import cles_gemini
from core.database import (
    JOURS_SEMAINE_ORDRE,
    NIVEAUX_OBJECTIF,
    SPORTS_OBJECTIF,
    _normaliser_objectifs_intermediaires,
    calculer_echeance_et_phase,
)
from core.repositories import (
    get_analyses_macro_8_semaines,
    get_contexte_macro_planning,
    get_donnees_semaine_coach,
    get_historique_plans_coach,
    get_profil_athlete,
    get_profil_entrainement_actif,
    get_profil_entrainement_par_id,
)
from core.utils import (
    canoniser_discipline,
    date_du_jour_semaine,
    index_jour_fr,
    jours_ecoules_semaine,
    lundi_semaine_cible,
    parse_duree_min_tolerante,
    parse_float_tolerant,
    parse_int_tolerant,
    sans_accents,
)
from services.metrics_service import estimer_fc_repos_reference

LIBELLES_REGLES_AGENCEMENT = {
    "separer_sorties_longues_weekend": (
        "Séparer la sortie longue vélo et la sortie longue course à pied sur deux jours distincts du week-end "
        "(sauf enchaînement / brick court explicitement prévu en phase spécifique)."
    ),
    "pas_intense_veille_sortie_longue": (
        "Ne placer aucune séance à haute intensité (seuil, VMA, force lourde) la veille d'une sortie longue."
    ),
    "cap_en_kilometres": (
        "Exprimer systématiquement le volume de course à pied en kilomètres (jamais uniquement en minutes)."
    ),
    "z2_strict_endurance": (
        "Maintenir toutes les séances d'endurance fondamentale strictement sous le plafond cardiaque Z2 (<= plafond_z2_bpm)."
    ),
    "pas_enchainement_nat_cap_intense": (
        "Éviter de cumuler une séance intense de natation et une séance intense de course à pied le même jour."
    ),
}

LIBELLES_DISCIPLINES_FIXES = {
    "natation": "Natation",
    "velo": "Vélo",
    "course": "Course à pied",
    "cap": "Course à pied",
    "renfo": "Renforcement / Musculation",
    "musculation": "Renforcement / Musculation",
}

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
_NOMS_ERREURS_RESEAU = {"ConnectError", "ConnectTimeout", "ReadTimeout", "ReadError", "RemoteProtocolError", "Timeout"}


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
        print(f"[Régulation RPM] Pause de {attente}s avant appel Gemini...", flush=True)
        _pause(attente)
    _DERNIER_APPEL_TS = time.monotonic()


def extraire_bloc_json(texte_brut: str) -> dict[str, Any]:
    """Extrait proprement un objet JSON valide depuis une réponse texte Gemini."""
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
        raise ValueError("La réponse JSON reçue de Gemini n'est pas un objet valide.")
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
    nature: str, modele: str, exc: Exception | None, libelle_cle: str | None = None
) -> RuntimeError:
    """
    Message affiché dans l'application quand la relance (et le modèle de secours) n'ont pas suffi.
    `libelle_cle` nomme la clé utilisée (« « Perso » », « du fichier .env ») quand elle est en cause.
    """
    detail = _texte_erreur(exc) if exc is not None else ""
    avec_cle = f" avec la clé {libelle_cle}" if libelle_cle else ""
    messages = {
        "quota_jour": (
            f"Quota journalier (RPD) Gemini atteint pour '{modele}'{avec_cle}. Réessaie après sa réinitialisation, "
            "à minuit heure du Pacifique (9 h à Paris)."
        ),
        "quota_minute": (
            f"Limite de requêtes par minute de Gemini atteinte pour '{modele}', même après une relance automatique. "
            "Réessaie dans une minute."
        ),
        "serveur": (
            f"Modèle '{modele}' temporairement saturé ou injoignable côté Google, même après une relance "
            "automatique. Réessaie dans quelques minutes."
        ),
        "reponse": (
            f"Réponse de Gemini inexploitable avec '{modele}' ({detail}), même après une relance automatique. "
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
    return RuntimeError(messages.get(nature) or f"Échec génération Gemini ({modele}) : {exc}")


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
    (clé, origine, libellé) de la clé API Gemini utilisée : la clé choisie parmi celles saisies sur le site
    (origine « application », prioritaire, libellé « « Perso » »), sinon celle du fichier .env ou des variables
    d'environnement (origine « env », libellé « du fichier .env »), sinon ("", None, None).
    """
    active = cles_gemini.cle_active()
    if active:
        return active[0], "application", f"« {active[1]} »"
    cle = cle_env_gemini()
    return (cle, "env", "du fichier .env") if cle else ("", None, None)


def cle_api_gemini() -> tuple[str, str | None]:
    """Clé API Gemini utilisée et son origine (« application », « env » ou None) : voir cle_gemini_utilisee()."""
    cle, origine, _libelle = cle_gemini_utilisee()
    return cle, origine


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


def appeler_gemini_json(
    prompt: str,
    etiquette: str = "Coach IA",
    temperature: float = 0.2,
    schema: types.Schema | None = None,
    usage: str | None = None,
) -> dict[str, Any]:
    """
    Point d'entrée unique et régulé vers Gemini pour le Macro-Planner et le Coach Hebdomadaire.

    - `schema` : structure imposée à la réponse (sortie structurée). Si l'API refuse le schéma, l'appel est
      refait sans lui ; la réponse reste de toute façon nettoyée par les garde-fous.
    - Une relance automatique après une erreur temporaire de Google ou du réseau (500, 502, 503, 504), une
      limite de requêtes par minute (429) ou une réponse vide / JSON invalide. Pas de relance sur un quota
      journalier épuisé.
    - `usage` ('macro' ou 'hebdo') choisit le modèle (`modele_gemini`). Si ce modèle dédié reste indisponible
      (quota, saturation, réponse inexploitable, modèle introuvable), l'appel bascule sur GEMINI_MODEL.
    """
    # Clé lue à chaque appel : passer sur une autre clé dans la fenêtre ⚙ vaut dès l'appel suivant
    cle_api, _origine, libelle_cle = cle_gemini_utilisee()
    if not cle_api:
        raise RuntimeError(
            "Clé API Gemini manquante : ajoute-la dans la fenêtre « Connexions » (bouton ⚙ en haut de la page)."
        )

    modeles = list(dict.fromkeys((modele_gemini(usage), modele_gemini())))
    vertex = False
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
                print(
                    f"[{datetime.now().strftime('%H:%M:%S')}] Appel Gemini ({etiquette}) • modèle='{modele}'{mentions}...",
                    flush=True,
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
                        print(f"[{etiquette}] Schéma de réponse refusé ({_texte_erreur(exc)}) : nouvel essai sans schéma.", flush=True)
                        schema_actif = None
                        continue
                    if nature in NATURES_RELANCABLES and not relance_faite:
                        relance_faite = True
                        delai = _delai_relance(nature, exc)
                        libelle = LIBELLES_NATURE_ERREUR[nature]
                        print(
                            f"[{etiquette}] {libelle[0].upper()}{libelle[1:]} ({_texte_erreur(exc)}) : "
                            f"relance automatique{f' dans {round(delai)} s' if delai else ''}.",
                            flush=True,
                        )
                        _pause(delai)
                        continue
                    break
                print(
                    f"[{datetime.now().strftime('%H:%M:%S')}] Succès ({etiquette}) en {round(time.time() - debut, 1)} s.",
                    flush=True,
                )
                return resultat
            if nature in NATURES_BASCULE and rang + 1 < len(modeles):
                print(
                    f"[{etiquette}] Modèle '{modele}' indisponible ({LIBELLES_NATURE_ERREUR[nature]}) : "
                    f"bascule sur '{modeles[rang + 1]}'.",
                    flush=True,
                )
                continue
            raise _erreur_gemini_finale(nature, modele, derniere, libelle_cle) from derniere
    raise RuntimeError("Aucun modèle Gemini configuré.")  # inatteignable : `modeles` n'est jamais vide


# ---------------------------------------------------------------- schémas de réponse (sortie structurée Gemini)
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


_sans_accents = sans_accents  # alias conservé pour compatibilité (canoniser_discipline vit dans core.utils)


def normaliser_jour_fr(val: str) -> str:
    txt = _sans_accents(val)
    for j in JOURS_SEMAINE_ORDRE:
        if txt.startswith(j.lower()[:3]):
            return j
    return "Lundi"


def extraire_flags_profil(profil_entrainement: dict[str, Any]) -> dict[str, Any]:
    """Résout de façon identique les modes IA Auto vs Fixes par discipline pour les deux coaches."""
    p = profil_entrainement or {}
    has_per_disc_q = any(
        k in p
        for k in (
            "quotas_ia_auto_natation",
            "quotas_ia_auto_velo",
            "quotas_ia_auto_course",
            "quotas_ia_auto_renfo",
        )
    )
    if has_per_disc_q:
        q_nat = bool(p.get("quotas_ia_auto_natation"))
        q_velo = bool(p.get("quotas_ia_auto_velo"))
        q_cap = bool(p.get("quotas_ia_auto_course"))
        q_renfo = bool(p.get("quotas_ia_auto_renfo"))
    else:
        q_nat = q_velo = q_cap = q_renfo = bool(p.get("quotas_ia_auto"))

    has_per_disc_sl = any(
        k in p for k in ("sortie_longue_ia_auto_velo", "sortie_longue_ia_auto_course")
    )
    if has_per_disc_sl:
        sl_velo = bool(p.get("sortie_longue_ia_auto_velo"))
        sl_cap = bool(p.get("sortie_longue_ia_auto_course"))
    else:
        sl_velo = sl_cap = bool(p.get("sortie_longue_ia_auto"))

    return {
        "q_nat_auto": q_nat,
        "q_velo_auto": q_velo,
        "q_cap_auto": q_cap,
        "q_renfo_auto": q_renfo,
        "nb_natation": max(0, parse_int_tolerant(p.get("nb_natation"), 0)),
        "nb_velo": max(0, parse_int_tolerant(p.get("nb_velo"), 0)),
        "nb_course": max(0, parse_int_tolerant(p.get("nb_course"), 0)),
        "nb_renfo": max(0, parse_int_tolerant(p.get("nb_renfo"), 0)),
        "sl_velo_auto": sl_velo,
        "sl_cap_auto": sl_cap,
        "max_velo_min": parse_int_tolerant(p.get("duree_max_sortie_longue_velo"), 0) or 240,
        "max_cap_km": parse_float_tolerant(p.get("distance_max_sortie_longue_cap"), 0.0) or 24.0,
    }


# Correspondance discipline canonique -> (clé du flag IA auto, clé du quota fixe, libellé)
QUOTAS_DISCIPLINES = {
    "natation": ("q_nat_auto", "nb_natation", "Natation"),
    "velo": ("q_velo_auto", "nb_velo", "Vélo"),
    "course": ("q_cap_auto", "nb_course", "Course à pied"),
    "renfo": ("q_renfo_auto", "nb_renfo", "Renforcement"),
}


def _ligne_quota(flags: dict[str, Any], discipline: str) -> str:
    cle_auto, cle_nb, libelle = QUOTAS_DISCIPLINES[discipline]
    if flags[cle_auto]:
        return f"     * {libelle} : IA AUTO (optimisation libre)"
    nb = flags[cle_nb]
    if nb == 0:
        return f"     * {libelle} : AUCUNE séance (quota fixe = 0)"
    return f"     * {libelle} : {nb} séance(s) strictement attendue(s)"


# --------------------------------------------------------------------------- objectifs intermédiaires
CONSIGNES_NIVEAU_OBJECTIF = {
    1: (
        "course d'entraînement, sans affûtage ni récupération spécifique : elle remplace une séance de sa "
        "discipline (idéalement la séance de qualité de la semaine) et le volume de la semaine reste celui "
        "de la prépa principale."
    ),
    2: (
        "mini-affûtage : aucune séance intense ni longue les 2 jours précédents, veille légère (une séance "
        "d'activation de 45 min au plus), lendemain en récupération active (une séance facile d'une heure "
        "au plus) ; le reste de la semaine suit la prépa principale."
    ),
    3: (
        "affûtage court : volume de la semaine réduit d'environ 30 %, dernière séance intense 3 à 4 jours "
        "avant, veille très légère (30 min au plus), repos complet le lendemain puis 2 à 3 jours faciles "
        "(davantage après une longue distance) ; signale l'impact sur la prépa principale."
    ),
}
_CONSIGNES_JOUR_J_OBJECTIF = {
    1: "Course d'entraînement : allure contrôlée, au ressenti, sans se mettre dans le rouge.",
    2: "Échauffement de 15 à 20 min avec quelques accélérations, départ prudent puis course à l'objectif.",
    3: "Échauffement complet, départ maîtrisé puis engagement total jusqu'à l'arrivée.",
}
# Libellés contrôlés (jamais le nom libre de la course) : la discipline canonique reste celle du sport
DISCIPLINE_SEANCE_OBJECTIF = {
    "course": "Course à pied — Objectif",
    "velo": "Vélo — Objectif",
    "natation": "Natation — Objectif",
    "triathlon": "Compétition — Objectif intermédiaire",
}
_RE_DISTANCE_OBJECTIF = re.compile(r"(\d[\d ]*(?:[.,]\d+)?)\s*(km|k|m)\b")
# Indices d'une séance intense (texte sans accents) : à adoucir la veille ou le lendemain d'un objectif
_RE_SEANCE_INTENSE = re.compile(
    r"\bz(?:one)?\s?[3-5]\b|seuil|vma|fraction|interval|tempo|\bpma\b|sprint|allure (?:specifique|objectif|course)"
    r"|\d+\s*[x×]\s*\d"
)

# --------------------------------------------------------------------------- contrôles de charge de la semaine
# Séance « dure » (nombre de séances intenses, jours consécutifs, veille de sortie longue) : lue dans l'intensité et
# la cible seulement. Les consignes ne comptent pas : une série « 10x100 m aérobie » ou un « sans seuil » y
# tromperaient la détection. Le tempo (Z3) et l'allure Ironman ne sont pas des séances dures. Seuls le vélo et la
# course à pied (enchaînements et courses compris) comptent dans les contrôles : la natation intense, peu
# traumatisante, n'est regardée que par la règle cochée « natation et course à pied intenses le même jour ».
_RE_SEANCE_DURE = re.compile(
    r"\bz(?:one)?\s?[45]\b|seuil|vma|vo2|\bpma\b|fractionn|sprint|lactique|anaerobi|sweet spot|haute intensite"
    r"|allure (?:5|10)\s?k"
)
# Fragments niés retirés avant la détection : « sans seuil », « pas de VMA », « jamais en Z4 », « sous le seuil »...
_RE_NEGATION_INTENSITE = re.compile(
    r"\b(?:sans|pas de|aucune?|jamais|eviter|interdit\w*|sous(?: le)?|en dessous du|inferieure? au)\b[^,;:|/()+.]*"
)
TOLERANCE_VOLUME_SEMAINE = 0.10  # volume d'endurance toléré jusqu'à +10 % au-dessus du volume prévu
ECART_SIGNALEMENT_VOLUME_BAS = 0.10  # programme signalé s'il est à plus de 10 % sous le volume prévu
DUREE_MIN_SEANCE_RACCOURCIE = 30  # une séance raccourcie ne descend jamais sous 30 min...
PART_MAX_RACCOURCIE = 0.25  # ... ni ne perd plus du quart de sa durée
# Macro-planning avec structure de saison : semaine complétée si elle est à plus de 5 % sous son volume visé, en
# allongeant ses séances faciles d'endurance d'un quart au plus chacune
ECART_ALLONGEMENT_VOLUME_BAS = 0.05
PART_MAX_ALLONGEE = 0.25
PART_MAX_ALLONGEE_COURSE = 0.15  # course à pied : 15 % au plus (impacts)
DISCIPLINES_VOLUME_ENDURANCE = {"natation", "velo", "course", "brick", "competition"}
# Séances intenses de vélo / course par semaine : 2 dans les phases légères (base, reprise, récupération, assimilation,
# affûtage, semaine de course), 3 dans toutes les autres (développement, seuil, endurance, spécifique, pic...)
MAX_SEANCES_DURES = {"legere": 2, "construction": 3}
_RE_PHASE_LEGERE = re.compile(
    r"\bbase\b|foncier|preparation generale|reprise|recup|assimilation|decharge|allege|transition|affutage|taper"
    r"|semaine (?:de )?course|race week"
)
DUREE_SORTIE_LONGUE_MIN = {"velo": 150, "brick": 150, "course": 75}


def libelle_objectif_intermediaire(objectif: dict[str, Any]) -> str:
    """« 10 km de Paris (Course à pied, 10 km, objectif « 40 min ») — niveau 2 « Bien performer » »."""
    details = [SPORTS_OBJECTIF.get(objectif["sport"], objectif["sport"])]
    if objectif.get("distance"):
        details.append(objectif["distance"])
    if objectif.get("objectif"):
        details.append(f"objectif « {objectif['objectif']} »")
    niveau = objectif["niveau"]
    return f"{objectif['nom']} ({', '.join(details)}) — niveau {niveau} « {NIVEAUX_OBJECTIF[niveau]} »"


def _chrono_objectif_min(texte: str | None) -> int:
    """Chrono visé lu dans un texte libre (« 1h45 », « sub 3h », « 1:45:00 », « 39:30 », « sous 40 min ») ; 0 si absent."""
    t = sans_accents(texte)
    m = re.search(r"(\d{1,2})\s*h\s*(\d{1,2})?", t)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2) or 0)
    m = re.search(r"(\d{1,2}):(\d{2}):(\d{2})", t)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.search(r"(\d{1,3}):(\d{2})", t)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d{1,3})\s*(?:min|mn|')", t)
    return int(m.group(1)) if m else 0


def _distance_objectif_km(objectif: dict[str, Any]) -> float:
    """Distance lue dans le champ libre « distance » (« 10 km », « 10k », « 1 500 m », « semi », « marathon »)."""
    t = sans_accents(objectif.get("distance"))
    m = _RE_DISTANCE_OBJECTIF.search(t)
    if m:
        valeur = parse_float_tolerant(m.group(1).replace(" ", ""), 0.0)
        return round(valeur / 1000.0, 2) if m.group(2) == "m" else valeur
    if objectif.get("sport") == "course":
        if "semi" in t:
            return 21.1
        if "marathon" in t:
            return 42.2
    return 0.0


def _format_triathlon_objectif(objectif: dict[str, Any]) -> tuple[int, float]:
    """Durée (min) et distance totale (km) typiques d'un triathlon d'après son format (XS, S, M, 70.3, Ironman)."""
    t = sans_accents(f"{objectif.get('distance')} {objectif.get('nom')}")
    mots = set(re.split(r"[\s/(),]+", t))
    if any(k in t for k in ("70.3", "70,3", "half", "113")) or "l" in mots:
        return 330, 113.0
    if any(k in t for k in ("ironman", "xxl", "226", "full")):
        return 720, 226.0
    if any(k in t for k in ("olymp", "51,5", "51.5")) or mots & {"m", "cd"}:
        return 150, 51.5
    if "xs" in mots or "decouverte" in t:
        return 50, 12.9
    if "sprint" in t or "s" in mots:
        return 80, 25.75
    return 120, 0.0


def estimer_duree_objectif(objectif: dict[str, Any], profil_athlete: dict[str, Any] | None = None) -> tuple[int, float]:
    """Durée (min, arrondie à 5) et distance (km) d'une course objectif : chrono visé, sinon seuils de l'athlète."""
    pa = profil_athlete or {}
    sport = objectif.get("sport")
    if sport == "triathlon":
        duree, km = _format_triathlon_objectif(objectif)
    else:
        km = _distance_objectif_km(objectif)
        if sport == "course":
            allure_sec = parse_float_tolerant(pa.get("allure_seuil_cap_sec"), 0.0) or 300.0
            texte = sans_accents(f"{objectif.get('distance')} {objectif.get('nom')}")
            if "trail" in texte or km > 42.2:
                facteur = 1.5
            elif km <= 10:
                facteur = 1.03
            elif km <= 21.1:
                facteur = 1.08
            else:
                facteur = 1.15
            duree = km * allure_sec * facteur / 60.0 if km else 60
        elif sport == "velo":
            duree = km / 28.0 * 60.0 if km else 150
        else:
            css_sec = parse_float_tolerant(pa.get("css_natation_sec"), 0.0) or 120.0
            duree = km * 10.0 * css_sec * 1.05 / 60.0 if km else 45
    chrono = _chrono_objectif_min(objectif.get("objectif"))
    if chrono:
        duree = chrono
    return max(10, int(round(duree / 5.0)) * 5), round(km, 2)


def formater_objectifs_intermediaires(profil_entrainement: dict[str, Any], date_ref: date | None = None) -> str:
    """Section du cadre unifié : objectifs intermédiaires à venir (ou courus depuis moins de 14 jours) et règles par niveau."""
    ref = date_ref or date.today()
    date_principale = (profil_entrainement.get("date_competition") or "").strip()[:10]
    objectifs = [
        o
        for o in _normaliser_objectifs_intermediaires(profil_entrainement.get("objectifs_intermediaires"))
        if o["date"] != date_principale and (date.fromisoformat(o["date"]) - ref).days >= -14
    ]
    if not objectifs:
        return ""
    lignes = ["5. OBJECTIFS INTERMÉDIAIRES PENDANT LA PRÉPARATION (la compétition principale reste prioritaire) :"]
    for o in objectifs:
        ecart = (date.fromisoformat(o["date"]) - ref).days
        quand = f"J-{ecart}" if ecart >= 0 else f"courue il y a {-ecart} jour(s)"
        lignes.append(f"   - {o['date']} ({quand}) : {libelle_objectif_intermediaire(o)}")
    lignes.append("   Règles selon le niveau d'envie de performer :")
    for niveau in sorted({o["niveau"] for o in objectifs}):
        lignes.append(f"   - Niveau {niveau} « {NIVEAUX_OBJECTIF[niveau]} » : {CONSIGNES_NIVEAU_OBJECTIF[niveau]}")
    lignes.append(
        "   - Le jour J, la course est posée automatiquement à sa date (veille et lendemain encadrés selon le niveau) "
        "et compte comme une séance de sa discipline dans les quotas. Ne décale jamais l'affûtage ni le pic de forme "
        "de la compétition principale pour ces objectifs."
    )
    return "\n".join(lignes)


def _jour_semaine_ou_none(index: int) -> str | None:
    return JOURS_SEMAINE_ORDRE[index] if 0 <= index <= 6 else None


def _objectifs_intermediaires_semaine(
    profil_entrainement: dict[str, Any],
    lundi_semaine: date | None,
    a_eviter: set[str],
    exclus: set[str],
    notes: list[str],
    motif_eviction: str,
) -> list[dict[str, Any]]:
    """
    Objectifs intermédiaires dont le jour J, la veille ou le lendemain tombe dans la semaine.
    Une course d'une discipline à éviter (ex. blessure déclarée) n'est pas programmée.
    """
    if not lundi_semaine:
        return []
    date_principale = (profil_entrainement.get("date_competition") or "").strip()[:10]
    resultat: list[dict[str, Any]] = []
    for o in _normaliser_objectifs_intermediaires(profil_entrainement.get("objectifs_intermediaires")):
        if o["date"] == date_principale:
            continue
        ecart = (date.fromisoformat(o["date"]) - lundi_semaine).days
        if ecart < -1 or ecart > 7:
            continue
        jour = _jour_semaine_ou_none(ecart)
        sport_canon = o["sport"] if o["sport"] in QUOTAS_DISCIPLINES else None
        if ({sport_canon} if sport_canon else {"natation", "velo", "course"}) & a_eviter:
            if jour and jour not in exclus:
                notes.append(f"Objectif « {o['nom']} » du {jour} non programmé : {motif_eviction}.")
            continue
        # Séance du coach reconnue comme la course (fusionnée si elle la mentionne) ; séances en conflit le jour J
        canons_base = {sport_canon, "competition", "autre"} if sport_canon else {"competition", "autre", "brick"}
        resultat.append({
            **o,
            "jour": jour,
            "veille": _jour_semaine_ou_none(ecart - 1),
            "lendemain": _jour_semaine_ou_none(ecart + 1),
            "sport_canon": sport_canon,
            "exclusif": o["niveau"] >= 2 or sport_canon is None,
            "canons_base": canons_base,
            "canons_conflit": canons_base | ({"brick"} if sport_canon in ("velo", "course") else set()),
            "base": None,
        })
    return resultat


def _seance_objectif_intermediaire(objectif: dict[str, Any], profil_athlete: dict[str, Any]) -> dict[str, Any]:
    """Séance de course du jour J ; les consignes, la nutrition et les étapes proposées par le coach sont conservées."""
    base = objectif.get("base") or {}
    duree, km = estimer_duree_objectif(objectif, profil_athlete)
    niveau = objectif["niveau"]
    sport_txt = SPORTS_OBJECTIF.get(objectif["sport"], objectif["sport"])
    precisions_coach = str(base.get("consignes") or base.get("contenu") or "").strip()
    entete = (
        f"JOUR J — {objectif['nom']} ({', '.join(x for x in (sport_txt, objectif['distance']) if x)}), "
        f"objectif intermédiaire de niveau {niveau} « {NIVEAUX_OBJECTIF[niveau]} »."
    )
    return {
        "jour": objectif["jour"],
        "discipline": DISCIPLINE_SEANCE_OBJECTIF[objectif["sport"]],
        "duree_min": duree,
        "distance_km": km,
        "distance_cible": objectif["distance"] or (f"{km:g} km" if km else "-"),
        "volume": f"{objectif['distance']} (~{_formater_duree_humaine(duree)})"
        if objectif["distance"]
        else f"~{_formater_duree_humaine(duree)}",
        "intensite": f"Compétition — {NIVEAUX_OBJECTIF[niveau]}",
        "cible_cardio_allure": objectif["objectif"]
        or str(base.get("cible_cardio_allure") or "").strip()
        or ("Au ressenti" if niveau == 1 else "Allure course"),
        "consignes": " ".join(x for x in (entete, _CONSIGNES_JOUR_J_OBJECTIF[niveau], precisions_coach) if x),
        "nutrition": str(base.get("nutrition") or base.get("nutrition_consigne") or "").strip()
        or "Repas digeste 3 h avant, hydratation régulière ; glucides en course si l'effort dépasse 1 h.",
        "justification_ecart_excel": f"Objectif intermédiaire du profil (niveau {niveau} « {NIVEAUX_OBJECTIF[niveau]} »).",
        "etapes_garmin": base.get("etapes_garmin") if isinstance(base.get("etapes_garmin"), list) else [],
    }


def _encadrer_veille_lendemain(
    seances: list[dict[str, Any]],
    regles: dict[str, dict[str, Any]],
    notes: list[str],
    cibles_faciles: dict[str, dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """
    Veille et lendemain d'un objectif : `regles[jour]` = {"type": "veille" | "lendemain", "max": durée max
    (0 = repos complet), "motif", "sport", "intensite", "consigne"}. Une seule séance est gardée (de préférence
    du sport de la course, sinon la plus courte), plafonnée et facile. Une séance d'endurance raccourcie ou
    intense décrivait une autre séance : ses consignes sont remplacées, et si elle était intense, sa cible
    (`cibles_faciles[type][discipline]`) et ses étapes Garmin aussi. Un renforcement garde ses exercices, en léger.
    """
    par_jour: dict[str, list[dict[str, Any]]] = {}
    for s in seances:
        par_jour.setdefault(s["jour"], []).append(s)
    resultat: list[dict[str, Any]] = []
    for jour, liste in par_jour.items():
        regle = regles.get(jour)
        if not regle:
            resultat.extend(liste)
            continue
        if regle["max"] <= 0:
            for s in liste:
                notes.append(f"{s['discipline']} du {jour} retirée : {regle['motif']} (repos complet).")
            continue
        garde = min(
            liste,
            key=lambda s: (canoniser_discipline(s["discipline"]) != regle["sport"], int(s["duree_min"] or 0)),
        )
        for s in liste:
            if s is not garde:
                notes.append(f"{s['discipline']} du {jour} retirée : {regle['motif']} (une seule séance courte).")
        garde = dict(garde)
        canon = canoniser_discipline(garde["discipline"])
        renfo = canon == "renfo"
        duree = int(garde["duree_min"] or 0)
        raccourcie = duree > regle["max"]
        intense = not renfo and bool(_RE_SEANCE_INTENSE.search(sans_accents(
            f"{garde.get('intensite') or ''} {garde.get('cible_cardio_allure') or ''} {garde.get('consignes') or ''}"
        )))
        if raccourcie:
            ratio = regle["max"] / duree
            notes.append(
                f"{jour} — {garde['discipline']} ramenée de {_formater_duree_humaine(duree)} à "
                f"{_formater_duree_humaine(regle['max'])} ({regle['motif']})."
            )
            garde["duree_min"] = regle["max"]
            garde["distance_km"] = round(float(garde.get("distance_km") or 0.0) * ratio, 2)
            if garde["distance_km"] > 0:
                if canon == "natation":
                    metres = int(round(garde["distance_km"] * 10.0)) * 100
                    garde["distance_cible"] = f"{metres:,}".replace(",", " ") + " m"
                else:
                    garde["distance_cible"] = f"{garde['distance_km']:g} km"
            garde["volume"] = f"{_formater_duree_humaine(regle['max'])} (allégée)"
            garde["etapes_garmin"] = _mettre_a_l_echelle_etapes(garde.get("etapes_garmin") or [], ratio)
        elif intense:
            notes.append(f"{jour} — {garde['discipline']} rendue facile ({regle['motif']}).")
        motif = f"[{regle['motif'][0].upper()}{regle['motif'][1:]}]"
        if renfo:
            garde["intensite"] = "Léger — mobilité et gainage"
            garde["consignes"] = (
                f"{motif} Renforcement léger : mobilité et gainage, sans charge lourde. {garde.get('consignes') or ''}"
            ).strip()
        else:
            garde["intensite"] = regle["intensite"]
            garde["consignes"] = (
                f"{motif} {regle['consigne']}"
                if raccourcie or intense
                else f"{motif} {regle['consigne']} {garde.get('consignes') or ''}".strip()
            )
        if intense:
            cibles = (cibles_faciles or {}).get(regle.get("type") or "", {})
            garde["cible_cardio_allure"] = cibles.get(canon) or cibles.get("autre") or ""
            etape = {"type_etape": "corps", "description": regle["consigne"], "cible_type": "aucune",
                     "distance_m": None, "duree_sec": int(garde["duree_min"]) * 60}
            if canon == "natation" and float(garde.get("distance_km") or 0.0) > 0:
                etape.update(distance_m=int(round(float(garde["distance_km"]) * 10.0)) * 100, duree_sec=None)
            garde["etapes_garmin"] = [etape]
        resultat.append(garde)
    return resultat


def _est_seance_course(s: dict[str, Any]) -> bool:
    """Course du jour J (objectif intermédiaire ou compétition principale) : jamais adoucie ni raccourcie."""
    discipline = s.get("discipline")
    return discipline in DISCIPLINE_SEANCE_OBJECTIF.values() or canoniser_discipline(discipline) == "competition"


def _seance_dure(s: dict[str, Any]) -> bool:
    """Séance intense (seuil, VMA, Z4-Z5...) d'après son intensité et sa cible ; une course compte comme intense."""
    if _est_seance_course(s):
        return True
    if canoniser_discipline(s.get("discipline")) == "renfo":
        return False
    texte = sans_accents(f"{s.get('intensite') or ''} | {s.get('cible_cardio_allure') or ''}")
    return bool(_RE_SEANCE_DURE.search(_RE_NEGATION_INTENSITE.sub(" ", texte)))


def _raccourcir_seance(s: dict[str, Any], duree: int) -> None:
    """Ramène une séance normalisée à `duree` minutes (plus courte ou plus longue) : distance, volume affiché et
    étapes Garmin suivent."""
    ratio = duree / int(s["duree_min"])
    canon = canoniser_discipline(s["discipline"])
    s["duree_min"] = duree
    km = float(s.get("distance_km") or 0.0) * ratio
    if km > 0 and canon == "natation":
        metres = int(round(km * 10.0)) * 100
        s["distance_km"] = round(metres / 1000.0, 2)
        s["distance_cible"] = f"{metres:,}".replace(",", " ") + " m"
        s["volume"] = f"{s['distance_cible']} (~{duree} min)"
    elif km > 0 and canon in ("velo", "course", "brick"):
        s["distance_km"] = round(km, 1)
        s["distance_cible"] = f"{s['distance_km']:g} km"
        s["volume"] = (
            f"{s['distance_km']:g} km ({_formater_duree_humaine(duree)})"
            if canon == "course"
            else f"{_formater_duree_humaine(duree)} • {s['distance_cible']}"
        )
    else:
        s["distance_km"] = round(km, 2)
        s["volume"] = _formater_duree_humaine(duree)
    s["etapes_garmin"] = _mettre_a_l_echelle_etapes(s.get("etapes_garmin") or [], ratio)


def _rendre_seance_facile(s: dict[str, Any], etiquette: str, cible: str) -> None:
    """Séance intense ramenée en endurance facile, même durée : intensité, cible, consignes et étapes Garmin remplacées."""
    natation = canoniser_discipline(s["discipline"]) == "natation"
    consigne = (
        "Nage continue facile en endurance, avec éducatifs techniques, sans série rapide."
        if natation
        else "Endurance continue facile en Z2, sans bloc intense."
    )
    s["intensite"] = "Facile — endurance Z2"
    s["cible_cardio_allure"] = cible
    s["consignes"] = f"[{etiquette}] {consigne}"
    etape = {"type_etape": "corps", "description": consigne, "cible_type": "aucune",
             "distance_m": None, "duree_sec": int(s["duree_min"]) * 60}
    if natation and float(s.get("distance_km") or 0.0) > 0:
        etape.update(distance_m=int(round(float(s["distance_km"]) * 10.0)) * 100, duree_sec=None)
    s["etapes_garmin"] = [etape]


def _duree_max_allongee(s: dict[str, Any], enveloppe: dict[str, Any]) -> int:
    """
    Durée maximale d'une séance allongée : un quart de plus au plus (15 % pour la course à pied), sans dépasser les
    plafonds de sortie longue du profil qui ne sont pas en IA auto (`enveloppe["plafond_velo_min"]`,
    `enveloppe["plafond_course_km"]`).
    """
    duree = int(s["duree_min"] or 0)
    canon = canoniser_discipline(s["discipline"])
    maxi = int(duree * (1 + (PART_MAX_ALLONGEE_COURSE if canon == "course" else PART_MAX_ALLONGEE)))
    plafond_velo = int(enveloppe.get("plafond_velo_min") or 0)
    if canon in ("velo", "brick") and plafond_velo > 0:
        maxi = min(maxi, max(duree, plafond_velo))
    plafond_km = float(enveloppe.get("plafond_course_km") or 0.0)
    km = float(s.get("distance_km") or 0.0)
    if canon == "course" and plafond_km > 0 and km > 0:
        maxi = min(maxi, max(duree, int(duree * plafond_km / km)))
    return maxi


def _allonger_seances(candidates: list[dict[str, Any]], a_ajouter: int, enveloppe: dict[str, Any]) -> list[str]:
    """
    Ajoute environ `a_ajouter` minutes aux séances `candidates` (séances faciles d'endurance, la plus longue d'abord),
    au prorata de leur durée puis par tranches de 5 min, chacune dans sa durée maximale (_duree_max_allongee).
    Séances modifiées sur place (distance, volume affiché et étapes Garmin suivent) ; renvoie les allongements.
    """
    ajouts = {id(s): 0 for s in candidates}

    def marge(s: dict[str, Any]) -> int:
        return (_duree_max_allongee(s, enveloppe) - int(s["duree_min"]) - ajouts[id(s)]) // 5 * 5

    reste = a_ajouter
    ouvertes = [s for s in candidates if marge(s) >= 5]
    base = sum(int(s["duree_min"]) for s in ouvertes)
    if base > 0:
        for s in ouvertes:
            ajout = min(marge(s), int(a_ajouter * int(s["duree_min"]) / base) // 5 * 5)
            ajouts[id(s)] += ajout
            reste -= ajout
    progres = True
    while reste >= 5 and progres:
        progres = False
        for s in candidates:
            if reste >= 5 and marge(s) >= 5:
                ajouts[id(s)] += 5
                reste -= 5
                progres = True
    allongees = []
    for s in candidates:
        ajout = ajouts[id(s)]
        if ajout <= 0:
            continue
        duree = int(s["duree_min"])
        avant, apres = _formater_duree_humaine(duree), _formater_duree_humaine(duree + ajout)
        _raccourcir_seance(s, duree + ajout)
        s["consignes"] = (
            f"[Volume de la semaine] Séance allongée de {avant} à {apres} pour atteindre le volume prévu. "
            f"{s.get('consignes') or ''}"
        ).strip()
        allongees.append(f"{s['jour']} — {s['discipline']} de {avant} à {apres}")
    return allongees


def _sorties_longues(seances: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Plus longue séance de vélo (enchaînement compris) et de course à pied, si elle atteint le seuil de sortie longue."""
    longues: dict[str, dict[str, Any]] = {}
    for s in seances:
        canon = canoniser_discipline(s["discipline"])
        if canon not in DUREE_SORTIE_LONGUE_MIN or _est_seance_course(s):
            continue
        duree = int(s["duree_min"] or 0)
        cle = "course" if canon == "course" else "velo"
        if duree >= DUREE_SORTIE_LONGUE_MIN[canon] and (cle not in longues or duree > int(longues[cle]["duree_min"])):
            longues[cle] = s
    return longues


def _controler_charge_semaine(
    seances: list[dict[str, Any]],
    enveloppe: dict[str, Any],
    regles: set[str],
    jours_proteges: set[str],
    jours_bloques: set[str],
    fixes: dict[str, list[str]],
    cibles_faciles: dict[str, str],
    notes: list[str],
) -> None:
    """
    Contrôles de charge de la semaine (séances modifiées sur place, chaque correction notée). Séances intenses
    suivies : vélo et course à pied, enchaînements et courses compris ; la natation intense ne compte que pour la
    règle « natation et course à pied intenses le même jour » :
    - règles d'agencement cochées dans le profil : natation et course à pied intenses le même jour (natation adoucie),
      sorties longues vélo et course le même jour du week-end (l'une passe sur l'autre jour), séance intense la veille
      d'une sortie longue (adoucie) ;
    - jamais deux jours intenses de suite (le second est adouci, sauf jour de course : la veille l'est), au plus
      2 séances intenses par semaine dans les phases légères (base, reprise, assimilation, affûtage...), 3 dans les
      autres : les dernières de la semaine sont adoucies ;
    - volume d'endurance (natation, vélo, course, courses comprises, déjà réalisé compris) au plus 10 % au-dessus
      de `enveloppe["volume_min"]` : les séances d'endurance les plus longues sont raccourcies (jamais une course,
      une séance intense ou une séance de `jours_proteges`, d'un quart au plus et jamais sous 30 min) ; plus de 5 %
      en dessous avec `enveloppe["allonger_sous"]` (macro-planning et sa structure de saison), les séances faciles
      d'endurance sont allongées d'un quart au plus (15 % en course à pied), plafonds de sortie longue du profil
      respectés (mêmes exclusions) ;
      sinon, nettement en dessous, simple signalement si `enveloppe["signaler_sous"]`.
    Une séance adoucie garde sa durée. `jours_proteges` : veille / lendemain d'objectif (déjà faciles) et jours
    reconstruits autour de la compétition principale ; `jours_bloques` : jours où aucune séance n'est déplacée.
    """
    ordre = {j: i for i, j in enumerate(JOURS_SEMAINE_ORDRE)}
    courses = {id(s) for s in seances if _est_seance_course(s)}
    intenses = {id(s) for s in seances if s["jour"] not in jours_proteges and _seance_dure(s)}
    # Natation intense (course de natation comprise) suivie à part : hors plafond, jours consécutifs et veille de
    # sortie longue ; une course de natation reste une course dans `dures`
    nat_dures = {id(s) for s in seances if id(s) in intenses and canoniser_discipline(s["discipline"]) == "natation"}
    dures = intenses - (nat_dures - courses)

    def du_jour(jour: str) -> list[dict[str, Any]]:
        return [s for s in seances if s["jour"] == jour]

    def adoucir(s: dict[str, Any], etiquette: str, raison: str, suivies: set[int] | None = None) -> bool:
        suivies = dures if suivies is None else suivies
        if id(s) not in suivies or id(s) in courses:
            return False
        canon = canoniser_discipline(s["discipline"])
        _rendre_seance_facile(s, etiquette, cibles_faciles.get(canon) or cibles_faciles.get("autre", ""))
        suivies.discard(id(s))
        notes.append(f"{s['jour']} — {s['discipline']} rendue facile ({raison}).")
        return True

    if "pas_enchainement_nat_cap_intense" in regles:
        raison = "natation et course à pied intenses le même jour"
        etiquette = "Natation et course intenses le même jour"
        for jour in JOURS_SEMAINE_ORDRE:
            nat = [s for s in du_jour(jour) if id(s) in nat_dures]
            cap = [s for s in du_jour(jour) if id(s) in dures and canoniser_discipline(s["discipline"]) == "course"]
            if nat and cap and not any([adoucir(s, etiquette, raison, nat_dures) for s in nat]):
                for s in cap:
                    adoucir(s, etiquette, raison)

    if "separer_sorties_longues_weekend" in regles:
        longues = _sorties_longues(seances)
        velo, cap = longues.get("velo"), longues.get("course")
        if velo and cap and velo["jour"] == cap["jour"]:
            jour = cap["jour"]
            autre = {"Samedi": "Dimanche", "Dimanche": "Samedi"}.get(jour)
            a_deplacer = None
            if autre and autre not in jours_bloques:
                a_deplacer = next(
                    (s for s in (cap, velo) if jour not in fixes.get(canoniser_discipline(s["discipline"]), [])), None
                )
            if a_deplacer:
                notes.append(
                    f"{a_deplacer['discipline']} (sortie longue) déplacée du {jour} au {autre} : "
                    "sorties longues vélo et course à pied séparées sur le week-end."
                )
                a_deplacer["jour"] = autre
            else:
                notes.append(
                    f"Sorties longues vélo et course à pied toutes deux le {jour} : "
                    "aucun autre jour du week-end disponible pour les séparer."
                )

    if "pas_intense_veille_sortie_longue" in regles:
        for cle, longue in _sorties_longues(seances).items():
            if ordre[longue["jour"]] == 0:
                continue
            veille = JOURS_SEMAINE_ORDRE[ordre[longue["jour"]] - 1]
            libelle = "vélo" if cle == "velo" else "course à pied"
            for s in du_jour(veille):
                adoucir(s, "Veille de sortie longue", f"veille de la sortie longue {libelle} du {longue['jour']}")

    for idx in range(1, len(JOURS_SEMAINE_ORDRE)):
        jour, veille = JOURS_SEMAINE_ORDRE[idx], JOURS_SEMAINE_ORDRE[idx - 1]
        dures_jour = [s for s in du_jour(jour) if id(s) in dures]
        dures_veille = [s for s in du_jour(veille) if id(s) in dures]
        if not dures_jour or not dures_veille:
            continue
        if any(id(s) in courses for s in dures_jour):
            for s in dures_veille:
                adoucir(s, "Deux jours intenses de suite", f"deux jours intenses de suite : course le {jour}")
        else:
            for s in dures_jour:
                adoucir(s, "Deux jours intenses de suite", f"deux jours intenses de suite : déjà intense le {veille}")

    phase = str(enveloppe.get("phase") or "").strip()
    maxi = MAX_SEANCES_DURES["legere" if _RE_PHASE_LEGERE.search(sans_accents(phase)) else "construction"]
    restantes = sorted((s for s in seances if id(s) in dures), key=lambda s: ordre[s["jour"]])
    nb_courses = sum(1 for s in restantes if id(s) in courses)
    raison = f"au plus {maxi} séances intenses de vélo ou de course à pied par semaine" + (
        f" en phase « {phase} »" if phase else ""
    )
    for s in [s for s in restantes if id(s) not in courses][max(0, maxi - nb_courses):]:
        adoucir(s, "Séances intenses de la semaine", raison)

    prevu = int(enveloppe.get("volume_min") or 0)
    if prevu <= 0:
        return
    deja = max(0, int(enveloppe.get("deja_realise_min") or 0))
    source = enveloppe.get("source") or "volume prévu"

    def endurance(s: dict[str, Any]) -> bool:
        return canoniser_discipline(s["discipline"]) in DISCIPLINES_VOLUME_ENDURANCE

    total = deja + sum(int(s["duree_min"] or 0) for s in seances if endurance(s))
    detail = (
        f"Volume d'endurance de la semaine : {_formater_duree_humaine(total)}"
        + (f" dont {_formater_duree_humaine(deja)} déjà réalisées" if deja else "")
        + f" pour {_formater_duree_humaine(prevu)} prévues ({source})"
    )
    limite = int(prevu * (1 + TOLERANCE_VOLUME_SEMAINE))
    if total > limite:
        a_retirer = -(-(total - limite) // 5) * 5
        candidates = sorted(
            (
                s for s in seances
                if endurance(s) and id(s) not in courses and id(s) not in dures and id(s) not in nat_dures
                and s["jour"] not in jours_proteges and int(s["duree_min"] or 0) > DUREE_MIN_SEANCE_RACCOURCIE
            ),
            key=lambda s: (-int(s["duree_min"]), ordre[s["jour"]]),
        )
        raccourcies = []
        for s in candidates:
            if a_retirer <= 0:
                break
            duree = int(s["duree_min"])
            coupe = min(a_retirer, int(min(duree - DUREE_MIN_SEANCE_RACCOURCIE, duree * PART_MAX_RACCOURCIE)) // 5 * 5)
            if coupe <= 0:
                continue
            avant, apres = _formater_duree_humaine(duree), _formater_duree_humaine(duree - coupe)
            _raccourcir_seance(s, duree - coupe)
            s["consignes"] = (
                f"[Volume de la semaine] Séance raccourcie de {avant} à {apres} pour rester dans le volume prévu. "
                f"{s.get('consignes') or ''}"
            ).strip()
            raccourcies.append(f"{s['jour']} — {s['discipline']} de {avant} à {apres}")
            a_retirer -= coupe
        message = f"{detail}, au-delà des +10 % tolérés"
        if raccourcies:
            message += " — séance(s) raccourcie(s) : " + ", ".join(raccourcies)
        if a_retirer > 0:
            message += (
                f" — encore environ {_formater_duree_humaine(a_retirer)} de trop : les courses, les séances intenses "
                "et les séances courtes ne sont pas raccourcies"
            )
        notes.append(f"{message}.")
    elif enveloppe.get("allonger_sous") and total < prevu * (1 - ECART_ALLONGEMENT_VOLUME_BAS):
        candidates = sorted(
            (
                s for s in seances
                if endurance(s) and id(s) not in courses and id(s) not in dures and id(s) not in nat_dures
                and s["jour"] not in jours_proteges and int(s["duree_min"] or 0) > 0
            ),
            key=lambda s: (-int(s["duree_min"]), ordre[s["jour"]]),
        )
        allongees = _allonger_seances(candidates, prevu - total, enveloppe)
        apres = deja + sum(int(s["duree_min"] or 0) for s in seances if endurance(s))
        message = f"{detail}, plus de 5 % en dessous"
        if allongees:
            message += " — séance(s) allongée(s) : " + ", ".join(allongees)
        if apres < prevu * (1 - ECART_ALLONGEMENT_VOLUME_BAS):
            message += (
                f" — encore environ {_formater_duree_humaine(prevu - apres)} de moins : les courses, les séances "
                "intenses et les séances déjà allongées au maximum ne sont pas allongées davantage"
            )
        notes.append(f"{message}.")
    elif enveloppe.get("signaler_sous") and total < prevu * (1 - ECART_SIGNALEMENT_VOLUME_BAS):
        notes.append(f"{detail}, soit {round((1 - total / prevu) * 100)} % de moins.")


def formater_cadre_profil_unifie(
    profil_entrainement: dict[str, Any],
    profil_athlete: dict[str, Any] | None = None,
) -> str:
    """Construit le bloc de contraintes unifié injecté dans le Coach Macro ET le Coach Hebdomadaire."""
    p = profil_entrainement or {}
    plafond_z2 = (profil_athlete or {}).get("plafond_z2_bpm")
    flags = extraire_flags_profil(p)

    nom_profil = p.get("nom_profil") or "Profil actif"
    nom_comp = p.get("nom_competition") or "Objectif principal"
    format_epreuve = p.get("format_epreuve") or "Triathlon / Endurance"
    date_comp = (p.get("date_competition") or "").strip()
    obj_principal = p.get("objectif_principal") or "Progression aérobie régulière"
    obj_chrono = p.get("objectif_chrono") or "Non spécifié"

    echeance = p.get("echeance") or calculer_echeance_et_phase(date_comp)
    if echeance.get("valide"):
        ligne_echeance = (
            f"Date cible : {date_comp} (J-{echeance['jours_restants']} jours / {echeance['semaines_restantes']} semaines) "
            f"— Phase de périodisation : {echeance['phase_periodisation']}"
        )
    else:
        ligne_echeance = (
            f"Date cible : {date_comp or 'Non fixée'} — Phase : {echeance.get('phase_periodisation', 'Développement général')}"
        )

    vol_h = float(p.get("volume_hebdo_cible_h") or 10.5)
    vol_min = int(round(vol_h * 60))

    lignes_q = [_ligne_quota(flags, d) for d in QUOTAS_DISCIPLINES]

    ligne_sl_velo = (
        "     * Sortie longue vélo : CALIBRAGE PROGRESSIF IA AUTO"
        if flags["sl_velo_auto"]
        else f"     * Sortie longue vélo maximale (plafond strict) : {flags['max_velo_min']} min ({round(flags['max_velo_min'] / 60.0, 1)} h)"
    )
    ligne_sl_cap = (
        "     * Sortie longue course à pied : CALIBRAGE PROGRESSIF IA AUTO"
        if flags["sl_cap_auto"]
        else f"     * Sortie longue course à pied maximale (plafond strict) : {flags['max_cap_km']} km"
    )

    jours_fixes = p.get("jours_fixes") or {}
    lignes_jf = [
        f"     * {LIBELLES_DISCIPLINES_FIXES.get(k.lower(), k.capitalize())} : {', '.join(v)}"
        for k, v in jours_fixes.items()
        if v
    ]
    bloc_jf = "\n".join(lignes_jf) if lignes_jf else "     * Aucun jour fixe imposé."

    jours_repos = p.get("jours_repos") or []
    txt_repos = ", ".join(jours_repos) if jours_repos else "Aucun jour fixe (placer au moins 1 journée allégée ou off)"

    lignes_regles = []
    for r in p.get("regles_agencement") or []:
        txt_r = LIBELLES_REGLES_AGENCEMENT.get(r, r)
        if r == "z2_strict_endurance" and plafond_z2:
            txt_r = txt_r.replace("plafond_z2_bpm", f"{plafond_z2} BPM")
        lignes_regles.append(f"     * {txt_r}")
    bloc_regles = "\n".join(lignes_regles) if lignes_regles else "     * Alterner charge et récupération."

    cadre = f"""CADRE UNIFIÉ DU PROFIL D'ENTRAÎNEMENT ACTIF (« {nom_profil} ») :
1. COMPÉTITION & PÉRIODISATION :
   - Épreuve : {nom_comp} — Format : {format_epreuve}
   - {ligne_echeance}
   - Objectif principal : {obj_principal} | Chrono cible : {obj_chrono}

2. VOLUME HEBDOMADAIRE, QUOTAS & SORTIES LONGUES :
   - Volume cible de référence : {vol_h} h / semaine (~{vol_min} min), renfo compris : c'est le volume du pic de la préparation. Le macro-planning suit la structure de saison calculée par l'application (cycles de 3 semaines de charge + 1 semaine allégée à -30 %, hausse de +8 % au plus d'une semaine de charge à la suivante, affûtage avant la course) ; la charge reste modulée selon l'ACWR et la récupération.
   - Contrôles automatiques de l'application sur tes séances (plafonds de sécurité : en dessous, planifie librement la charge adaptée à l'athlète) : volume d'endurance (natation + vélo + course à pied) au plus 10 % au-dessus du volume prévu de la semaine (semaine du macro-planning, sinon volume cible) — au-delà, les séances d'endurance les plus longues sont raccourcies ; pour le macro-planning, une semaine à plus de 5 % sous son volume prévu est complétée en allongeant ses séances faciles d'endurance (d'un quart au plus chacune, 15 % en course à pied) ; au plus 2 séances intenses de vélo ou de course à pied (seuil, VMA, Z4-Z5) par semaine en base, reprise, assimilation ou affûtage, 3 dans les autres phases, et jamais deux jours intenses de suite — une séance en trop devient facile. La natation, le tempo (Z3) et l'allure Ironman ne comptent pas comme intenses.
   - Quotas hebdomadaires par discipline :
{chr(10).join(lignes_q)}
   - Plafonds des sorties longues :
{ligne_sl_velo}
{ligne_sl_cap}

3. CONTRAINTES D'AGENDA & RÈGLES D'AGENCEMENT (NON NÉGOCIABLES) :
   - Jours fixes imposés :
{bloc_jf}
   - Jours de repos obligatoires : {txt_repos}
   - Règles d'agencement :
{bloc_regles}
   - Enchaînements (Bricks) : ordre chronologique strict Natation -> Vélo ou Vélo -> Course à pied (JAMAIS Course à pied -> Vélo).

4. MATÉRIEL & CONSIGNES SPÉCIFIQUES :
   - Matériel : {(p.get('materiel_disponible') or '').strip() or 'Standard triathlon'}
   - Consignes : {(p.get('consignes_specifiques') or '').strip() or 'Aucune consigne particulière'}"""
    bloc_objectifs = formater_objectifs_intermediaires(p)
    return f"{cadre}\n\n{bloc_objectifs}" if bloc_objectifs else cadre


def construire_contexte_unifie_athlete(
    conn: sqlite3.Connection,
    profile_id: int | None = None,
    reference_date: str | None = None,
) -> dict[str, Any]:
    """
    Source unique de vérité analysée à la fois par le Coach Macro et le Coach Hebdomadaire.
    """
    ref_dt = (
        datetime.strptime(reference_date[:10], "%Y-%m-%d").date()
        if reference_date
        else datetime.now().date()
    )
    ref_iso = ref_dt.isoformat()

    if profile_id is not None:
        profil_ent = get_profil_entrainement_par_id(conn, profile_id)
        if not profil_ent:
            raise ValueError(f"Profil d'entraînement introuvable (id={profile_id}).")
    else:
        profil_ent = get_profil_entrainement_actif(conn)

    profil_physio = get_profil_athlete(conn)
    echeance = calculer_echeance_et_phase(profil_ent.get("date_competition"), ref_dt)
    flags = extraire_flags_profil(profil_ent)

    # 1. Analyses macro 8 semaines (ACWR exact + EF Z2 course/vélo)
    analyses_8s = get_analyses_macro_8_semaines(conn)

    # 2. Fenêtre récente 7 jours (séances détaillées + récupération nocturne), sans repli sur d'anciennes séances
    seances_7j, recup_7j = get_donnees_semaine_coach(conn, ref_iso)

    row_derniere = conn.execute(
        "SELECT substr(date_act, 1, 10), sport, duree_min FROM activites ORDER BY date_act DESC LIMIT 1"
    ).fetchone()
    derniere_seance = None
    if row_derniere and row_derniere[0]:
        try:
            jours_depuis = (ref_dt - date.fromisoformat(row_derniere[0])).days
        except ValueError:
            jours_depuis = None
        derniere_seance = {
            "date": row_derniere[0],
            "sport": row_derniere[1],
            "duree_min": row_derniere[2],
            "jours_depuis_derniere_seance": jours_depuis,
        }

    # Semaine à planifier (règle unique : lundi-vendredi = semaine en cours, samedi-dimanche = suivante)
    lundi_cible = lundi_semaine_cible(ref_dt)
    jours_passes = jours_ecoules_semaine(lundi_cible, ref_dt)
    realise_jours_passes: dict[str, int] = {}
    minutes_endurance_passees = 0.0
    if jours_passes:
        for sport_r, duree_r in conn.execute(
            "SELECT sport, duree_min FROM activites WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) < ?",
            (lundi_cible.isoformat(), ref_iso),
        ).fetchall():
            dc_r = canoniser_discipline(sport_r)
            if dc_r in QUOTAS_DISCIPLINES:
                realise_jours_passes[dc_r] = realise_jours_passes.get(dc_r, 0) + 1
            if dc_r in DISCIPLINES_VOLUME_ENDURANCE:
                minutes_endurance_passees += float(duree_r or 0.0)

    # 3. Synthèse glissante sur 28 jours
    cutoff_28d = (ref_dt - timedelta(days=28)).isoformat()
    cutoff_7d = (ref_dt - timedelta(days=7)).isoformat()
    rows_28d = conn.execute(
        """
        SELECT date_act, sport, distance_km, duree_min, bpm_moy,
               temps_z2_min, temps_z3_plus_min, decouplage_pct,
               puissance_moy, np_watts, training_load, tss
        FROM activites
        WHERE substr(date_act, 1, 10) >= ?
        ORDER BY date_act ASC
        """,
        (cutoff_28d,),
    ).fetchall()

    stats_28d: dict[str, dict[str, Any]] = {
        "natation": {"minutes": 0.0, "km": 0.0, "seances": 0},
        "velo": {"minutes": 0.0, "km": 0.0, "seances": 0, "bpm": [], "watts": [], "decouplage": []},
        "course": {"minutes": 0.0, "km": 0.0, "seances": 0, "bpm": [], "decouplage": []},
        "renfo": {"minutes": 0.0, "seances": 0},
    }
    total_z2_min = 0.0
    total_z3_min = 0.0

    for r in rows_28d:
        disc = canoniser_discipline(r[1])
        dist_km = float(r[2] or 0.0)
        duree_min = float(r[3] or 0.0)
        bpm_moy = int(r[4] or 0)
        total_z2_min += float(r[5] or 0.0)
        total_z3_min += float(r[6] or 0.0)
        decoup = r[7]
        pwr = int(r[9] or 0) if int(r[9] or 0) > 0 else int(r[8] or 0)

        if disc in stats_28d:
            stats_28d[disc]["minutes"] += duree_min
            stats_28d[disc]["seances"] += 1
            if "km" in stats_28d[disc]:
                stats_28d[disc]["km"] += dist_km
            if "bpm" in stats_28d[disc] and bpm_moy > 0:
                stats_28d[disc]["bpm"].append(bpm_moy)
            if "watts" in stats_28d[disc] and pwr > 0:
                stats_28d[disc]["watts"].append(pwr)
            if "decouplage" in stats_28d[disc] and decoup is not None and float(decoup) != 0.0:
                stats_28d[disc]["decouplage"].append(float(decoup))

    rows_physio_7d = conn.execute(
        """
        SELECT hrv_nuit, fc_repos, score_sommeil, training_readiness, body_battery
        FROM etat_physiologique
        WHERE date_jour >= ? AND date_jour <= ?
        ORDER BY date_jour DESC
        """,
        (cutoff_7d, ref_iso),
    ).fetchall()

    def _moy(vals: list[Any]) -> float | None:
        clean = [float(v) for v in vals if v is not None and float(v) > 0]
        return round(sum(clean) / len(clean), 1) if clean else None

    # FC de repos : une nuit est mesurée quand le même jour a une HRV ou un score de sommeil.
    # Sans nuit mesurée, Garmin relève la FC de repos en journée et la surestime : le coach doit le savoir.
    fc_repos_nuits_7d = [r[1] for r in rows_physio_7d if r[1] is not None and (r[0] is not None or r[2] is not None)]
    fc_repos_releves_7d = [r[1] for r in rows_physio_7d if r[1] is not None]
    fc_repos_reference = estimer_fc_repos_reference(conn, ref_iso)
    if fc_repos_nuits_7d:
        fc_repos_source = f"{len(fc_repos_nuits_7d)} nuit(s) mesurée(s) sur 7 jours"
    elif fc_repos_releves_7d:
        fc_repos_source = (
            "relevés de journée uniquement (montre non portée la nuit) : valeurs surestimées, "
            "ne pas en conclure une fatigue"
        )
    else:
        fc_repos_source = "aucun relevé sur 7 jours"

    par_sport_hebdo: dict[str, dict[str, Any]] = {}
    for k, v in stats_28d.items():
        item: dict[str, Any] = {
            "heures_hebdo_moy": round(v["minutes"] / 60.0 / 4.0, 2),
            "minutes_hebdo_moy": int(round(v["minutes"] / 4.0)),
            "seances_hebdo_moy": round(v["seances"] / 4.0, 1),
        }
        if "km" in v:
            item["km_hebdo_moy"] = round(v["km"] / 4.0, 1)
        if v.get("bpm"):
            item["fc_moy_bpm"] = round(sum(v["bpm"]) / len(v["bpm"]), 1)
        if v.get("watts"):
            item["puissance_moy_w"] = round(sum(v["watts"]) / len(v["watts"]), 1)
        if v.get("decouplage"):
            item["decouplage_moy_pct"] = round(sum(v["decouplage"]) / len(v["decouplage"]), 2)
        par_sport_hebdo[k] = item

    heures_hebdo_moy = round(sum(v["minutes"] for v in stats_28d.values()) / 60.0 / 4.0, 2)
    total_zone = total_z2_min + total_z3_min
    pct_z2 = round((total_z2_min / total_zone) * 100.0, 1) if total_zone > 0 else None
    acwr_obj = analyses_8s.get("acwr") or {}

    regles_traduites = [
        LIBELLES_REGLES_AGENCEMENT.get(r, r).replace("plafond_z2_bpm", f"{profil_physio['plafond_z2_bpm']} BPM")
        for r in (profil_ent.get("regles_agencement") or [])
    ]

    # 4. Contexte planning macro & historique hebdo
    planning_macro = get_contexte_macro_planning(conn, ref_iso)
    historique_hebdo = get_historique_plans_coach(conn, limit=3)

    semaine_macro = (planning_macro.get("semaine_a_planifier") or {}) if planning_macro.get("actif") else {}
    semaine_a_planifier = {
        "lundi": lundi_cible.isoformat(),
        "dimanche": (lundi_cible + timedelta(days=6)).isoformat(),
        "numero_semaine_iso": lundi_cible.isocalendar()[1],
        "semaine_macro": semaine_macro.get("semaine_code"),
        "dates_par_jour": {j: date_du_jour_semaine(lundi_cible, j) for j in JOURS_SEMAINE_ORDRE},
        "jours_deja_ecoules": jours_passes,
        "seances_deja_realisees_cette_semaine": realise_jours_passes,
    }
    if jours_passes:
        semaine_a_planifier["minutes_endurance_deja_realisees"] = int(round(minutes_endurance_passees))

    return {
        "date_du_jour": ref_iso,
        "semaine_a_planifier": semaine_a_planifier,
        "derniere_seance": derniere_seance,
        "profil_entrainement_actif": {
            "id": profil_ent["id"],
            "nom_profil": profil_ent["nom_profil"],
            "nom_competition": profil_ent["nom_competition"],
            "date_competition": profil_ent["date_competition"],
            "format_epreuve": profil_ent["format_epreuve"],
            "objectif_principal": profil_ent["objectif_principal"],
            "objectif_chrono": profil_ent["objectif_chrono"],
            "echeance": echeance,
            "volume_hebdo_cible_h": profil_ent["volume_hebdo_cible_h"],
            "quotas_hebdo": {
                "natation": "IA_AUTO" if flags["q_nat_auto"] else flags["nb_natation"],
                "velo": "IA_AUTO" if flags["q_velo_auto"] else flags["nb_velo"],
                "course": "IA_AUTO" if flags["q_cap_auto"] else flags["nb_course"],
                "renfo": "IA_AUTO" if flags["q_renfo_auto"] else flags["nb_renfo"],
                "natation_ia_auto": flags["q_nat_auto"],
                "velo_ia_auto": flags["q_velo_auto"],
                "course_ia_auto": flags["q_cap_auto"],
                "renfo_ia_auto": flags["q_renfo_auto"],
                "plafond_natation_brut": flags["nb_natation"],
            },
            "sorties_longues": {
                "velo_ia_auto": flags["sl_velo_auto"],
                "course_ia_auto": flags["sl_cap_auto"],
                "duree_max_sortie_longue_velo_min": "IA_AUTO" if flags["sl_velo_auto"] else flags["max_velo_min"],
                "distance_max_sortie_longue_cap_km": "IA_AUTO" if flags["sl_cap_auto"] else flags["max_cap_km"],
            },
            "duree_max_sortie_longue_velo_min": flags["max_velo_min"],
            "distance_max_sortie_longue_cap_km": flags["max_cap_km"],
            "jours_fixes": profil_ent["jours_fixes"],
            "jours_repos": profil_ent["jours_repos"],
            "regles_agencement": regles_traduites,
            "materiel_disponible": profil_ent["materiel_disponible"],
            "consignes_specifiques": profil_ent["consignes_specifiques"],
        },
        "seuils_physiologiques": {
            "poids_kg": profil_physio["poids_kg"],
            "ftp_velo_w": profil_physio["ftp_velo_w"],
            "allure_seuil_cap": profil_physio["allure_seuil_cap"],
            "css_natation": profil_physio["css_natation"],
            "plafond_z2_bpm": profil_physio["plafond_z2_bpm"],
            "z2_auto": profil_physio.get("z2_auto", False),
            "zones_calculees": profil_physio.get("zones_calculees", {}),
        },
        "historique_garmin_28j": {
            "nb_activites_28j": len(rows_28d),
            "heures_hebdo_moy": heures_hebdo_moy,
            "charge_chronique_hebdo_28j": acwr_obj.get("charge_chronique_hebdo_28j", 0.0),
            "charge_aigue_7j": acwr_obj.get("charge_aigue_7j", 0.0),
            "acwr": acwr_obj.get("acwr") if acwr_obj.get("disponible") else 1.0,
            "acwr_statut": acwr_obj.get("statut", ""),
            "pct_temps_zone_2": pct_z2,
            "ef_course_evolution_pct": analyses_8s.get("ef_course_evolution_pct"),
            "ef_velo_evolution_pct": analyses_8s.get("ef_velo_evolution_pct"),
            "par_sport_hebdo_moy": par_sport_hebdo,
            "recuperation_7j_moy": {
                "hrv_nuit_ms": _moy([r[0] for r in rows_physio_7d]),
                "fc_repos_bpm": _moy(fc_repos_nuits_7d or fc_repos_releves_7d),
                "fc_repos_source": fc_repos_source,
                "fc_repos_reference_bpm": fc_repos_reference["fc_repos_bpm"],
                "fc_repos_reference_methode": fc_repos_reference["methode"],
                "score_sommeil": _moy([r[2] for r in rows_physio_7d]),
                "training_readiness": _moy([r[3] for r in rows_physio_7d]),
                "body_battery": _moy([r[4] for r in rows_physio_7d]),
            },
        },
        "analyses_macro_8_semaines": analyses_8s,
        "seances_7_derniers_jours": seances_7j,
        "recuperation_7_derniers_jours": recup_7j,
        "planning_excel": planning_macro,
        "historique_plans_precedents": historique_hebdo,
    }


def _formater_duree_humaine(duree_min: int) -> str:
    if duree_min <= 0:
        return "0 min"
    h = duree_min // 60
    m = duree_min % 60
    if h > 0:
        return f"{h}h{m:02d}" if m > 0 else f"{h}h00"
    return f"{duree_min} min"


def _nombre_positif(val: Any) -> float | None:
    v = parse_float_tolerant(val, 0.0)
    return v if v > 0 else None


def _mettre_a_l_echelle_etapes(etapes: list[Any], ratio: float) -> list[Any]:
    """
    Réduit proportionnellement les durées et distances des étapes Garmin (blocs de répétition compris,
    récupérations exclues) pour que la séance envoyée sur la montre respecte le plafond appliqué.
    """
    resultat: list[Any] = []
    for et in etapes or []:
        if not isinstance(et, dict):
            continue
        copie = dict(et)
        cle_sous = next(
            (k for k in ("etapes", "sous_etapes") if isinstance(et.get(k), list) and et.get(k)),
            None,
        )
        if cle_sous:
            copie[cle_sous] = _mettre_a_l_echelle_etapes(et[cle_sous], ratio)
        elif sans_accents(et.get("type_etape")) not in ("repos", "recuperation", "rest", "recovery"):
            duree_sec = _nombre_positif(et.get("duree_sec"))
            if duree_sec:
                copie["duree_sec"] = max(5, int(round(duree_sec * ratio / 5.0)) * 5)
            distance_m = _nombre_positif(et.get("distance_m"))
            if distance_m:
                copie["distance_m"] = max(10, int(round(distance_m * ratio / 10.0)) * 10)
        resultat.append(copie)
    return resultat


def _jours_fixes_par_discipline(profil_entrainement: dict[str, Any]) -> dict[str, list[str]]:
    """Jours fixes du profil indexés par discipline canonique : {'natation': ['Lundi', 'Jeudi'], ...}."""
    resultat: dict[str, list[str]] = {}
    for cle, jours in (profil_entrainement.get("jours_fixes") or {}).items():
        dc = canoniser_discipline(str(cle))
        if dc not in QUOTAS_DISCIPLINES or not isinstance(jours, list):
            continue
        for j in jours:
            if index_jour_fr(str(j)) is None:
                continue
            jour = normaliser_jour_fr(str(j))
            if jour not in resultat.setdefault(dc, []):
                resultat[dc].append(jour)
    return resultat


def enveloppe_volume_semaine(
    profil_entrainement: dict[str, Any],
    planning_macro: dict[str, Any] | None,
    lundi_semaine: date,
    deja_realise_min: int = 0,
) -> dict[str, Any]:
    """
    Enveloppe des contrôles de charge du garde-fou : volume d'endurance prévu (natation + vélo + course, en min) et
    phase. Source : la semaine du macro-planning actif qui contient ce lundi, avec son volume d'origine figé à
    l'import (le coach hebdo réécrit volume_total_min à chaque génération) ; sinon le volume cible du profil, sans
    signalement d'un programme plus léger (le volume cible est celui du pic de la préparation).
    """
    macro = planning_macro or {}
    semaine = macro.get("semaine_a_planifier") if macro.get("actif") else None
    lundi_iso = lundi_semaine.isoformat()
    if semaine and str(semaine.get("date_debut") or "")[:10] <= lundi_iso <= str(semaine.get("date_fin") or "")[:10]:
        volume = parse_int_tolerant(semaine.get("volume_endurance_initial_min"), 0) or max(
            0, parse_int_tolerant(semaine.get("volume_total_min"), 0) - parse_int_tolerant(semaine.get("min_muscu"), 0)
        )
        if volume > 0:
            return {
                "volume_min": volume,
                "phase": str(semaine.get("phase") or ""),
                "source": f"semaine {semaine.get('semaine_code')} du macro-planning",
                "signaler_sous": True,
                "deja_realise_min": deja_realise_min,
            }
    echeance = calculer_echeance_et_phase((profil_entrainement or {}).get("date_competition"), lundi_semaine)
    return {
        "volume_min": int(round(parse_float_tolerant((profil_entrainement or {}).get("volume_hebdo_cible_h"), 0.0) * 60)),
        "phase": echeance.get("phase_periodisation", ""),
        "source": "volume cible du profil",
        "signaler_sous": False,
        "deja_realise_min": deja_realise_min,
    }


def normaliser_et_valider_seances_semaine(
    seances_brutes: list[dict[str, Any]],
    profil_entrainement: dict[str, Any],
    profil_athlete: dict[str, Any],
    lundi_semaine: date | None = None,
    completer_jours_repos: bool = True,
    jours_exclus: list[str] | None = None,
    quotas_consommes: dict[str, int] | None = None,
    journal: list[str] | None = None,
    disciplines_a_eviter: list[str] | None = None,
    motif_eviction: str = "discipline à éviter cette semaine",
    seances_habituelles: dict[str, float] | None = None,
    enveloppe: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Normalise et applique les garde-fous déterministes communs aux séances générées
    par le Coach Macro et par le Coach Hebdomadaire :
    - Jours déjà écoulés (génération en cours de semaine) : aucune séance n'y est conservée
    - Disciplines à éviter (ex. blessure déclarée) : aucune séance de ces disciplines n'est conservée,
      ni enchaînement vélo-course si le vélo ou la course est à éviter ; leurs quotas ne s'appliquent pas
      et les séances libérées peuvent être remplacées au-delà du quota fixe (non nul) d'une autre discipline
      (séances libérées = quota fixe restant, ou séances habituelles `seances_habituelles` si le quota est en IA auto)
    - Quotas fixes des 4 disciplines (natation, vélo, course, renfo ; 0 = aucune séance), en gardant
      en priorité les séances posées sur les jours fixes du profil (moins les séances déjà réalisées)
    - Objectifs intermédiaires du profil : course posée à sa date et comptée dans le quota de sa discipline ;
      jour J réservé à la course (niveaux 2-3, triathlon), veille plafonnée (niveaux 2-3), lendemain
      plafonné (niveau 2) ou au repos (niveau 3) ; aucun déplacement de séance vers ces jours
    - Jours fixes : une séance de la discipline posée ailleurs est ramenée sur un jour fixe resté vide
    - Jours de repos obligatoires : repositionnement en deux passes sur le jour disponible le moins chargé
    - Plafonnement visible des sorties longues non-auto (vélo en min, CAP en km) : volume, distance,
      consignes et étapes Garmin sont recalculés
    - Correction des bricks inversés (CAP -> Vélo interdit)
    - Unification des unités : natation en mètres, CAP en km, cible cardio/allure explicite
    - Charge de la semaine (`enveloppe` : volume d'endurance prévu en min, phase, minutes déjà réalisées, cf.
      enveloppe_volume_semaine) : règles d'agencement cochées, au plus 2 séances intenses (3 en construction /
      spécifique), jamais deux jours intenses de suite (séances en trop rendues faciles), volume d'endurance plafonné
      à +10 % (séances d'endurance les plus longues raccourcies) et, pour le macro-planning (`allonger_sous`), complété
      s'il manque plus de 5 % (séances faciles allongées), sauf la semaine de la course d'un objectif intermédiaire de
      niveau 2 ou 3 ; sans enveloppe : phase du profil, volume non contrôlé
    - Verrouillage Jour J / J-1 / J+1 si la compétition tombe dans la semaine
    - Conservation de plusieurs séances distinctes sur un même jour (pas de fusion destructive)
    Chaque correction est décrite dans `journal` (si fourni) afin d'être affichée à l'athlète.
    """
    profil_entrainement = profil_entrainement or {}
    flags = extraire_flags_profil(profil_entrainement)
    jours_repos = {
        normaliser_jour_fr(str(j))
        for j in (profil_entrainement.get("jours_repos") or [])
        if index_jour_fr(str(j)) is not None
    }
    exclus = {normaliser_jour_fr(str(j)) for j in (jours_exclus or []) if index_jour_fr(str(j)) is not None}
    jours_disponibles = [j for j in JOURS_SEMAINE_ORDRE if j not in jours_repos and j not in exclus]
    fixes = _jours_fixes_par_discipline(profil_entrainement)
    consommes = {k: max(0, parse_int_tolerant(v, 0)) for k, v in (quotas_consommes or {}).items()}
    a_eviter = {canoniser_discipline(str(d)) for d in (disciplines_a_eviter or [])} & set(QUOTAS_DISCIPLINES)
    retirees_eviter: dict[str, int] = {}
    notes: list[str] = journal if journal is not None else []

    # Objectifs intermédiaires (courses pendant la prépa) dont le jour J, la veille ou le lendemain tombe dans la semaine
    objectifs = _objectifs_intermediaires_semaine(
        profil_entrainement, lundi_semaine, a_eviter, exclus, notes, motif_eviction
    )
    objectifs_jour: dict[str, list[dict[str, Any]]] = {}
    courses_par_disc: dict[str, int] = {}
    jours_course_par_disc: dict[str, set[str]] = {}
    bloques: set[str] = set()  # aucune autre séance : jour J exclusif, lendemain d'un niveau 3
    regles_encadrement: dict[str, dict[str, Any]] = {}  # veille / lendemain : une séance courte au plus
    for o in objectifs:
        if o["jour"] and o["jour"] not in exclus:
            objectifs_jour.setdefault(o["jour"], []).append(o)
            if o["sport_canon"]:
                courses_par_disc[o["sport_canon"]] = courses_par_disc.get(o["sport_canon"], 0) + 1
                jours_course_par_disc.setdefault(o["sport_canon"], set()).add(o["jour"])
            if o["exclusif"]:
                bloques.add(o["jour"])
        encadrements = []
        if o["veille"] and o["niveau"] >= 2:
            encadrements.append(("veille", o["veille"], 45 if o["niveau"] == 2 else 30,
                                 f"veille de l'objectif « {o['nom']} »",
                                 "Facile (Z1-Z2) + quelques accélérations courtes",
                                 "Séance courte et facile, sans intensité, quelques accélérations courtes au plus."))
        if o["lendemain"] and o["niveau"] >= 2:
            encadrements.append(("lendemain", o["lendemain"], 60 if o["niveau"] == 2 else 0,
                                 f"lendemain de l'objectif « {o['nom']} »",
                                 "Récupération (Z1)", "Récupération active, très facile."))
        for type_r, jour_r, duree_max, motif, intensite, consigne in encadrements:
            if jour_r in exclus or (jour_r in regles_encadrement and regles_encadrement[jour_r]["max"] <= duree_max):
                continue
            regles_encadrement[jour_r] = {"type": type_r, "max": duree_max, "motif": motif, "sport": o["sport_canon"],
                                          "intensite": intensite, "consigne": consigne}
            if duree_max <= 0:
                bloques.add(jour_r)

    plafond_z2 = int((profil_athlete or {}).get("plafond_z2_bpm") or 149)
    zones = (profil_athlete or {}).get("zones_calculees") or {}
    z_nat = (zones.get("zones_natation_css") or {}).get("Z2_endurance_aerobie", "")
    z_velo = (zones.get("zones_velo_watts") or {}).get("Z2_endurance", "")
    z_cap = (zones.get("zones_course_allure") or {}).get("Z2_endurance_fondamentale", "")

    # 1. Lecture tolérante des séances brutes (repos, durées nulles et jours déjà écoulés écartés)
    seances: list[dict[str, Any]] = []
    for raw in seances_brutes or []:
        if not isinstance(raw, dict):
            continue
        jour = normaliser_jour_fr(str(raw.get("jour") or "Lundi"))
        disc_raw = str(raw.get("discipline") or "Repos").strip() or "Repos"
        disc_canon = canoniser_discipline(disc_raw)
        duree_min = parse_duree_min_tolerante(raw.get("duree_min"), 0)

        if disc_canon == "repos" or duree_min <= 0:
            continue
        if jour in exclus:
            notes.append(f"{disc_raw} du {jour} retirée : ce jour est déjà passé.")
            continue
        if disc_canon in a_eviter or (disc_canon == "brick" and a_eviter & {"velo", "course"}):
            notes.append(f"{disc_raw} du {jour} retirée : {motif_eviction}.")
            retirees_eviter[disc_canon] = retirees_eviter.get(disc_canon, 0) + 1
            continue
        if jour in objectifs_jour:
            texte_seance = sans_accents(f"{disc_raw} {raw.get('consignes') or raw.get('contenu') or ''}")
            course = next(
                (
                    o
                    for o in objectifs_jour[jour]
                    if o["base"] is None
                    and disc_canon in o["canons_base"]
                    and (
                        disc_canon in ("competition", "autre")
                        or any(k in texte_seance for k in ("objectif", "compet", sans_accents(o["nom"])))
                    )
                ),
                None,
            )
            if course:
                course["base"] = raw  # séance de course proposée par le coach : fusionnée dans la séance objectif
                continue
            bloquant = next(
                (o for o in objectifs_jour[jour] if o["exclusif"] or disc_canon in o["canons_conflit"]), None
            )
            if bloquant:
                notes.append(f"{disc_raw} du {jour} retirée : jour de l'objectif « {bloquant['nom']} ».")
                continue

        seances.append({
            "jour": jour,
            "discipline": disc_raw,
            "disc_canon": disc_canon,
            "duree_min": duree_min,
            "distance_km": max(0.0, parse_float_tolerant(raw.get("distance_km"), 0.0)),
            "volume": str(raw.get("volume") or "").strip(),
            "intensite": str(raw.get("intensite") or "").strip(),
            "cible_cardio_allure": str(raw.get("cible_cardio_allure") or "").strip(),
            "consignes": str(raw.get("consignes") or raw.get("contenu") or "").strip(),
            "nutrition": str(raw.get("nutrition") or raw.get("nutrition_consigne") or "").strip(),
            "justification_ecart_excel": str(raw.get("justification_ecart_excel") or "").strip(),
            "etapes_garmin": raw.get("etapes_garmin") if isinstance(raw.get("etapes_garmin"), list) else [],
        })

    # 2. Quotas fixes des 4 disciplines (0 = aucune séance) : on garde d'abord les séances posées
    #    sur un jour fixe de la discipline, puis celles hors jour de repos, dans l'ordre proposé.
    #    Les séances libérées par une discipline à éviter peuvent être remplacées au-delà du quota d'une autre
    #    discipline (jamais si ce quota est 0). Séances libérées = quota fixe restant ou, en IA auto, séances
    #    hebdomadaires habituelles restantes (au moins les séances de la discipline retirées ci-dessus).
    remplacements = 0
    for d in a_eviter:
        cle_auto, cle_nb, _ = QUOTAS_DISCIPLINES[d]
        if flags[cle_auto]:
            prevues = int(max(0.0, parse_float_tolerant((seances_habituelles or {}).get(d), 0.0)) + 0.5)
        else:
            prevues = flags[cle_nb]
        remplacements += max(prevues - consommes.get(d, 0), retirees_eviter.get(d, 0), 0)
    noms_eviter = ", ".join(lib for d, (_, _, lib) in QUOTAS_DISCIPLINES.items() if d in a_eviter)
    for dc, (cle_auto, cle_nb, libelle) in QUOTAS_DISCIPLINES.items():
        if flags[cle_auto] or dc in a_eviter:
            continue
        deja_faites = consommes.get(dc, 0)
        en_course = courses_par_disc.get(dc, 0)
        quota = max(0, flags[cle_nb] - deja_faites - en_course)
        items = [s for s in seances if s["disc_canon"] == dc]
        detail = (
            f"quota fixe de {flags[cle_nb]}"
            + (f" dont {deja_faites} déjà réalisée(s)" if deja_faites else "")
            + (f" dont {en_course} course(s) objectif" if en_course else "")
        )
        if len(items) < quota:
            notes.append(f"{libelle} : {len(items)} séance(s) au programme pour un {detail}.")
            continue
        if len(items) == quota:
            continue
        if remplacements and flags[cle_nb] > 0:
            en_plus = min(len(items) - quota, remplacements)
            remplacements -= en_plus
            quota += en_plus
            notes.append(
                f"{libelle} : {en_plus} séance(s) gardée(s) au-delà du {detail}, en remplacement de : "
                f"{noms_eviter} ({motif_eviction})."
            )
            detail += f" + {en_plus} remplacement(s)"
            if len(items) == quota:
                continue
        jf = set(fixes.get(dc, []))
        rang = {id(s): i for i, s in enumerate(seances)}
        tries = sorted(
            items,
            key=lambda s, jf=jf: (
                0 if (s["jour"] in jf and s["jour"] not in jours_repos) else (1 if s["jour"] not in jours_repos else 2),
                rang[id(s)],
            ),
        )
        gardees = {id(s) for s in tries[:quota]}
        retirees = [s for s in items if id(s) not in gardees]
        seances = [s for s in seances if s["disc_canon"] != dc or id(s) in gardees]
        notes.append(
            f"{libelle} : {len(items)} séance(s) proposée(s) pour un {detail} — "
            f"retirée(s) : {', '.join(s['jour'] for s in retirees)}."
        )

    # 3. Jours fixes : une séance de la discipline posée hors de ses jours fixes est ramenée
    #    sur un jour fixe resté sans cette discipline (priorité aux séances posées sur un jour de repos).
    for dc, jours_f in fixes.items():
        for j_fixe in jours_f:
            if j_fixe in jours_repos or j_fixe in exclus:
                continue
            if j_fixe in bloques or j_fixe in regles_encadrement or j_fixe in jours_course_par_disc.get(dc, set()):
                continue
            if any(s["disc_canon"] == dc and s["jour"] == j_fixe for s in seances):
                continue
            candidates = [s for s in seances if s["disc_canon"] == dc and s["jour"] not in jours_f]
            if not candidates:
                continue
            candidates.sort(key=lambda s: 0 if s["jour"] in jours_repos else 1)
            s = candidates[0]
            notes.append(f"{s['discipline']} déplacée du {s['jour']} au {j_fixe} (jour fixe du profil).")
            s["jour"] = j_fixe

    # 4. Jours de repos obligatoires : repositionnement en deux passes (la charge de chaque jour
    #    est entièrement connue avant le moindre déplacement).
    a_deplacer = [s for s in seances if s["jour"] in jours_repos]
    if a_deplacer:
        charge = {j: 0 for j in JOURS_SEMAINE_ORDRE}
        disciplines_jour: dict[str, set[str]] = {j: set() for j in JOURS_SEMAINE_ORDRE}
        for s in seances:
            if s["jour"] not in jours_repos:
                charge[s["jour"]] += 1
                disciplines_jour[s["jour"]].add(s["disc_canon"])
        for s in a_deplacer:
            cibles = [j for j in jours_disponibles if j not in bloques]
            if not cibles:
                notes.append(f"{s['discipline']} du {s['jour']} retirée : aucun jour d'entraînement disponible.")
                seances = [x for x in seances if x is not s]
                continue
            jf = fixes.get(s["disc_canon"], [])
            cible = min(
                cibles,
                key=lambda j, s=s, jf=jf: (
                    j in regles_encadrement or j in jours_course_par_disc.get(s["disc_canon"], set()),
                    s["disc_canon"] in disciplines_jour[j],
                    charge[j],
                    0 if j in jf else 1,
                    JOURS_SEMAINE_ORDRE.index(j),
                ),
            )
            notes.append(f"{s['discipline']} déplacée du {s['jour']} (jour de repos obligatoire) au {cible}.")
            s["jour"] = cible
            charge[cible] += 1
            disciplines_jour[cible].add(s["disc_canon"])

    # 5. Plafonds des sorties longues (visibles dans le volume, les consignes et la montre) + unités
    resultat_final: list[dict[str, Any]] = []

    for s in seances:
        dc = s["disc_canon"]
        duree = s["duree_min"]
        dist_km = s["distance_km"]
        disc_label = s["discipline"]
        volume_brut = s["volume"]
        consignes = s["consignes"]
        etapes = s["etapes_garmin"]

        if dc == "natation":
            if dist_km <= 0:
                m_match = re.search(r"(\d[\d\s]*)\s*m\b", volume_brut.lower())
                if m_match:
                    dist_m = int(m_match.group(1).replace(" ", ""))
                else:
                    dist_m = int(round((duree * 42) / 100.0) * 100)
                dist_km = round(dist_m / 1000.0, 2)
            else:
                # Si Gemini a renvoyé 2200 au lieu de 2.2
                if dist_km > 25:
                    dist_m = int(round(dist_km))
                    dist_km = round(dist_m / 1000.0, 2)
                else:
                    dist_m = int(round(dist_km * 1000))

            dist_cible = f"{dist_m:,}".replace(",", " ") + " m"
            volume_txt = volume_brut or f"{dist_cible} (~{duree} min)"
            cible_txt = s["cible_cardio_allure"] or z_nat or "Z2 Technique"

        elif dc == "velo":
            if not flags["sl_velo_auto"] and flags["max_velo_min"] > 0 and duree > flags["max_velo_min"]:
                ratio = flags["max_velo_min"] / duree
                note = (
                    f"Sortie vélo ramenée de {_formater_duree_humaine(duree)} à "
                    f"{_formater_duree_humaine(flags['max_velo_min'])} (plafond du profil)."
                )
                duree = flags["max_velo_min"]
                if dist_km > 0:
                    dist_km = round(dist_km * ratio, 1)
                volume_brut = ""
                consignes = f"[Plafond profil] {note} {consignes}".strip()
                etapes = _mettre_a_l_echelle_etapes(etapes, ratio)
                notes.append(f"{s['jour']} — {note}")
            if dist_km <= 0:
                dist_km = round((duree / 60.0) * 27.5, 1)
            dist_cible = f"{dist_km:g} km"
            volume_txt = volume_brut or f"{_formater_duree_humaine(duree)} • {dist_cible}"
            cible_txt = s["cible_cardio_allure"] or f"Z2 ≤ {plafond_z2} BPM • {z_velo}".strip(" •")

        elif dc == "course":
            if dist_km <= 0:
                km_match = re.search(r"(\d+(?:[.,]\d+)?)\s*km", volume_brut.lower())
                if km_match:
                    dist_km = float(km_match.group(1).replace(",", "."))
                else:
                    dist_km = round(max(4.0, duree / 5.7), 1)
            if not flags["sl_cap_auto"] and flags["max_cap_km"] > 0 and dist_km > flags["max_cap_km"]:
                ratio = flags["max_cap_km"] / dist_km
                nouvelle_dist = round(flags["max_cap_km"], 1)
                note = f"Sortie course ramenée de {dist_km:g} km à {nouvelle_dist:g} km (plafond du profil)."
                dist_km = nouvelle_dist
                duree = max(1, int(round(duree * ratio)))
                consignes = f"[Plafond profil] {note} {consignes}".strip()
                etapes = _mettre_a_l_echelle_etapes(etapes, ratio)
                notes.append(f"{s['jour']} — {note}")
            dist_cible = f"{dist_km:g} km"
            volume_txt = f"{dist_km:g} km ({_formater_duree_humaine(duree)})"
            cible_txt = s["cible_cardio_allure"] or f"Z2 ≤ {plafond_z2} BPM • {z_cap}".strip(" •")

        elif dc == "brick":
            # Corriger tout enchaînement inversé Course -> Vélo
            if re.search(r"(course|cap|run).*(velo|vélo|cycl)", _sans_accents(f"{disc_label} {consignes}")):
                disc_label = "Brick (Vélo -> Course à pied)"
            if dist_km <= 0:
                dist_km = round((duree * 0.72 / 60.0) * 28.0 + (duree * 0.28 / 5.5), 1)
            dist_cible = f"{dist_km:g} km"
            volume_txt = volume_brut or f"{_formater_duree_humaine(duree)} • {dist_cible}"
            cible_txt = s["cible_cardio_allure"] or f"Z2/Z3 • ≤ {plafond_z2} BPM"

        elif dc == "renfo":
            dist_km = 0.0
            dist_cible = "-"
            volume_txt = volume_brut or f"{duree} min"
            cible_txt = s["cible_cardio_allure"] or "Prévention & Gainage"

        else:
            dist_cible = f"{dist_km:g} km" if dist_km > 0 else "-"
            volume_txt = volume_brut or _formater_duree_humaine(duree)
            cible_txt = s["cible_cardio_allure"] or f"≤ {plafond_z2} BPM"

        resultat_final.append({
            "jour": s["jour"],
            "discipline": disc_label,
            "duree_min": duree,
            "distance_km": round(dist_km, 2),
            "distance_cible": dist_cible,
            "volume": volume_txt,
            "intensite": s["intensite"] or f"Z2 ≤ {plafond_z2} BPM",
            "cible_cardio_allure": cible_txt,
            "consignes": consignes,
            "nutrition": s["nutrition"] or "Hydratation + électrolytes adaptés à la durée.",
            "justification_ecart_excel": s["justification_ecart_excel"],
            "etapes_garmin": etapes,
        })

    # 5b. Objectifs intermédiaires : veille et lendemain encadrés selon le niveau, course posée le jour J
    #     (les cibles faciles Z2 servent aussi en 5c aux séances intenses en trop)
    z1 = {
        cle: (zones.get(groupe) or {}).get(sous_cle, "")
        for cle, groupe, sous_cle in (
            ("cardio", "zones_cardio_bpm", "Z1_recuperation"),
            ("velo", "zones_velo_watts", "Z1_recuperation"),
            ("course", "zones_course_allure", "Z1_recuperation"),
            ("natation", "zones_natation_css", "Z1_technique_echauffement"),
        )
    }
    bpm_z1 = z1["cardio"] or f"< {max(90, plafond_z2 - 19)} BPM"
    cibles_faciles = {
        "veille": {
            "velo": f"Z2 ≤ {plafond_z2} BPM • {z_velo}".strip(" •"),
            "course": f"Z2 ≤ {plafond_z2} BPM • {z_cap}".strip(" •"),
            "natation": z_nat or "Z2 Technique",
            "autre": f"Z1-Z2 ≤ {plafond_z2} BPM",
        },
        "lendemain": {
            "velo": f"Z1 {bpm_z1} • {z1['velo']}".strip(" •"),
            "course": f"Z1 {bpm_z1} • {z1['course']}".strip(" •"),
            "natation": z1["natation"] or "Z1 Technique",
            "autre": f"Z1 {bpm_z1}",
        },
    }
    if regles_encadrement:
        resultat_final = _encadrer_veille_lendemain(resultat_final, regles_encadrement, notes, cibles_faciles)
    for jour_obj, liste_obj in objectifs_jour.items():
        restantes = []
        for s in resultat_final:
            if s["jour"] == jour_obj:
                canon_s = canoniser_discipline(s["discipline"])
                bloquant = next((o for o in liste_obj if o["exclusif"] or canon_s in o["canons_conflit"]), None)
                if bloquant:
                    notes.append(f"{s['discipline']} du {jour_obj} retirée : jour de l'objectif « {bloquant['nom']} ».")
                    continue
            restantes.append(s)
        resultat_final = restantes
    for jour_obj in JOURS_SEMAINE_ORDRE:
        for o in objectifs_jour.get(jour_obj, []):
            resultat_final.append(_seance_objectif_intermediaire(o, profil_athlete or {}))

    # 5c. Charge de la semaine : règles d'agencement cochées, séances intenses (nombre, jours consécutifs) et volume
    #     d'endurance. Semaine de la compétition principale : J-1, J et J+1 (reconstruits en 6) restent hors contrôle
    #     et le volume, régi par l'affûtage, n'est pas plafonné.
    jours_verrouilles: set[str] = set()
    date_principale = (profil_entrainement.get("date_competition") or "").strip()[:10]
    if lundi_semaine and date_principale:
        try:
            ecart_comp = (date.fromisoformat(date_principale) - lundi_semaine).days
        except ValueError:
            ecart_comp = -1
        if 0 <= ecart_comp <= 6:
            jours_verrouilles = {
                JOURS_SEMAINE_ORDRE[i] for i in (ecart_comp - 1, ecart_comp, ecart_comp + 1) if 0 <= i <= 6
            }
    env = dict(enveloppe or {})
    if any(o["niveau"] >= 2 for liste in objectifs_jour.values() for o in liste):
        # Course d'un objectif intermédiaire avec affûtage (niveaux 2-3) cette semaine : volume réduit voulu
        env["allonger_sous"] = False
    if env.get("allonger_sous"):
        env.setdefault("plafond_velo_min", 0 if flags["sl_velo_auto"] else flags["max_velo_min"])
        env.setdefault("plafond_course_km", 0.0 if flags["sl_cap_auto"] else flags["max_cap_km"])
    if not env.get("phase"):
        env["phase"] = calculer_echeance_et_phase(date_principale or None, lundi_semaine).get("phase_periodisation", "")
    if jours_verrouilles:
        env["volume_min"] = 0
    _controler_charge_semaine(
        resultat_final,
        env,
        set(profil_entrainement.get("regles_agencement") or []),
        jours_proteges=set(regles_encadrement) | jours_verrouilles,
        jours_bloques=jours_repos | exclus | bloques | set(regles_encadrement) | set(objectifs_jour) | jours_verrouilles,
        fixes=fixes,
        cibles_faciles=cibles_faciles["veille"],
        notes=notes,
    )

    # 6. Verrouillage déterministe du Jour J (Compétition), J-1 et J+1 si applicable
    date_comp_str = (profil_entrainement.get("date_competition") or "").strip()[:10]
    if lundi_semaine and date_comp_str:
        try:
            d_comp = date.fromisoformat(date_comp_str)
            d_fin_sem = lundi_semaine + timedelta(days=6)
            if lundi_semaine <= d_comp <= d_fin_sem:
                idx_comp = (d_comp - lundi_semaine).days
                jour_comp = JOURS_SEMAINE_ORDRE[idx_comp]
                jour_veille = JOURS_SEMAINE_ORDRE[idx_comp - 1] if idx_comp > 0 else None
                jour_lendemain = JOURS_SEMAINE_ORDRE[idx_comp + 1] if idx_comp < 6 else None

                fmt_epreuve = profil_entrainement.get("format_epreuve") or "Triathlon"
                nom_comp = profil_entrainement.get("nom_competition") or fmt_epreuve
                obj_chrono = profil_entrainement.get("objectif_chrono") or "Gestion régulière"
                est_full_im = (
                    "ironman" in _sans_accents(fmt_epreuve)
                    and "half" not in _sans_accents(fmt_epreuve)
                    and "70.3" not in _sans_accents(fmt_epreuve)
                )
                duree_j = 660 if est_full_im else 300
                dist_j = 226.0 if est_full_im else 113.0

                filtres_comp = [
                    x
                    for x in resultat_final
                    if x["jour"] not in {jour_comp, jour_veille, jour_lendemain}
                ]
                if jour_veille and "velo" in a_eviter:
                    notes.append(f"Déblocage vélo du {jour_veille} (veille de course) non ajouté : {motif_eviction}.")
                elif jour_veille:
                    filtres_comp.append({
                        "jour": jour_veille,
                        "discipline": "Vélo",
                        "duree_min": 25,
                        "distance_km": 10.0,
                        "distance_cible": "10 km",
                        "volume": "25 min (déblocage)",
                        "intensite": "Réveil musculaire J-1",
                        "cible_cardio_allure": "Z1/Z2 souple + 3x15s vélocité",
                        "consignes": "Déblocage léger 20-25 min avec 3 accélérations courtes de 15 s puis repos complet.",
                        "nutrition": "Hydratation régulière + charge glucidique légère.",
                        "justification_ecart_excel": "Verrouillage protocolaire J-1 avant compétition.",
                        "etapes_garmin": [],
                    })
                filtres_comp.append({
                    "jour": jour_comp,
                    "discipline": f"Compétition ({fmt_epreuve})",
                    "duree_min": duree_j,
                    "distance_km": dist_j,
                    "distance_cible": fmt_epreuve,
                    "volume": fmt_epreuve,
                    "intensite": "Allure Compétition",
                    "cible_cardio_allure": obj_chrono,
                    "consignes": f"JOUR J — {nom_comp} ({fmt_epreuve}). Objectif : {obj_chrono}.",
                    "nutrition": "Protocole course : 70-90 g glucides/h + 600-800 mg sodium/h + 600-750 ml/h.",
                    "justification_ecart_excel": "Jour J de la compétition cible.",
                    "etapes_garmin": [],
                })
                if jour_lendemain:
                    filtres_comp.append({
                        "jour": jour_lendemain,
                        "discipline": "Repos",
                        "duree_min": 0,
                        "distance_km": 0.0,
                        "distance_cible": "-",
                        "volume": "Repos",
                        "intensite": "Récupération post-compétition",
                        "cible_cardio_allure": "-",
                        "consignes": "Récupération complète post-course : sommeil, marche douce et réhydratation.",
                        "nutrition": "Réhydratation progressive + protéines et glucides.",
                        "justification_ecart_excel": "Récupération obligatoire J+1.",
                        "etapes_garmin": [],
                    })
                resultat_final = [x for x in filtres_comp if x["jour"] not in exclus]
        except ValueError:
            pass

    # 7. Ordonner Lundi -> Dimanche et hydrater les jours de repos manquants (hors jours déjà écoulés)
    par_jour: dict[str, list[dict[str, Any]]] = {j: [] for j in JOURS_SEMAINE_ORDRE}
    for s in resultat_final:
        par_jour[s["jour"]].append(s)

    ordonne: list[dict[str, Any]] = []
    for j in JOURS_SEMAINE_ORDRE:
        if par_jour[j]:
            ordonne.extend(par_jour[j])
        elif completer_jours_repos and j not in exclus:
            ordonne.append({
                "jour": j,
                "discipline": "Repos",
                "duree_min": 0,
                "distance_km": 0.0,
                "distance_cible": "-",
                "volume": "Repos",
                "intensite": "Repos complet",
                "cible_cardio_allure": "-",
                "consignes": "Récupération et assimilation.",
                "nutrition": "Hydratation standard.",
                "justification_ecart_excel": "Journée de récupération programmée.",
                "etapes_garmin": [],
            })

    return ordonne


def synchroniser_plan_hebdo_vers_macro(
    conn: sqlite3.Connection,
    plan_obj: dict[str, Any],
    date_ref: date | None = None,
    lundi_semaine: date | None = None,
    jours_exclus: list[str] | None = None,
) -> dict[str, Any] | None:
    """
    Synchronise le programme hebdomadaire généré par le Coach Hebdo avec la semaine
    correspondante du Macro-Planning en base SQLite (planning_macro_seances & planning_macro_hebdo) :
    - la semaine visée est celle du plan (`semaine_cible`), sinon la règle commune lundi_semaine_cible ;
    - chaque séance est datée à partir du lundi de cette semaine ;
    - les séances déjà marquées 'Fait' (RPE, notes, activité liée) sont conservées ;
    - les jours déjà écoulés (génération en cours de semaine) ne sont pas modifiés.
    """
    cible = plan_obj.get("semaine_cible") or {}
    if lundi_semaine is None and cible.get("lundi"):
        try:
            lundi_semaine = date.fromisoformat(str(cible["lundi"])[:10])
        except ValueError:
            lundi_semaine = None
    lundi_cible = lundi_semaine or lundi_semaine_cible(date_ref)
    if jours_exclus is None:
        jours_exclus = [str(j) for j in (cible.get("jours_exclus") or [])]
    lundi_iso = lundi_cible.isoformat()
    dimanche_iso = (lundi_cible + timedelta(days=6)).isoformat()
    dates_exclues = sorted(
        {date_du_jour_semaine(lundi_cible, j) for j in jours_exclus if index_jour_fr(j) is not None}
    )

    row_sem = conn.execute(
        """
        SELECT semaine_code, date_debut, date_fin, phase
        FROM planning_macro_hebdo
        WHERE date_debut <= ? AND date_fin >= ?
        ORDER BY date_debut ASC LIMIT 1
        """,
        (dimanche_iso, lundi_iso),
    ).fetchone()

    if not row_sem:
        return None

    sem_code, d_deb, d_fin, phase_macro = row_sem

    # Conserver les séances déjà marquées 'Fait' et les suivis existants
    existantes = conn.execute(
        """
        SELECT id, date_seance, discipline, statut_excel, rpe_reel, notes
        FROM planning_macro_seances
        WHERE semaine_code = ?
        """,
        (sem_code,),
    ).fetchall()

    suivis_par_cle: dict[tuple[str, str], tuple[str, str | None, str | None]] = {}
    dates_faites: set[tuple[str, str]] = set()
    for _, d_s, disc_s, stat_s, rpe_s, notes_s in existantes:
        cle = (str(d_s or ""), canoniser_discipline(disc_s))
        suivis_par_cle[cle] = (stat_s or "À faire", rpe_s, notes_s)
        if (stat_s or "").strip().lower() == "fait":
            dates_faites.add(cle)

    sql_suppr = (
        "DELETE FROM planning_macro_seances WHERE semaine_code = ? "
        "AND LOWER(COALESCE(statut_excel, '')) != 'fait'"
    )
    params_suppr: list[Any] = [sem_code]
    if dates_exclues:
        sql_suppr += f" AND date_seance NOT IN ({', '.join('?' for _ in dates_exclues)})"
        params_suppr.extend(dates_exclues)
    conn.execute(sql_suppr, params_suppr)

    seances_hebdo = plan_obj.get("programme_semaine_suivante") or []
    for s in seances_hebdo:
        jour = normaliser_jour_fr(str(s.get("jour") or "Lundi"))
        date_s = date_du_jour_semaine(lundi_cible, jour)
        if date_s in dates_exclues:
            continue
        disc = str(s.get("discipline") or "Repos").strip()
        cle = (date_s, canoniser_discipline(disc))
        if cle in dates_faites:
            continue

        statut_prev, rpe_prev, notes_prev = suivis_par_cle.get(cle, ("À faire", None, None))
        if statut_prev.lower() == "fait":
            statut_prev = "À faire"

        duree_val = 0 if canoniser_discipline(disc) == "repos" else parse_duree_min_tolerante(s.get("duree_min"), 0)
        dist_cible = str(s.get("distance_cible") or s.get("volume") or "-").strip()
        intensite_val = str(s.get("cible_cardio_allure") or s.get("intensite") or "-").strip()
        contenu_val = str(s.get("consignes") or "").strip()
        nutri_val = str(s.get("nutrition") or "").strip()

        conn.execute(
            """
            INSERT INTO planning_macro_seances (
                semaine_code, date_seance, jour, discipline, duree_min,
                distance_cible, intensite, contenu, nutrition_consigne,
                statut_excel, rpe_reel, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sem_code,
                date_s,
                jour,
                disc,
                duree_val,
                dist_cible,
                intensite_val,
                contenu_val,
                nutri_val,
                statut_prev,
                rpe_prev,
                notes_prev,
            ),
        )

    # Recalculer les totaux hebdomadaires de planning_macro_hebdo
    toutes_sem = conn.execute(
        "SELECT discipline, duree_min FROM planning_macro_seances WHERE semaine_code = ?",
        (sem_code,),
    ).fetchall()
    min_nat = min_velo = min_cap = min_muscu = nb_s = 0
    for disc_row, dur_row in toutes_sem:
        dc = canoniser_discipline(disc_row)
        d_m = int(dur_row or 0)
        if dc == "repos" or d_m <= 0:
            continue
        nb_s += 1
        if dc == "natation":
            min_nat += d_m
        elif dc == "velo":
            min_velo += d_m
        elif dc == "course":
            min_cap += d_m
        elif dc == "renfo":
            min_muscu += d_m
        elif dc == "brick":
            v_p = int(round(d_m * 0.72))
            min_velo += v_p
            min_cap += d_m - v_p

    vol_tot = min_nat + min_velo + min_cap + min_muscu
    conn.execute(
        """
        UPDATE planning_macro_hebdo
        SET volume_total_min = ?, min_natation = ?, min_velo = ?,
            min_cap = ?, min_muscu = ?, nb_seances = ?
        WHERE semaine_code = ?
        """,
        (vol_tot, min_nat, min_velo, min_cap, min_muscu, nb_s, sem_code),
    )

    return {
        "semaine_code": sem_code,
        "phase": phase_macro,
        "lundi": lundi_iso,
        "jours_preserves": [j for j in JOURS_SEMAINE_ORDRE if date_du_jour_semaine(lundi_cible, j) in dates_exclues],
        "volume_total_min": vol_tot,
        "nb_seances": nb_s,
    }