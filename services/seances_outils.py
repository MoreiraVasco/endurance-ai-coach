"""
Outils communs de manipulation des séances : durée lisible (« 1h05 »), nombres positifs, mise à l'échelle
des étapes de montre quand une séance est raccourcie ou allongée.
"""
from typing import Any

from core.utils import parse_float_tolerant, sans_accents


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
