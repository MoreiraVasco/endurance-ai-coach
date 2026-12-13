"""
Connexions saisies depuis le site (fenêtre ⚙ « Connexions ») : IA du coach (Gemini, GPT, Claude, Mistral, OpenRouter,
tout service compatible OpenAI) et IA locale.

Plusieurs connexions nommées peuvent être enregistrées ; une seule sert à la fois et une autre peut être désignée en
secours (core.connexions_ia). Les clés sont gardées sur ce PC, chiffrées avec le compte Windows : pas besoin de fichier
.env. Une clé GEMINI_API_KEY présente dans un fichier .env n'est utilisée que si aucune IA n'est enregistrée sur le
site ; elle peut être ajoutée à la liste en un clic. Aucune route ne renvoie de clé : seulement ses 4 derniers
caractères.

Le compte Garmin, lui, se connecte depuis la fenêtre ⌚ Montre (routers/montre.py).
"""
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import config
from core import connexions_ia, securite
from services import fournisseurs_ia, gemini_client, ia_client


def exiger_meme_origine(request: Request) -> None:
    """
    Refuse une modification envoyée depuis un autre site ouvert dans le navigateur : seules les pages de
    l'application peuvent enregistrer une clé ou connecter un compte.
    """
    # Le middleware de app.py applique déjà ce contrôle à toute l'API ; il reste ici en seconde barrière.
    message = securite.refus_origine(request.method, request.headers)
    if message:
        raise HTTPException(status_code=403, detail=message)


router = APIRouter(
    prefix="/api/connexions",
    tags=["Connexions"],
    dependencies=[Depends(exiger_meme_origine)],
)


# Sans contrainte de longueur ni de valeur ici : une erreur de validation renverrait la clé saisie.
class IaInput(BaseModel):
    fournisseur: str = "gemini"
    cle: str = ""
    adresse: str = ""


class AjoutIaInput(IaInput):
    modele: str = ""
    nom: str = ""


class ModificationIaInput(BaseModel):
    nom: str | None = None
    modele: str | None = None


def _etat_connexions() -> dict:
    liste = connexions_ia.lister()
    cle_env = gemini_client.cle_env_gemini()
    return {
        "ia": {
            "configuree": bool(liste["cles"] or cle_env),
            "source": "application" if liste["cles"] else ("env" if cle_env else None),
            "active": liste["active"],
            "secours": liste["secours"],
            "cles": liste["cles"],
            "nb_cles_max": connexions_ia.NB_CLES_MAX,
            "fournisseurs": fournisseurs_ia.catalogue_public(),
            "modele_gemini": config.GEMINI_MODEL,  # modèle d'une connexion Gemini laissée en automatique
            "env": {
                "presente": bool(cle_env),
                "apercu": connexions_ia.apercu_cle(cle_env) or None,
                "importee": bool(cle_env) and connexions_ia.nom_de(cle_env) is not None,
            },
        },
    }


def _erreur(exc: Exception) -> HTTPException:
    if isinstance(exc, connexions_ia.CleIntrouvable):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, gemini_client.ErreurIA):
        return HTTPException(status_code=502, detail=str(exc))
    if isinstance(exc, OSError):
        return HTTPException(status_code=500, detail=f"Connexions impossibles à enregistrer sur ce PC : {exc.strerror or exc}")
    return HTTPException(status_code=500, detail=f"Erreur inattendue ({type(exc).__name__}).")


def _connexion_saisie(saisie: IaInput, modele: str = "") -> dict:
    """Saisie contrôlée, sous la forme attendue par services.fournisseurs_ia."""
    cle, adresse = fournisseurs_ia.controler_saisie(saisie.fournisseur, saisie.cle, saisie.adresse)
    return {"fournisseur": saisie.fournisseur, "cle": cle, "adresse": adresse, "modele": modele, "protocole": None}


@router.get("")
def lire_connexions():
    """État des connexions (lecture locale, aucun appel à une IA)."""
    return _etat_connexions()


@router.post("/ia/modeles")
async def lister_modeles(saisie: IaInput):
    """Vérifie une clé ou une adresse et liste ses modèles, sans rien enregistrer ni générer."""
    try:
        return await asyncio.to_thread(fournisseurs_ia.lister_modeles, _connexion_saisie(saisie))
    except Exception as e:
        raise _erreur(e)


@router.post("/ia/cles")
async def ajouter_ia(saisie: AjoutIaInput):
    """
    Vérifie la clé ou l'adresse (liste des modèles, sans génération) puis ajoute la connexion. Elle devient l'IA
    utilisée seulement si aucune ne l'était.
    """
    try:
        connexion = _connexion_saisie(saisie, saisie.modele.strip())
        if not connexion["modele"] and connexion["fournisseur"] != "gemini":
            raise ValueError("Choisis un modèle.")
        identite = {k: connexion[k] for k in ("fournisseur", "modele", "adresse")}
        connexions_ia.controler_ajout(connexion["cle"], saisie.nom, **identite)  # avant d'interroger le service
        verif = await asyncio.to_thread(fournisseurs_ia.lister_modeles, connexion)
        connexion["protocole"] = verif["protocole"] if verif["verifiee"] else None
        avertissement = await asyncio.to_thread(fournisseurs_ia.avertissement_modele, connexion) if verif["verifiee"] else ""
        nom_defaut = None if connexion["fournisseur"] == "gemini" else fournisseurs_ia.libelle_court(connexion["fournisseur"])
        entree = await asyncio.to_thread(
            connexions_ia.ajouter, connexion["cle"], saisie.nom, verif["verifiee"], **identite,
            protocole=connexion["protocole"], nom_defaut=nom_defaut,
        )
    except Exception as e:
        raise _erreur(e)
    print(f"[Connexions] IA « {entree['nom']} » ({entree['fournisseur']}) ajoutée depuis le site.", flush=True)
    return {**_etat_connexions(), "cle": entree, "verifiee": verif["verifiee"], "message": verif["message"],
            "avertissement": avertissement}


@router.post("/ia/cles/{id_cle}/activer")
def activer_ia(id_cle: str):
    """Passe sur cette IA : elle sert dès la prochaine génération."""
    try:
        entree = connexions_ia.activer(id_cle)
    except Exception as e:
        raise _erreur(e)
    print(f"[Connexions] IA utilisée désormais : « {entree['nom']} ».", flush=True)
    return {**_etat_connexions(), "cle": entree}


@router.post("/ia/cles/{id_cle}/secours")
def definir_secours(id_cle: str):
    """Cette IA prendra le relais quand celle utilisée est en panne, saturée ou à court de quota."""
    try:
        connexions_ia.definir_secours(id_cle)
    except Exception as e:
        raise _erreur(e)
    return _etat_connexions()


@router.delete("/ia/secours")
def retirer_secours():
    """Plus aucune IA de secours."""
    try:
        connexions_ia.definir_secours(None)
    except Exception as e:
        raise _erreur(e)
    return _etat_connexions()


@router.post("/ia/cles/{id_cle}/essayer")
async def essayer_ia(id_cle: str):
    """Petite génération réelle (compte pour une requête) : l'IA répond-elle au bon format, et à quelle vitesse ?"""
    try:
        return await asyncio.to_thread(ia_client.essayer, id_cle)
    except Exception as e:
        raise _erreur(e)


@router.get("/ia/cles/{id_cle}/modeles")
async def lister_modeles_enregistree(id_cle: str):
    """Modèles d'une connexion déjà enregistrée, pour en changer."""
    try:
        return await asyncio.to_thread(fournisseurs_ia.lister_modeles, connexions_ia.lire(id_cle))
    except Exception as e:
        raise _erreur(e)


@router.patch("/ia/cles/{id_cle}")
async def modifier_ia(id_cle: str, saisie: ModificationIaInput):
    """Change le nom ou le modèle d'une connexion."""
    try:
        entree = connexions_ia.modifier(id_cle, saisie.nom, saisie.modele)
        avertissement = ""
        if saisie.modele:
            avertissement = await asyncio.to_thread(fournisseurs_ia.avertissement_modele, connexions_ia.lire(id_cle))
    except Exception as e:
        raise _erreur(e)
    return {**_etat_connexions(), "cle": entree, "avertissement": avertissement}


@router.delete("/ia/cles/{id_cle}")
def supprimer_ia(id_cle: str):
    """Supprime une connexion ; si c'était l'IA utilisée, une autre prend le relais (« relais »)."""
    try:
        relais = connexions_ia.supprimer(id_cle)
    except Exception as e:
        raise _erreur(e)
    print("[Connexions] IA supprimée de ce PC.", flush=True)
    return {**_etat_connexions(), "relais": relais}


@router.post("/ia/importer-env")
def importer_cle_env():
    """
    Ajoute à la liste la clé GEMINI_API_KEY du fichier .env, sans passer par l'interface (elle n'est pas revérifiée :
    c'est la clé déjà utilisée). Le fichier .env peut ensuite être supprimé.
    """
    cle = gemini_client.cle_env_gemini()
    if not cle:
        raise HTTPException(status_code=400, detail="Aucune clé GEMINI_API_KEY dans le fichier .env.")
    try:
        entree = connexions_ia.ajouter(cle, "Clé du fichier .env", None)
    except Exception as e:
        raise _erreur(e)
    print("[Connexions] Clé API Gemini du fichier .env ajoutée à la liste.", flush=True)
    return {**_etat_connexions(), "cle": entree}
