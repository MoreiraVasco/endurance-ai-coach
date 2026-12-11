"""
Clés API Gemini saisies sur le site (fenêtre ⚙ « Connexions ») : plusieurs clés nommées, dont une seule est utilisée
à la fois (la clé « active »). L'athlète passe de l'une à l'autre depuis la fenêtre ; le changement vaut dès l'appel
suivant à Gemini.

La liste est gardée dans le coffre local (core.secrets_locaux), chiffrée avec le compte Windows. Seule cle_active(),
réservée à l'appel de Gemini, renvoie une clé en clair : les autres fonctions n'en donnent que les 4 derniers
caractères.
"""
from __future__ import annotations

import json
import secrets
import threading
from datetime import datetime

from core import secrets_locaux

NOM_SECRET = "gemini_cles"
ANCIEN_SECRET = "gemini_api_key"  # clé unique de la version précédente, reprise dans la liste
NB_CLES_MAX = 10
LONGUEUR_NOM_MAX = 40

_verrou = threading.RLock()


class CleIntrouvable(LookupError):
    """Identifiant de clé inconnu (clé déjà supprimée, fenêtre pas à jour)."""


def apercu_cle(cle: str) -> str:
    """Fin de la clé (« …x9Q4 ») pour la reconnaître sans jamais l'afficher en entier."""
    return f"…{cle[-4:]}" if len(cle) >= 12 else "…"


def _maintenant() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _enregistrer(donnees: dict) -> None:
    secrets_locaux.enregistrer(NOM_SECRET, json.dumps(donnees, ensure_ascii=False))


def _charger() -> dict:
    """Clés enregistrées (avec leur valeur) ; reprend la clé unique enregistrée par la version précédente."""
    with _verrou:
        brut = secrets_locaux.lire(NOM_SECRET)
        if brut:
            try:
                donnees = json.loads(brut)
            except ValueError:
                donnees = None
            if isinstance(donnees, dict) and isinstance(donnees.get("cles"), list):
                cles = [c for c in donnees["cles"] if isinstance(c, dict) and c.get("id") and c.get("cle")]
                active = donnees.get("active")
                if active not in {c["id"] for c in cles}:
                    active = cles[0]["id"] if cles else None
                return {"active": active, "cles": cles}

        ancienne = (secrets_locaux.lire(ANCIEN_SECRET) or "").strip()
        if not ancienne:
            return {"active": None, "cles": []}
        entree = {
            "id": secrets.token_hex(4),
            "nom": "Clé 1",
            "cle": ancienne,
            "ajoutee_le": secrets_locaux.date_enregistrement(ANCIEN_SECRET) or _maintenant(),
            "verifiee": None,
        }
        donnees = {"active": entree["id"], "cles": [entree]}
        try:
            _enregistrer(donnees)
            secrets_locaux.effacer(ANCIEN_SECRET)
        except OSError as exc:
            print(f"[Connexions] Reprise de l'ancienne clé Gemini non enregistrée ({exc}) : nouvel essai plus tard.", flush=True)
        return donnees


def _publique(entree: dict, active: str | None) -> dict:
    return {
        "id": entree["id"],
        "nom": entree.get("nom") or "Clé",
        "apercu": apercu_cle(entree["cle"]),
        "ajoutee_le": entree.get("ajoutee_le"),
        "active": entree["id"] == active,
    }


def lister() -> dict:
    """Clés enregistrées, sans leur valeur : {"active": id ou None, "cles": [{id, nom, apercu, ajoutee_le, active}]}."""
    donnees = _charger()
    return {"active": donnees["active"], "cles": [_publique(c, donnees["active"]) for c in donnees["cles"]]}


def cle_active() -> tuple[str, str] | None:
    """(valeur, nom) de la clé utilisée pour les appels à Gemini ; None si aucune clé n'est enregistrée."""
    donnees = _charger()
    for c in donnees["cles"]:
        if c["id"] == donnees["active"]:
            return c["cle"], c.get("nom") or "Clé"
    return None


def nombre() -> int:
    return len(_charger()["cles"])


def nom_de(cle: str) -> str | None:
    """Nom de la clé enregistrée avec cette valeur ; None si elle n'est pas dans la liste."""
    cle = (cle or "").strip()
    return next((c.get("nom") or "Clé" for c in _charger()["cles"] if c["cle"] == cle), None)


def _nom_propre(nom: str | None) -> str:
    return " ".join((nom or "").split())[:LONGUEUR_NOM_MAX]


def _nom_libre(cles: list[dict]) -> str:
    pris = {(c.get("nom") or "").casefold() for c in cles}
    n = 1
    while f"clé {n}" in pris:
        n += 1
    return f"Clé {n}"


def _controler(cles: list[dict], cle: str, nom: str) -> None:
    doublon = next((c for c in cles if c["cle"] == cle), None)
    if doublon is not None:
        raise ValueError(f"Cette clé est déjà enregistrée sous le nom « {doublon.get('nom') or 'Clé'} ».")
    if len(cles) >= NB_CLES_MAX:
        raise ValueError(f"{NB_CLES_MAX} clés au maximum : supprime d'abord une clé dont tu ne te sers plus.")
    if nom and any((c.get("nom") or "").casefold() == nom.casefold() for c in cles):
        raise ValueError(f"Une clé s'appelle déjà « {nom} » : choisis un autre nom.")


def controler_ajout(cle: str, nom: str | None = None) -> None:
    """Refuse avant toute vérification auprès de Google : clé déjà enregistrée, liste pleine, nom déjà pris."""
    _controler(_charger()["cles"], (cle or "").strip(), _nom_propre(nom))


def ajouter(cle: str, nom: str | None = None, verifiee: bool | None = None) -> dict:
    """
    Ajoute une clé (nom par défaut « Clé n »). Elle devient la clé utilisée seulement si aucune ne l'était :
    passer sur une nouvelle clé reste un choix explicite (activer).
    """
    cle = (cle or "").strip()
    with _verrou:
        donnees = _charger()
        nom_saisi = _nom_propre(nom)
        _controler(donnees["cles"], cle, nom_saisi)
        entree = {
            "id": secrets.token_hex(4),
            "nom": nom_saisi or _nom_libre(donnees["cles"]),
            "cle": cle,
            "ajoutee_le": _maintenant(),
            "verifiee": verifiee,
        }
        donnees["cles"].append(entree)
        if not donnees["active"]:
            donnees["active"] = entree["id"]
        _enregistrer(donnees)
        return _publique(entree, donnees["active"])


def _trouver(donnees: dict, id_cle: str) -> dict:
    entree = next((c for c in donnees["cles"] if c["id"] == id_cle), None)
    if entree is None:
        raise CleIntrouvable("Clé introuvable : elle a peut-être déjà été supprimée. Rouvre la fenêtre « Connexions ».")
    return entree


def activer(id_cle: str) -> dict:
    """Fait de cette clé celle utilisée pour les prochains appels à Gemini."""
    with _verrou:
        donnees = _charger()
        entree = _trouver(donnees, id_cle)
        donnees["active"] = entree["id"]
        _enregistrer(donnees)
        return _publique(entree, donnees["active"])


def renommer(id_cle: str, nom: str) -> dict:
    nom = _nom_propre(nom)
    if not nom:
        raise ValueError("Donne un nom à la clé.")
    with _verrou:
        donnees = _charger()
        entree = _trouver(donnees, id_cle)
        if any((c.get("nom") or "").casefold() == nom.casefold() and c["id"] != entree["id"] for c in donnees["cles"]):
            raise ValueError(f"Une clé s'appelle déjà « {nom} » : choisis un autre nom.")
        entree["nom"] = nom
        _enregistrer(donnees)
        return _publique(entree, donnees["active"])


def supprimer(id_cle: str) -> dict | None:
    """Supprime une clé. Si c'était la clé utilisée, la première clé restante prend le relais (elle est retournée)."""
    with _verrou:
        donnees = _charger()
        entree = _trouver(donnees, id_cle)
        donnees["cles"] = [c for c in donnees["cles"] if c["id"] != entree["id"]]
        relais = None
        if donnees["active"] == entree["id"]:
            donnees["active"] = donnees["cles"][0]["id"] if donnees["cles"] else None
            relais = _publique(donnees["cles"][0], donnees["active"]) if donnees["cles"] else None
        if donnees["cles"]:
            _enregistrer(donnees)
        else:
            secrets_locaux.effacer(NOM_SECRET)
        return relais
