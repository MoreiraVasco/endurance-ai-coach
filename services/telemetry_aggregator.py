import sqlite3
from typing import Any

from core.database import get_connection
from services.coach_unifier import construire_contexte_unifie_athlete


def build_28d_context(
    conn: sqlite3.Connection | None = None,
    profile_id: int | None = None,
) -> dict[str, Any]:
    """
    Délègue l'agrégation au contexte unifié partagé entre le Coach Macro
    et le Coach Hebdomadaire afin de garantir une stricte cohérence des métriques.
    """
    own_conn = conn is None
    if own_conn:
        conn = get_connection()

    try:
        return construire_contexte_unifie_athlete(conn=conn, profile_id=profile_id)
    finally:
        if own_conn and conn is not None:
            conn.close()