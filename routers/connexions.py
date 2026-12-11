"""
Connexions saisies depuis le site (fenêtre ⚙ « Connexions ») : clés API Gemini du coach IA.

Plusieurs clés nommées peuvent être enregistrées ; une seule est utilisée à la fois et l'athlète passe de l'une à
l'autre depuis la fenêtre (core.cles_gemini). Elles sont gardées sur ce PC, chiffrées avec le compte Windows : plus
besoin de fichier .env. Une clé GEMINI_API_KEY présente dans un fichier .env n'est utilisée que si aucune clé n'est
enregistrée sur le site ; elle peut être ajoutée à la liste en un clic. Aucune route ne renvoie de clé : seulement
ses 4 derniers caractères.

Le compte Garmin, lui, se connecte depuis la fenêtre ⌚ Montre (routers/montre.py).
"""
import asyncio
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from core import cles_gemini
from services import coach_unifier


def exiger_meme_origine(request: Request) -> None:
    """
    Refuse une modification envoyée depuis un autre site ouvert dans le navigateur : seules les pages de
    l'application peuvent enregistrer une clé ou connecter un compte.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origine = request.headers.get("origin")
    if origine is None:
        return
    if urlsplit(origine).netloc.lower() != (request.headers.get("host") or "").lower():
        raise HTTPException(status_code=403, detail="Requête refusée : elle ne vient pas de l'application.")


router = APIRouter(
    prefix="/api/connexions",
    tags=["Connexions"],
    dependencies=[Depends(exiger_meme_origine)],
)


# Sans contrainte de longueur ici : une erreur de validation renverrait la valeur saisie.
class AjoutCleGeminiInput(BaseModel):
    cle: str = ""
    nom: str = ""


class NomCleGeminiInput(BaseModel):
    nom: str = ""


def _etat_connexions() -> dict:
    liste = cles_gemini.lister()
    cle, source = coach_unifier.cle_api_gemini()
    cle_env = coach_unifier.cle_env_gemini()
    return {
        "gemini": {
            "configuree": bool(cle),
            "source": source,  # « application » (clé choisie sur le site), « env » (fichier .env) ou None
            "apercu": cles_gemini.apercu_cle(cle) if cle else None,
            "active": liste["active"],
            "cles": liste["cles"],
            "nb_cles_max": cles_gemini.NB_CLES_MAX,
            "env": {
                "presente": bool(cle_env),
                "apercu": cles_gemini.apercu_cle(cle_env) if cle_env else None,
                "importee": bool(cle_env) and cles_gemini.nom_de(cle_env) is not None,
            },
        },
    }


def _erreur(exc: Exception) -> HTTPException:
    if isinstance(exc, cles_gemini.CleIntrouvable):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, OSError):
        return HTTPException(status_code=500, detail=f"Clés impossibles à enregistrer sur ce PC : {exc.strerror or exc}")
    return HTTPException(status_code=500, detail=f"Erreur inattendue ({type(exc).__name__}).")


@router.get("")
def lire_connexions():
    """État des connexions (lecture locale, aucun appel à Google)."""
    return _etat_connexions()


@router.post("/gemini/cles")
async def ajouter_cle_gemini(saisie: AjoutCleGeminiInput):
    """
    Vérifie la clé auprès de Google (liste des modèles, sans génération) puis l'ajoute à la liste. Elle devient la clé
    utilisée seulement si aucune ne l'était.
    """
    cle = (saisie.cle or "").strip()
    if not coach_unifier.FORMAT_CLE_GEMINI.fullmatch(cle):
        raise HTTPException(
            status_code=400,
            detail="Clé API Gemini invalide : colle la clé complète copiée depuis Google AI Studio.",
        )
    try:
        cles_gemini.controler_ajout(cle, saisie.nom)  # avant d'interroger Google
        verifiee, message = await asyncio.to_thread(coach_unifier.verifier_cle_gemini, cle)
        if verifiee is False:
            raise ValueError(message)
        entree = await asyncio.to_thread(cles_gemini.ajouter, cle, saisie.nom, verifiee)
    except Exception as e:
        raise _erreur(e)
    print(f"[Connexions] Clé API Gemini « {entree['nom']} » ajoutée depuis le site.", flush=True)
    return {**_etat_connexions(), "cle": entree, "verifiee": verifiee, "message": message}


@router.post("/gemini/cles/{id_cle}/activer")
def activer_cle_gemini(id_cle: str):
    """Passe sur cette clé : elle sert dès le prochain appel à Gemini."""
    try:
        entree = cles_gemini.activer(id_cle)
    except Exception as e:
        raise _erreur(e)
    print(f"[Connexions] Clé API Gemini utilisée désormais : « {entree['nom']} ».", flush=True)
    return {**_etat_connexions(), "cle": entree}


@router.patch("/gemini/cles/{id_cle}")
def renommer_cle_gemini(id_cle: str, saisie: NomCleGeminiInput):
    try:
        entree = cles_gemini.renommer(id_cle, saisie.nom)
    except Exception as e:
        raise _erreur(e)
    return {**_etat_connexions(), "cle": entree}


@router.delete("/gemini/cles/{id_cle}")
def supprimer_cle_gemini(id_cle: str):
    """Supprime une clé ; si c'était la clé utilisée, la première clé restante prend le relais (« relais »)."""
    try:
        relais = cles_gemini.supprimer(id_cle)
    except Exception as e:
        raise _erreur(e)
    print("[Connexions] Clé API Gemini supprimée de ce PC.", flush=True)
    return {**_etat_connexions(), "relais": relais}


@router.post("/gemini/importer-env")
def importer_cle_env():
    """
    Ajoute à la liste la clé GEMINI_API_KEY du fichier .env, sans passer par l'interface (elle n'est pas revérifiée :
    c'est la clé déjà utilisée). Le fichier .env peut ensuite être supprimé.
    """
    cle = coach_unifier.cle_env_gemini()
    if not cle:
        raise HTTPException(status_code=400, detail="Aucune clé GEMINI_API_KEY dans le fichier .env.")
    try:
        entree = cles_gemini.ajouter(cle, "Clé du fichier .env", None)
    except Exception as e:
        raise _erreur(e)
    print("[Connexions] Clé API Gemini du fichier .env ajoutée à la liste.", flush=True)
    return {**_etat_connexions(), "cle": entree}
