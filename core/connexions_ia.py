"""
IA du coach enregistrées sur le site (fenêtre ⚙ « Connexions ») : Gemini, GPT, Claude, Mistral, OpenRouter, tout autre
service compatible OpenAI ou une IA locale. Chaque connexion a un nom, un fournisseur, une clé (facultative pour une IA
locale), un modèle et, si besoin, une adresse.

Une seule sert à la fois (l'IA « active ») ; une autre peut être désignée en « secours » : elle prend le relais quand la
première est saturée ou en panne. Le changement vaut dès l'appel suivant.

La liste est gardée dans le coffre local (core.secrets_locaux), chiffrée avec le compte Windows. Seules chaine() et
lire(), réservées aux appels des IA, renvoient une clé en clair : les autres fonctions n'en donnent que les 4 derniers
caractères.
"""
from __future__ import annotations

import json
import secrets
import threading
from datetime import datetime

from core import secrets_locaux

NOM_SECRET = "connexions_ia"
SECRET_CLES_GEMINI = "gemini_cles"  # liste de clés Gemini des versions précédentes, reprise ici
SECRET_CLE_UNIQUE = "gemini_api_key"  # clé Gemini unique des toutes premières versions, reprise aussi
NB_CLES_MAX = 10
LONGUEUR_NOM_MAX = 40

_verrou = threading.RLock()


class CleIntrouvable(LookupError):
    """Identifiant de connexion inconnu (déjà supprimée, fenêtre pas à jour)."""


def apercu_cle(cle: str) -> str:
    """Fin de la clé (« …x9Q4 ») pour la reconnaître sans jamais l'afficher en entier ; vide sans clé."""
    if not cle:
        return ""
    return f"…{cle[-4:]}" if len(cle) >= 12 else "…"


def _maintenant() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _enregistrer(donnees: dict) -> None:
    secrets_locaux.enregistrer(NOM_SECRET, json.dumps(donnees, ensure_ascii=False))


def _lire_liste(nom_secret: str) -> dict | None:
    """Liste enregistrée sous ce nom, remise en forme ; None si elle est absente ou illisible."""
    try:
        donnees = json.loads(secrets_locaux.lire(nom_secret) or "")
    except ValueError:
        return None
    if not isinstance(donnees, dict) or not isinstance(donnees.get("cles"), list):
        return None
    cles = []
    for c in donnees["cles"]:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        entree = {"fournisseur": "gemini", "cle": "", "modele": "", "adresse": "", "protocole": None, **c}
        if entree["cle"] or entree["adresse"]:
            cles.append(entree)
    ids = {c["id"] for c in cles}
    active = donnees.get("active") if donnees.get("active") in ids else (cles[0]["id"] if cles else None)
    secours = donnees.get("secours")
    return {"active": active, "secours": secours if secours in ids and secours != active else None, "cles": cles}


def _charger() -> dict:
    """Connexions enregistrées (avec leur clé) ; reprend les clés Gemini enregistrées par les versions précédentes."""
    with _verrou:
        donnees = _lire_liste(NOM_SECRET)
        if donnees is not None:
            return donnees

        donnees = _lire_liste(SECRET_CLES_GEMINI)
        if donnees is None:
            cle_unique = (secrets_locaux.lire(SECRET_CLE_UNIQUE) or "").strip()
            if not cle_unique:
                return {"active": None, "secours": None, "cles": []}
            entree = {
                "id": secrets.token_hex(4),
                "nom": "Clé 1",
                "fournisseur": "gemini",
                "cle": cle_unique,
                "modele": "",
                "adresse": "",
                "protocole": None,
                "ajoutee_le": secrets_locaux.date_enregistrement(SECRET_CLE_UNIQUE) or _maintenant(),
                "verifiee": None,
            }
            donnees = {"active": entree["id"], "secours": None, "cles": [entree]}
        try:
            _enregistrer(donnees)
            secrets_locaux.effacer(SECRET_CLES_GEMINI)
            secrets_locaux.effacer(SECRET_CLE_UNIQUE)
        except OSError as exc:
            print(f"[Connexions] Reprise des anciennes clés Gemini non enregistrée ({exc}) : nouvel essai plus tard.", flush=True)
        return donnees


def _publique(entree: dict, donnees: dict) -> dict:
    return {
        "id": entree["id"],
        "nom": entree.get("nom") or "Clé",
        "fournisseur": entree["fournisseur"],
        "modele": entree["modele"],
        "adresse": entree["adresse"],
        "apercu": apercu_cle(entree["cle"]),
        "ajoutee_le": entree.get("ajoutee_le"),
        "active": entree["id"] == donnees["active"],
        "secours": entree["id"] == donnees["secours"],
    }


def lister() -> dict:
    """Connexions enregistrées, sans leur clé : {"active": id ou None, "secours": id ou None, "cles": [...]}."""
    donnees = _charger()
    return {
        "active": donnees["active"],
        "secours": donnees["secours"],
        "cles": [_publique(c, donnees) for c in donnees["cles"]],
    }


def chaine() -> list[dict]:
    """Connexions à essayer dans l'ordre, clé comprise : l'IA active, puis celle de secours. Vide si aucune."""
    donnees = _charger()
    par_id = {c["id"]: c for c in donnees["cles"]}
    return [dict(par_id[i]) for i in (donnees["active"], donnees["secours"]) if i]


def lire(id_cle: str) -> dict:
    """Une connexion, clé comprise (pour appeler l'IA)."""
    return dict(_trouver(_charger(), id_cle))


def nom_de(cle: str) -> str | None:
    """Nom de la connexion Gemini enregistrée avec cette clé ; None si elle n'est pas dans la liste."""
    cle = (cle or "").strip()
    return next(
        (c.get("nom") or "Clé" for c in _charger()["cles"] if c["fournisseur"] == "gemini" and c["cle"] == cle), None
    )


def _nom_propre(nom: str | None) -> str:
    return " ".join((nom or "").split())[:LONGUEUR_NOM_MAX]


def _nom_libre(cles: list[dict], base: str | None) -> str:
    """Premier nom libre : « Clé 1 », « Clé 2 »… sans base ; sinon « Mistral », « Mistral 2 »…"""
    pris = {(c.get("nom") or "").casefold() for c in cles}
    n = 1
    while True:
        nom = f"Clé {n}" if not base else (base if n == 1 else f"{base} {n}")
        if nom.casefold() not in pris:
            return nom
        n += 1


def _controler(cles: list[dict], nouvelle: dict, nom: str) -> None:
    champs = ("fournisseur", "cle", "adresse", "modele")
    doublon = next((c for c in cles if all(c[k] == nouvelle[k] for k in champs)), None)
    if doublon is not None:
        sujet = "Cette clé" if nouvelle["cle"] else "Cette IA"
        raise ValueError(f"{sujet} est déjà enregistrée sous le nom « {doublon.get('nom') or 'Clé'} ».")
    if len(cles) >= NB_CLES_MAX:
        raise ValueError(f"{NB_CLES_MAX} clés au maximum : supprime d'abord une connexion dont tu ne te sers plus.")
    if nom and any((c.get("nom") or "").casefold() == nom.casefold() for c in cles):
        raise ValueError(f"Une clé s'appelle déjà « {nom} » : choisis un autre nom.")


def _nouvelle(cle: str, fournisseur: str, modele: str, adresse: str) -> dict:
    return {
        "fournisseur": fournisseur,
        "cle": (cle or "").strip(),
        "modele": (modele or "").strip(),
        "adresse": (adresse or "").strip(),
    }


def controler_ajout(cle: str, nom: str | None = None, fournisseur: str = "gemini", modele: str = "",
                    adresse: str = "") -> None:
    """Refuse avant toute vérification auprès du service : déjà enregistrée, liste pleine, nom déjà pris."""
    _controler(_charger()["cles"], _nouvelle(cle, fournisseur, modele, adresse), _nom_propre(nom))


def ajouter(cle: str, nom: str | None = None, verifiee: bool | None = None, fournisseur: str = "gemini",
            modele: str = "", adresse: str = "", protocole: str | None = None, nom_defaut: str | None = None) -> dict:
    """
    Ajoute une connexion. Elle devient l'IA utilisée seulement si aucune ne l'était : passer sur une nouvelle IA
    reste un choix explicite (activer).
    """
    nouvelle = _nouvelle(cle, fournisseur, modele, adresse)
    with _verrou:
        donnees = _charger()
        nom_saisi = _nom_propre(nom)
        _controler(donnees["cles"], nouvelle, nom_saisi)
        entree = {
            "id": secrets.token_hex(4),
            "nom": nom_saisi or _nom_libre(donnees["cles"], nom_defaut),
            **nouvelle,
            "protocole": protocole,
            "ajoutee_le": _maintenant(),
            "verifiee": verifiee,
        }
        donnees["cles"].append(entree)
        if not donnees["active"]:
            donnees["active"] = entree["id"]
        _enregistrer(donnees)
        return _publique(entree, donnees)


def _trouver(donnees: dict, id_cle: str) -> dict:
    entree = next((c for c in donnees["cles"] if c["id"] == id_cle), None)
    if entree is None:
        raise CleIntrouvable("Clé introuvable : elle a peut-être déjà été supprimée. Rouvre la fenêtre « Connexions ».")
    return entree


def activer(id_cle: str) -> dict:
    """Fait de cette connexion l'IA des prochains appels. Si c'était celle de secours, les deux échangent leur rôle."""
    with _verrou:
        donnees = _charger()
        entree = _trouver(donnees, id_cle)
        if donnees["secours"] == entree["id"]:
            donnees["secours"] = donnees["active"]
        donnees["active"] = entree["id"]
        _enregistrer(donnees)
        return _publique(entree, donnees)


def definir_secours(id_cle: str | None) -> None:
    """Désigne l'IA de secours (None : aucune)."""
    with _verrou:
        donnees = _charger()
        if id_cle is not None and _trouver(donnees, id_cle)["id"] == donnees["active"]:
            raise ValueError("C'est déjà l'IA utilisée : choisis-en une autre comme secours.")
        donnees["secours"] = id_cle
        _enregistrer(donnees)


def modifier(id_cle: str, nom: str | None = None, modele: str | None = None) -> dict:
    """Change le nom ou le modèle d'une connexion (None : inchangé)."""
    with _verrou:
        donnees = _charger()
        entree = _trouver(donnees, id_cle)
        autres = [c for c in donnees["cles"] if c["id"] != entree["id"]]
        if nom is not None:
            nom = _nom_propre(nom)
            if not nom:
                raise ValueError("Donne un nom à la clé.")
            if any((c.get("nom") or "").casefold() == nom.casefold() for c in autres):
                raise ValueError(f"Une clé s'appelle déjà « {nom} » : choisis un autre nom.")
            entree["nom"] = nom
        if modele is not None:
            modele = modele.strip()
            if not modele and entree["fournisseur"] != "gemini":
                raise ValueError("Choisis un modèle.")
            entree["modele"] = modele
        _enregistrer(donnees)
        return _publique(entree, donnees)


def supprimer(id_cle: str) -> dict | None:
    """
    Supprime une connexion. Si c'était l'IA utilisée, celle de secours prend le relais, sinon la première restante
    (elle est retournée).
    """
    with _verrou:
        donnees = _charger()
        entree = _trouver(donnees, id_cle)
        donnees["cles"] = [c for c in donnees["cles"] if c["id"] != entree["id"]]
        if donnees["secours"] == entree["id"]:
            donnees["secours"] = None
        relais = None
        if donnees["active"] == entree["id"]:
            donnees["active"] = donnees["secours"] or (donnees["cles"][0]["id"] if donnees["cles"] else None)
            if donnees["secours"] == donnees["active"]:
                donnees["secours"] = None
            if donnees["active"]:
                relais = _publique(_trouver(donnees, donnees["active"]), donnees)
        if donnees["cles"]:
            _enregistrer(donnees)
        else:
            secrets_locaux.effacer(NOM_SECRET)
        return relais
