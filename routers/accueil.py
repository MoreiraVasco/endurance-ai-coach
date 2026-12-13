"""
Guide de démarrage d'une nouvelle installation : coach IA (clé ou IA locale), montre, objectif et seuils.

Il s'ouvre au premier lancement (base neuve) tant que l'athlète ne l'a pas terminé ; une base existante, mise à jour
vers cette version, le reçoit déjà terminé. Lecture locale uniquement : aucun appel à une IA, à Garmin ou à COROS.
"""
from fastapi import APIRouter, Depends

from core.database import get_connection
from core.repo_profils import etapes_profil_renseignees, get_accueil_termine, terminer_accueil
from routers.connexions import exiger_meme_origine
from services import coros_service, garmin_service, ia_client

router = APIRouter(
    prefix="/api/accueil",
    tags=["Accueil"],
    dependencies=[Depends(exiger_meme_origine)],
)


def _etat_accueil() -> dict:
    with get_connection() as conn:
        termine = get_accueil_termine(conn)
        etapes = etapes_profil_renseignees(conn)
    montre = garmin_service.session_garmin_presente() or bool(coros_service.etat_connexion().get("connecte"))
    return {
        "afficher": not termine,
        "etapes": {"ia": ia_client.ia_configuree(), "montre": montre, **etapes},
    }


@router.get("")
def lire_accueil():
    """Guide à ouvrir ou non au chargement, et étapes déjà faites."""
    return _etat_accueil()


@router.post("/terminer")
def terminer():
    """Le guide ne s'ouvrira plus tout seul ; il reste accessible depuis la fenêtre ⚙ Connexions."""
    with get_connection() as conn:
        terminer_accueil(conn)
    return _etat_accueil()
