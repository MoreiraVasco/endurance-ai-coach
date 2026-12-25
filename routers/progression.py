from fastapi import APIRouter, Path

from services import progression

router = APIRouter(prefix="/api/progression", tags=["Avancement des générations"])


@router.get("/{identifiant}")
def lire_progression(identifiant: str = Path(pattern=progression.MOTIF_IDENTIFIANT)):
    """Avancement d'une génération lancée avec ?suivi=identifiant ; {"connu": false} tant qu'elle n'a pas commencé."""
    return progression.lire(identifiant)
