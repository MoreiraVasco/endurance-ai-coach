"""
Avancement d'une génération du coach (macro-planning ou programme de la semaine), affiché par l'interface pendant
qu'elle attend : des étapes en phrases simples, et le détail technique (les lignes écrites dans la console du serveur).

L'interface choisit un identifiant, le donne à la route qui génère (?suivi=...), puis relit l'avancement sur
GET /api/progression/{identifiant} jusqu'à la fin. Le suivi en cours est porté par une ContextVar : asyncio.to_thread
la transmet au fil qui génère, donc les modules qui parlent à l'IA n'ont rien à recevoir en paramètre. Sans suivi en
cours (tests, autre appelant), chaque fonction ne fait rien, sauf journal() qui écrit toujours dans la console.
"""
from __future__ import annotations

import contextlib
import threading
import time
from contextvars import ContextVar
from typing import Any, Iterator

# Identifiant choisi par l'interface : lettres, chiffres et tirets (un UUID, en pratique)
MOTIF_IDENTIFIANT = r"^[A-Za-z0-9-]{8,64}$"
MAX_SUIVIS = 20
DUREE_CONSERVATION_SEC = 3600.0
MAX_LIGNES_DETAIL = 400

_VERROU = threading.Lock()
_SUIVIS: dict[str, dict[str, Any]] = {}
_SUIVI_COURANT: ContextVar[str | None] = ContextVar("suivi_generation", default=None)


def _courant() -> dict[str, Any] | None:
    """Suivi de la génération en cours dans ce fil (à appeler sous _VERROU)."""
    identifiant = _SUIVI_COURANT.get()
    return _SUIVIS.get(identifiant) if identifiant else None


def _etape_en_cours(suivi: dict[str, Any]) -> dict[str, Any] | None:
    for etape in reversed(suivi["etapes"]):
        if etape["etat"] == "en_cours":
            return etape
    return None


def _clore_en_cours(suivi: dict[str, Any], etat: str = "fait") -> None:
    maintenant = time.time()
    for etape in suivi["etapes"]:
        if etape["etat"] == "en_cours":
            etape.update(etat=etat, fin=maintenant, jusqua=None)


def _nettoyer() -> None:
    """Oublie les suivis trop anciens, et garde au plus MAX_SUIVIS (à appeler sous _VERROU)."""
    limite = time.time() - DUREE_CONSERVATION_SEC
    for identifiant in [i for i, s in _SUIVIS.items() if s["maj"] < limite]:
        del _SUIVIS[identifiant]
    for identifiant in sorted(_SUIVIS, key=lambda i: _SUIVIS[i]["maj"])[:-MAX_SUIVIS]:
        del _SUIVIS[identifiant]


@contextlib.contextmanager
def suivre(identifiant: str | None, titre: str) -> Iterator[None]:
    """
    Suit la génération lancée dans ce bloc. Sans identifiant, ne fait rien. Une exception qui sort du bloc marque la
    génération en échec, avec son message (le détail d'une HTTPException, sinon le texte de l'exception).
    """
    if not identifiant:
        yield
        return
    maintenant = time.time()
    with _VERROU:
        _SUIVIS[identifiant] = {
            "titre": titre, "etat": "en_cours", "message": "", "debut": maintenant, "fin": None, "maj": maintenant,
            "etapes": [], "detail": [], "avancement": None,
        }
        _nettoyer()  # après l'ajout : le nouveau suivi est le plus récent, il n'est jamais retiré
    jeton = _SUIVI_COURANT.set(identifiant)
    try:
        yield
    except BaseException as exc:
        message = getattr(exc, "detail", None) or str(exc) or type(exc).__name__
        _terminer(identifiant, "echec", str(message))
        raise
    else:
        _terminer(identifiant, "termine", "")
    finally:
        _SUIVI_COURANT.reset(jeton)


def _terminer(identifiant: str, etat: str, message: str) -> None:
    with _VERROU:
        suivi = _SUIVIS.get(identifiant)
        if suivi is None:
            return
        _clore_en_cours(suivi, "fait" if etat == "termine" else "echec")
        maintenant = time.time()
        suivi.update(etat=etat, message=message, fin=maintenant, maj=maintenant)


def etape(texte: str) -> None:
    """Nouvelle étape : celle en cours est terminée."""
    with _VERROU:
        suivi = _courant()
        if suivi is None:
            return
        _clore_en_cours(suivi)
        maintenant = time.time()
        suivi["etapes"].append({
            "texte": texte, "etat": "en_cours", "precision": "", "debut": maintenant, "fin": None, "jusqua": None,
            "alertes": [],
        })
        suivi["maj"] = maintenant


def terminer_etape(texte: str | None = None) -> None:
    """Termine l'étape en cours, en remplaçant éventuellement son texte (son résultat)."""
    with _VERROU:
        suivi = _courant()
        etape_courante = _etape_en_cours(suivi) if suivi else None
        if etape_courante is None:
            return
        maintenant = time.time()
        etape_courante.update(etat="fait", fin=maintenant, jusqua=None)
        if texte:
            etape_courante["texte"] = texte
        suivi["maj"] = maintenant


def preciser(texte: str, attente_sec: float | None = None) -> None:
    """Précision sur l'étape en cours (ex. « Gemini réfléchit »), avec un compte à rebours facultatif."""
    with _VERROU:
        suivi = _courant()
        etape_courante = _etape_en_cours(suivi) if suivi else None
        if etape_courante is None:
            return
        maintenant = time.time()
        etape_courante["precision"] = texte
        etape_courante["jusqua"] = maintenant + attente_sec if attente_sec else None
        suivi["maj"] = maintenant


def alerter(texte: str, attente_sec: float | None = None) -> None:
    """
    Imprévu signalé sans arrêter la génération (IA saturée, relance, IA de secours), avec un compte à rebours
    facultatif : rattaché à l'étape en cours, pour être lu sous elle.
    """
    with _VERROU:
        suivi = _courant()
        if suivi is None:
            return
        maintenant = time.time()
        jusqua = maintenant + attente_sec if attente_sec else None
        etape_cible = _etape_en_cours(suivi) or (suivi["etapes"][-1] if suivi["etapes"] else None)
        if etape_cible is None:  # avant toute étape : l'imprévu est affiché comme une étape
            suivi["etapes"].append({"texte": texte, "etat": "alerte", "precision": "", "debut": maintenant,
                                    "fin": maintenant, "jusqua": jusqua, "alertes": []})
        else:
            etape_cible["alertes"].append({"texte": texte, "jusqua": jusqua})
        suivi["maj"] = maintenant


def avancer(fait: int, total: int, unite: str) -> None:
    """Barre d'avancement : `fait` sur `total` (ex. 8 sur 20 semaines)."""
    with _VERROU:
        suivi = _courant()
        if suivi is None:
            return
        suivi["avancement"] = {"fait": int(fait), "total": int(total), "unite": unite}
        suivi["maj"] = time.time()


def journal(*morceaux: Any) -> None:
    """Écrit une ligne dans la console du serveur, comme print, et l'ajoute au détail technique du suivi en cours."""
    ligne = " ".join(str(m) for m in morceaux)
    print(ligne, flush=True)
    with _VERROU:
        suivi = _courant()
        if suivi is None:
            return
        suivi["detail"].append(ligne)
        del suivi["detail"][:-MAX_LIGNES_DETAIL]
        suivi["maj"] = time.time()


def lire(identifiant: str) -> dict[str, Any]:
    """État d'un suivi pour l'interface ; les durées sont calculées ici (l'horloge du navigateur peut différer)."""
    maintenant = time.time()
    with _VERROU:
        suivi = _SUIVIS.get(identifiant)
        if suivi is None:
            return {"connu": False}
        etapes = [
            {
                "texte": e["texte"],
                "etat": e["etat"],
                "precision": e["precision"],
                "duree_sec": round((e["fin"] or maintenant) - e["debut"]),
                "reste_sec": max(0, round(e["jusqua"] - maintenant)) if e["jusqua"] else None,
                # Le compte à rebours d'un imprévu ne vaut que tant que son étape est en cours
                "alertes": [
                    {"texte": a["texte"],
                     "reste_sec": max(0, round(a["jusqua"] - maintenant)) if a["jusqua"] and e["etat"] == "en_cours" else None}
                    for a in e["alertes"]
                ],
            }
            for e in suivi["etapes"]
        ]
        return {
            "connu": True,
            "titre": suivi["titre"],
            "etat": suivi["etat"],
            "message": suivi["message"],
            "duree_sec": round((suivi["fin"] or maintenant) - suivi["debut"]),
            "avancement": dict(suivi["avancement"]) if suivi["avancement"] else None,
            "etapes": etapes,
            "detail": list(suivi["detail"]),
        }
