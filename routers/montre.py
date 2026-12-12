"""
Montre connectée : choix de la marque synchronisée (Garmin ou COROS) et connexion des comptes.

Garmin se connecte depuis cette fenêtre : e-mail et mot de passe, puis code de validation si Garmin en envoie un.
Seuls les jetons de session sont gardés sur le PC, jamais le mot de passe ; les identifiants GARMIN_EMAIL /
GARMIN_PASSWORD d'un fichier .env restent lus en secours. COROS se connecte par sa page officielle :
l'application ouvre une session de connexion, l'athlète se connecte sur le site COROS dans son navigateur, puis
l'interface interroge /coros/connexion/verifier jusqu'à l'autorisation (aucun mot de passe ne passe par l'application).
"""
import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import config
from core.database import get_connection
from core.repo_activites import compter_activites_coros_a_enrichir
from core.repo_profils import MARQUES_MONTRE, get_marque_montre, set_marque_montre
from routers.connexions import exiger_meme_origine
from services import coros_activites, coros_service, garmin_service

router = APIRouter(
    prefix="/api/montre",
    tags=["Montre connectée"],
    dependencies=[Depends(exiger_meme_origine)],
)

# Réponses brutes de COROS enregistrées par le diagnostic (dossier data/ des données, ignoré par Git)
CHEMIN_DIAGNOSTIC_COROS = config.chemin_donnees("data/diagnostic_coros.json")


class MarqueMontreInput(BaseModel):
    marque: str = Field(..., min_length=1, max_length=20)


# Sans contrainte de longueur : une erreur de validation renverrait la valeur saisie (le service vérifie).
class ConnexionGarminInput(BaseModel):
    email: str = ""
    mot_de_passe: str = ""


class CodeGarminInput(BaseModel):
    code: str = ""


def _etat_garmin() -> dict:
    """Session Garmin enregistrée, compte (e-mail masqué) et code de validation attendu ; jamais de secret."""
    return garmin_service.etat_connexion_garmin()


def _etat_montre() -> dict:
    with get_connection() as conn:
        marque = get_marque_montre(conn)
        a_enrichir = compter_activites_coros_a_enrichir(conn)
    coros = coros_service.etat_connexion()
    coros["seances_a_enrichir"] = a_enrichir
    coros["quota_fit_24h"] = coros_service.QUOTA_FIT_24H
    return {
        "marque": marque,
        "marques": [{"id": cle, "nom": nom} for cle, nom in MARQUES_MONTRE.items()],
        "garmin": _etat_garmin(),
        "coros": coros,
    }


@router.get("")
def lire_montre():
    """Marque choisie et état des connexions (lecture locale, sans appel à Garmin ni à COROS)."""
    return _etat_montre()


@router.put("")
def choisir_montre(choix: MarqueMontreInput):
    try:
        with get_connection() as conn:
            set_marque_montre(conn, choix.marque)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _etat_montre()


def _erreur_garmin(exc: Exception) -> HTTPException:
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, garmin_service.ErreurConnexionGarmin):
        return HTTPException(status_code=502, detail=str(exc))
    print(f"[Garmin] Erreur inattendue pendant la connexion : {type(exc).__name__}", flush=True)
    return HTTPException(status_code=500, detail=f"Connexion Garmin impossible ({type(exc).__name__}).")


@router.post("/garmin/connexion")
async def connecter_garmin(identifiants: ConnexionGarminInput):
    """E-mail et mot de passe Garmin Connect : compte connecté tout de suite, ou code de validation demandé."""
    try:
        resultat = await asyncio.to_thread(
            garmin_service.demarrer_connexion_garmin, identifiants.email, identifiants.mot_de_passe
        )
    except Exception as e:
        raise _erreur_garmin(e)
    return {**resultat, "etat": _etat_montre()}


@router.post("/garmin/code")
async def valider_code_garmin(saisie: CodeGarminInput):
    """Code de validation reçu par e-mail ou SMS : termine la connexion commencée."""
    try:
        resultat = await asyncio.to_thread(garmin_service.valider_code_garmin, saisie.code)
    except Exception as e:
        raise _erreur_garmin(e)
    return {**resultat, "etat": _etat_montre()}


@router.post("/garmin/annuler")
def annuler_connexion_garmin():
    garmin_service.annuler_connexion_garmin()
    return _etat_montre()


@router.post("/garmin/deconnexion")
async def deconnecter_garmin():
    """Supprime la session Garmin de ce PC (le compte Garmin lui-même n'est pas modifié)."""
    try:
        await asyncio.to_thread(garmin_service.deconnecter_garmin)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Session Garmin impossible à supprimer : {e.strerror or e}")
    return _etat_montre()


@router.post("/coros/connexion")
async def demarrer_connexion_coros():
    """Ouvre une session de connexion COROS ; l'interface ouvre le lien renvoyé dans un nouvel onglet."""
    try:
        return await asyncio.to_thread(coros_service.demarrer_connexion)
    except coros_service.ErreurCoros as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.post("/coros/connexion/verifier")
async def verifier_connexion_coros():
    """Interroge une fois la session en cours : en_attente, connecte, expire, echec ou aucune."""
    return await asyncio.to_thread(coros_service.verifier_connexion)


@router.post("/coros/deconnexion")
async def deconnecter_coros():
    await asyncio.to_thread(coros_service.deconnecter)
    return _etat_montre()


@router.post("/coros/diagnostic")
async def diagnostic_coros():
    """Enregistre les réponses brutes de COROS dans data/diagnostic_coros.json (sans jeton ni fichier FIT)."""
    try:
        return await asyncio.to_thread(coros_activites.exporter_diagnostic, CHEMIN_DIAGNOSTIC_COROS)
    except coros_service.CorosNonConnecte as e:
        raise HTTPException(status_code=400, detail=str(e))
    except coros_service.ErreurCoros as e:
        raise HTTPException(status_code=502, detail=str(e))
