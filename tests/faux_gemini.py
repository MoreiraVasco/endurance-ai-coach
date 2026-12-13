"""
Gemini simulé : le vrai SDK google-genai est utilisé, seule sa couche HTTP est remplacée. Aucune requête ne part ;
chaque appel consomme la réponse suivante de SCENARIO (ok(), erreur(), reseau() ou une fonction maison) et est
noté dans REQUETES. Un appel non prévu par le scénario échoue.

    import banc
    banc.preparer("ma_suite")
    import faux_gemini as fg
    fg.installer()
"""
from __future__ import annotations

import json

REQUETES: list[dict] = []
SCENARIO: list = []
# Demandes des thèmes des blocs (services/strategie_blocs.py), à part : sans réponse prévue dans THEMES, la réponse est vide
# et l'application choisit les thèmes elle-même. Les suites qui comptent les demandes de semaines n'en tiennent pas compte.
REQUETES_THEMES: list[dict] = []
THEMES: list = []
PAUSES: list[float] = []


def _faux_request(self, http_method, path, request_dict, http_options=None):
    requete = {
        "path": path,
        "corps": json.loads(json.dumps(request_dict, default=str)),
        "vertex": bool(self.vertexai),
    }
    if "blocs" in ((schema_envoye(requete) or {}).get("properties") or {}):
        REQUETES_THEMES.append(requete)
        return (THEMES.pop(0) if THEMES else ok({"vision": "", "blocs": [{"bloc": 1}]}))(request_dict)
    REQUETES.append(requete)
    if not SCENARIO:
        raise AssertionError("appel Gemini non prévu par le scénario")
    return SCENARIO.pop(0)(request_dict)


def installer() -> None:
    """Remplace la couche HTTP du SDK, supprime les pauses entre relances et donne une clé factice."""
    from google.genai import _api_client  # noqa: PLC0415

    _api_client.BaseApiClient.request = _faux_request

    import config  # noqa: PLC0415
    import services.gemini_client as gc  # noqa: E402,PLC0415

    config.GEMINI_API_KEY = "cle-de-test"
    gc._pause = lambda s: PAUSES.append(round(float(s), 1))
    gc.INTERVALLE_MIN_RPM_SEC = 0.0


def reinitialiser(scenario: list | None = None) -> None:
    REQUETES.clear()
    REQUETES_THEMES.clear()
    THEMES.clear()
    PAUSES.clear()
    SCENARIO[:] = scenario or []


def ok(obj, fin: str = "STOP"):
    """Réponse Gemini réussie contenant obj (dict sérialisé en JSON, ou texte brut)."""
    from google.genai import types  # noqa: PLC0415

    texte = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    corps = {"candidates": [{"content": {"role": "model", "parts": [{"text": texte}]}, "finishReason": fin}]}
    return lambda req: types.HttpResponse(headers={}, body=json.dumps(corps))


def erreur(code: int, statut: str, message: str, details: list | None = None):
    """Erreur de l'API Gemini (ServerError à partir de 500, ClientError sinon)."""
    from google.genai import errors  # noqa: PLC0415

    def _f(req):
        js = {"error": {"code": code, "message": message, "status": statut}}
        if details:
            js["error"]["details"] = details
        raise (errors.ServerError if code >= 500 else errors.ClientError)(code, js)
    return _f


def reseau(req):
    raise ConnectionError("Connexion réinitialisée par l'hôte distant")


def config_generation(corps: dict) -> dict:
    return corps.get("generationConfig") or {}


def schema_envoye(requete: dict) -> dict | None:
    g = config_generation(requete["corps"])
    return g.get("responseSchema") or g.get("responseJsonSchema")


def cle(d: dict, nom_camel: str):
    """Valeur d'un champ de schéma, que le SDK l'envoie en camelCase ou en snake_case."""
    snake = "".join("_" + c.lower() if c.isupper() else c for c in nom_camel)
    return d.get(nom_camel, d.get(snake))


def texte_prompt(requete: dict) -> str:
    return requete["corps"]["contents"][0]["parts"][0]["text"]


def modele(requete: dict) -> str:
    """Nom du modèle appelé (« models/xxx:generateContent » -> « xxx »)."""
    return requete["path"].split(":")[0].split("/")[-1]


def semaines_demandees(requete: dict) -> int:
    return int(cle(schema_envoye(requete)["properties"]["weeks"], "minItems"))


SEANCES_MACRO = [
    {"jour": "Lundi", "discipline": "Natation", "duree_min": 50, "distance_km": 2.0, "volume": "2 000 m",
     "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Technique", "nutrition": ""},
    {"jour": "Mercredi", "discipline": "Vélo", "duree_min": 80, "distance_km": 32, "volume": "1h20",
     "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Endurance", "nutrition": ""},
    {"jour": "Samedi", "discipline": "Vélo", "duree_min": 200, "distance_km": 80, "volume": "3h20",
     "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Sortie longue", "nutrition": ""},
    {"jour": "Dimanche", "discipline": "Course à pied", "duree_min": 85, "distance_km": 14.5, "volume": "14,5 km",
     "intensite": "Z2", "cible_cardio_allure": "", "contenu": "Sortie longue", "nutrition": ""},
]


def bloc_macro(req):
    """Bloc de macro-planning simulé : exactement le nombre de semaines demandé par le schéma."""
    n = int(cle(schema_envoye({"corps": req})["properties"]["weeks"], "minItems"))
    semaines = [{"phase": "Base", "is_recovery_week": (i % 4 == 3), "target_tss": 450, "focus_nutrition": "",
                 "brick_session": "Aucune", "coach_rationale": "r", "seances": SEANCES_MACRO} for i in range(n)]
    return ok({"plan_title": "Plan test", "macro_strategy": "Stratégie", "weeks": semaines})(req)
