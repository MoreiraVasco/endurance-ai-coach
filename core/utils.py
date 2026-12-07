"""Utilitaires purs partagés (dates de semaine cible, disciplines, parsing tolérant).

Module « feuille » : il n'importe aucun autre module du projet, ce qui permet de l'utiliser
depuis core.repositories, les services et les routes sans risque d'import circulaire.
"""
import math
import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any

JOURS_FR = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]


# --------------------------------------------------------------------------- dates


def _vers_date(date_ref: date | datetime | str | None) -> date:
    if date_ref is None or date_ref == "":
        return datetime.now().date()
    if isinstance(date_ref, datetime):
        return date_ref.date()
    if isinstance(date_ref, date):
        return date_ref
    return datetime.strptime(str(date_ref).strip()[:10], "%Y-%m-%d").date()


def lundi_semaine_cible(date_ref: date | datetime | str | None = None) -> date:
    """
    Règle unique de l'application pour la semaine à planifier :
    - du lundi au vendredi : la semaine en cours ;
    - samedi et dimanche : la semaine suivante.
    """
    ref = _vers_date(date_ref)
    if ref.weekday() >= 5:
        return ref + timedelta(days=7 - ref.weekday())
    return ref - timedelta(days=ref.weekday())


def jours_ecoules_semaine(lundi: date, date_ref: date | datetime | str | None = None) -> list[str]:
    """Jours de la semaine `lundi` strictement antérieurs à `date_ref` (déjà passés, à ne plus planifier)."""
    ref = _vers_date(date_ref)
    nb = (ref - lundi).days
    if nb <= 0:
        return []
    return JOURS_FR[: min(nb, 7)]


def date_du_jour_semaine(lundi: date, jour_fr: str) -> str:
    """Date ISO d'un jour français ('Lundi'..'Dimanche') dans la semaine commençant le `lundi`."""
    idx = index_jour_fr(jour_fr)
    return (lundi + timedelta(days=idx if idx is not None else 0)).isoformat()


# --------------------------------------------------------------------------- textes & disciplines


def sans_accents(val: Any) -> str:
    txt = unicodedata.normalize("NFD", str(val or "").strip().lower())
    return "".join(c for c in txt if unicodedata.category(c) != "Mn")


def index_jour_fr(jour_fr: str | None) -> int | None:
    txt = sans_accents(jour_fr)
    for i, j in enumerate(JOURS_FR):
        if txt.startswith(sans_accents(j)[:3]):
            return i
    return None


def canoniser_discipline(raw_sport: str | None) -> str:
    """Ramène un libellé de discipline (plan, Excel ou type d'activité Garmin) à une clé canonique."""
    s = sans_accents(raw_sport or "")
    if "repos" in s or s == "off":
        return "repos"
    if "competition" in s or "course objectif" in s:
        return "competition"
    if "brick" in s or "enchainement" in s or ("velo" in s and ("course" in s or "cap" in s)):
        return "brick"
    if any(k in s for k in ("nat", "swim", "piscine", "eau")):
        return "natation"
    if any(k in s for k in ("velo", "cycl", "bike", "ride", "home")):
        return "velo"
    if any(k in s for k in ("cap", "course", "run", "trail", "tapis", "footing")):
        return "course"
    if any(k in s for k in ("musc", "renf", "strength", "ppg", "gainage")):
        return "renfo"
    return "autre"


# --------------------------------------------------------------------------- parsing tolérant

_RE_NOMBRE = re.compile(r"-?\d{1,3}(?:[   ]\d{3})+(?:[.,]\d+)?|-?\d+(?:[.,]\d+)?")


def parse_float_tolerant(val: Any, default: float = 0.0) -> float:
    """Convertit 12, '12', '12,5 km', '2 200 m', None... en float sans lever d'exception."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(val) else default
    m = _RE_NOMBRE.search(str(val))
    if not m:
        return default
    brut = re.sub(r"[   ]", "", m.group(0)).replace(",", ".")
    try:
        return float(brut)
    except ValueError:
        return default


def parse_int_tolerant(val: Any, default: int = 0) -> int:
    return int(round(parse_float_tolerant(val, float(default))))


def parse_duree_min_tolerante(val: Any, default: int = 0) -> int:
    """Convertit une durée en minutes : 45, '45', '45 min', '1h30', '1 h', '1:30' (h:mm), '1:30:00'."""
    if val is None or isinstance(val, bool) or val == "":
        return default
    if isinstance(val, (int, float)):
        return int(round(val)) if math.isfinite(val) else default
    s = sans_accents(val)
    m_h = re.search(r"(\d+(?:[.,]\d+)?)\s*h(?:eures?|rs?)?\s*(\d{1,2})?", s)
    if m_h:
        heures = float(m_h.group(1).replace(",", "."))
        minutes = int(m_h.group(2)) if m_h.group(2) else 0
        return int(round(heures * 60 + minutes))
    m_hms = re.search(r"(\d+):(\d{2}):(\d{2})", s)
    if m_hms:
        return int(round(int(m_hms.group(1)) * 60 + int(m_hms.group(2)) + int(m_hms.group(3)) / 60.0))
    m_hm = re.search(r"(\d+):(\d{2})", s)
    if m_hm:
        a, b = int(m_hm.group(1)), int(m_hm.group(2))
        # « 1:30 » = 1 h 30 ; « 45:00 » = 45 min 00 s
        return a * 60 + b if a < 10 else int(round(a + b / 60.0))
    return parse_int_tolerant(s, default)


def parse_bool_tolerant(val: Any, default: bool = False) -> bool:
    """True, 'true', 'oui', 'yes', '1' -> True ; False, 'false', 'non', '0', '' -> False."""
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return val != 0
    txt = sans_accents(val)
    if txt in ("true", "vrai", "oui", "yes", "y", "1", "o"):
        return True
    if txt in ("false", "faux", "non", "no", "n", "0", ""):
        return False
    return default
