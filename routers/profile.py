from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from core.database import get_connection
from core.formats_epreuve import FORMAT_PAR_DEFAUT
from core.repo_profils import (
    activer_profil_entrainement,
    creer_profil_entrainement,
    get_profil_athlete,
    get_profil_entrainement_actif,
    lister_profils_entrainement,
    modifier_profil_entrainement,
    sauvegarder_profil_athlete,
    supprimer_profil_entrainement,
)
from services.metrics_service import (
    calculer_z2_automatique,
    recalculer_temps_z2_activites,
)
from services.profil_performance import enregistrer_avis_athlete, evaluer_athlete
from services.seuils_auto import appliquer_seuils_auto, estimer_seuils_auto

router = APIRouter(prefix="/api", tags=["Profils & Seuils"])


class ProfilAthleteInput(BaseModel):
    poids_kg: float = Field(..., ge=35.0, le=200.0)
    ftp_velo_w: int = Field(..., ge=50, le=600)
    allure_seuil_cap: str = Field(..., min_length=3, max_length=10)
    css_natation: str = Field(..., min_length=3, max_length=10)
    plafond_z2_bpm: int = Field(..., ge=100, le=200)
    z2_auto: bool = False
    seuil_cap_auto: bool = False
    ftp_auto: bool = False
    css_auto: bool = False


class ForcesFaiblessesInput(BaseModel):
    """Avis de l'athlète par qualité ({"course.vma": "fort"}) ; une qualité absente suit la mesure de la montre."""
    avis: dict[str, Literal["fort", "moyen", "faible"]] = Field(default_factory=dict, max_length=40)


class ObjectifIntermediaireInput(BaseModel):
    """Course pendant la préparation, avec le niveau d'envie de performer (1 = plaisir, 2 = bien performer, 3 = à fond)."""
    nom: str = Field("", max_length=120)
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    sport: Literal["course", "velo", "natation", "triathlon"] = "course"
    distance: str = Field("", max_length=60)
    niveau: int = Field(2, ge=1, le=3)
    objectif: str = Field("", max_length=160)


class ProfilEntrainementInput(BaseModel):
    nom_profil: str = Field(..., min_length=1, max_length=120)
    nom_competition: str = Field("", max_length=160)
    date_competition: str = Field("", max_length=20)
    format_epreuve: str = Field(FORMAT_PAR_DEFAUT, max_length=120)
    objectif_principal: str = Field("", max_length=250)
    objectif_chrono: str = Field("", max_length=80)
    nb_natation: int = Field(2, ge=0, le=14)
    nb_velo: int = Field(3, ge=0, le=14)
    nb_course: int = Field(3, ge=0, le=14)
    nb_renfo: int = Field(1, ge=0, le=14)
    quotas_ia_auto: bool | None = None
    quotas_ia_auto_natation: bool = False
    quotas_ia_auto_velo: bool = False
    quotas_ia_auto_course: bool = False
    quotas_ia_auto_renfo: bool = False
    volume_hebdo_cible_h: float = Field(10.5, ge=0.5, le=45.0)
    duree_max_sortie_longue_velo: int = Field(240, ge=0, le=720)
    distance_max_sortie_longue_cap: float = Field(24.0, ge=0.0, le=100.0)
    sortie_longue_ia_auto: bool | None = None
    sortie_longue_ia_auto_velo: bool = False
    sortie_longue_ia_auto_course: bool = False
    jours_fixes: dict[str, list[str]] = Field(default_factory=dict)
    # Moment de la journée des jours fixes : {"natation": {"Lundi": "matin"}} ; None (champ absent) : réglage conservé
    moments_fixes: dict[str, dict[str, Literal["matin", "midi", "soir"]]] | None = None
    jours_repos: list[str] = Field(default_factory=list)
    regles_agencement: list[str] = Field(default_factory=list)
    materiel_disponible: str = Field("", max_length=600)
    consignes_specifiques: str = Field("", max_length=1500)
    # None (champ absent) : les objectifs intermédiaires déjà enregistrés sont conservés
    objectifs_intermediaires: list[ObjectifIntermediaireInput] | None = Field(None, max_length=20)
    # Montée du volume jusqu'au pic ; None (champ absent) : réglage déjà enregistré conservé
    montee_volume: Literal["reguliere", "rapide"] | None = None
    activer: bool = True


# ==============================================================================
# ROUTES PROFILS D'ENTRAÎNEMENT & OBJECTIFS (MULTI-PROFILS COMMUTABLES)
# ==============================================================================


@router.get("/profils")
def api_lister_profils():
    with get_connection() as conn:
        profils = lister_profils_entrainement(conn)
        actif = get_profil_entrainement_actif(conn)
    return {"profils": profils, "profil_actif": actif}


@router.post("/profils")
def api_creer_profil(payload: ProfilEntrainementInput):
    try:
        with get_connection() as conn:
            data = payload.model_dump()
            activer = bool(data.pop("activer", True))
            cree = creer_profil_entrainement(conn, data, activer=activer)
            profils = lister_profils_entrainement(conn)
            actif = get_profil_entrainement_actif(conn)
        return {
            "status": "ok",
            "profil": cree,
            "profil_actif": actif,
            "profils": profils,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/profils/{profil_id}")
def api_modifier_profil(profil_id: int, payload: ProfilEntrainementInput):
    try:
        with get_connection() as conn:
            data = payload.model_dump()
            data["est_actif"] = bool(data.pop("activer", False))
            modifie = modifier_profil_entrainement(conn, profil_id, data)
            if not modifie:
                raise HTTPException(status_code=404, detail="Profil d'entraînement introuvable.")
            profils = lister_profils_entrainement(conn)
            actif = get_profil_entrainement_actif(conn)
        return {
            "status": "ok",
            "profil": modifie,
            "profil_actif": actif,
            "profils": profils,
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/profils/{profil_id}")
def api_supprimer_profil(profil_id: int):
    try:
        with get_connection() as conn:
            supprime = supprimer_profil_entrainement(conn, profil_id)
            if not supprime:
                raise HTTPException(status_code=404, detail="Profil d'entraînement introuvable.")
            profils = lister_profils_entrainement(conn)
            actif = get_profil_entrainement_actif(conn)
        return {
            "status": "ok",
            "profil_actif": actif,
            "profils": profils,
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/profils/{profil_id}/activer")
def api_activer_profil(profil_id: int):
    try:
        with get_connection() as conn:
            active = activer_profil_entrainement(conn, profil_id)
            if not active:
                raise HTTPException(status_code=404, detail="Profil d'entraînement introuvable.")
            profils = lister_profils_entrainement(conn)
        return {
            "status": "ok",
            "profil_actif": active,
            "profils": profils,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==============================================================================
# ROUTES PROFIL PHYSIOLOGIQUE (SEUILS & ZONES)
# ==============================================================================


@router.get("/profil")
def lire_profil():
    with get_connection() as conn:
        return get_profil_athlete(conn)


@router.put("/profil")
def mettre_a_jour_profil(payload: ProfilAthleteInput):
    try:
        with get_connection() as conn:
            sauvegarder_profil_athlete(conn, payload.model_dump())
            # Seuils en calcul automatique : la valeur des séances remplace celle du formulaire
            calcul = appliquer_seuils_auto(conn)
            profil = get_profil_athlete(conn)
        return {"status": "ok", "profil": profil, "seuils_auto": calcul}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/forces-faiblesses")
def lire_forces_faiblesses():
    with get_connection() as conn:
        return evaluer_athlete(conn, get_profil_entrainement_actif(conn))


@router.put("/forces-faiblesses")
def enregistrer_forces_faiblesses(payload: ForcesFaiblessesInput):
    with get_connection() as conn:
        enregistrer_avis_athlete(conn, payload.avis)
        return evaluer_athlete(conn, get_profil_entrainement_actif(conn))


@router.get("/profil/seuils-auto")
def lire_seuils_auto():
    """Seuils que donnent les séances des 12 dernières semaines, cochés ou non, avec la preuve ou la raison."""
    with get_connection() as conn:
        return estimer_seuils_auto(conn)


@router.post("/profil/recalculer-z2-auto")
def recalculer_z2_auto_endpoint():
    try:
        with get_connection() as conn:
            estimation = calculer_z2_automatique(conn)
            nouveau_z2 = estimation["plafond_z2_bpm"]
            conn.execute(
                "UPDATE profil_athlete SET plafond_z2_bpm = ?, z2_auto = 1, date_maj = ? WHERE id = 1",
                (nouveau_z2, datetime.now().strftime("%Y-%m-%d %H:%M")),
            )
            nb_acts = recalculer_temps_z2_activites(conn, nouveau_z2)
            seuils = appliquer_seuils_auto(conn)
            profil = get_profil_athlete(conn)
        return {
            "status": "ok",
            "calcul": estimation,
            "seuils_auto": seuils,
            "seances_recalculees": nb_acts,
            "profil": profil,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))