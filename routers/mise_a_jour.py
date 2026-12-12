"""Avertissement de mise à jour du programme Windows installé (voir services/mise_a_jour.py)."""
import asyncio

from fastapi import APIRouter

from services import mise_a_jour

router = APIRouter(prefix="/api/mise-a-jour", tags=["Mise à jour"])


@router.get("")
async def lire_mise_a_jour():
    """Version installée et nouvelle version publiée s'il y en a une (au plus une requête à GitHub par jour)."""
    return await asyncio.to_thread(mise_a_jour.etat_mise_a_jour)
