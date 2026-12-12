"""
Formats d'épreuve proposés par l'application et reconnaissance du type de triathlon d'après le format saisi.

Les libellés sont descriptifs (distance et kilométrage), sans nom de marque ni d'organisateur. Un triathlon est
reconnu à ses distances ou à des mots descriptifs (« longue distance », « half », « 70.3 »...), ce qui couvre aussi
les libellés enregistrés par les versions précédentes (mêmes distances entre parenthèses).
"""
import re

from core.utils import sans_accents

FORMAT_TRI_LONGUE_DISTANCE = "Triathlon longue distance (3,8 / 180 / 42,2 km)"
FORMAT_TRI_MI_DISTANCE = "Triathlon mi-distance (1,9 / 90 / 21,1 km)"
FORMAT_PAR_DEFAUT = FORMAT_TRI_LONGUE_DISTANCE

# Distances au format « 3,8/180/42,2 » ou « 3.8 / 180 / 42.2 » : comparées après retrait des espaces
_DISTANCES_LONGUE = ("3,8/180/42,2", "3.8/180/42.2")
_DISTANCES_MI = ("1,9/90/21,1", "1.9/90/21.1")
_MOTS_LONGUE = ("longue distance", "longue-distance", "full", "xxl", "226")
_MOTS_MI = ("mi-distance", "mi distance", "middle", "half", "70.3", "70,3", "113")


def _texte(format_epreuve: str | None) -> tuple[str, str]:
    """Format en minuscules sans accents, puis le même sans espaces (pour comparer les distances)."""
    texte = sans_accents(format_epreuve)
    return texte, re.sub(r"\s+", "", texte)


def est_triathlon_mi_distance(format_epreuve: str | None) -> bool:
    """Triathlon mi-distance (1,9 / 90 / 21,1 km) : affûtage de 2 semaines, course d'environ 5 h."""
    texte, compact = _texte(format_epreuve)
    return any(d in compact for d in _DISTANCES_MI) or any(m in texte for m in _MOTS_MI)


def est_triathlon_longue_distance(format_epreuve: str | None) -> bool:
    """Triathlon longue distance (3,8 / 180 / 42,2 km) : affûtage de 3 semaines, course d'environ 11 h."""
    if est_triathlon_mi_distance(format_epreuve):
        return False
    texte, compact = _texte(format_epreuve)
    return any(d in compact for d in _DISTANCES_LONGUE) or any(m in texte for m in _MOTS_LONGUE)


# Libellés des deux formats standard des premières versions, qui reprenaient un nom de marque déposée. Gardés ici
# seulement pour migrer les profils existants (base, ancien formulaire) vers les libellés neutres.
ANCIENS_LIBELLES = {
    "Ironman (3,8 / 180 / 42,2 km)": FORMAT_TRI_LONGUE_DISTANCE,
    "Half Ironman / 70.3 (1,9 / 90 / 21,1 km)": FORMAT_TRI_MI_DISTANCE,
}


def libelle_format_actuel(format_epreuve: str | None) -> str:
    """Libellé neutre d'un ancien format standard ; tout autre format (personnalisé compris) est gardé tel quel."""
    texte = str(format_epreuve or "").strip()
    return ANCIENS_LIBELLES.get(texte, texte)
