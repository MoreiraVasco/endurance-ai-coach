"""Garde-fou : semaine du macro complétée (séances faciles allongées) — base d'exemple, aucun appel réseau."""
import os
import sys
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("allongement")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

from core.database import get_connection  # noqa: E402
from core.repo_profils import get_profil_athlete, get_profil_entrainement_actif  # noqa: E402
import core.utils as utils  # noqa: E402,PLC0415
import services.garde_fous as gf  # noqa: E402,PLC0415
import services.garde_fous_charge as gfc  # noqa: E402,PLC0415

with get_connection() as conn:
    PROFIL = get_profil_entrainement_actif(conn)
    ATHLETE = get_profil_athlete(conn)


def verifier(nom, condition, detail=""):
    banc.verifier(condition, nom, detail)



def seance(jour, disc, duree, km=0.0, intensite="Z2 Endurance", contenu="Endurance continue."):
    return {"jour": jour, "discipline": disc, "duree_min": duree, "distance_km": km, "volume": "", "intensite": intensite,
            "cible_cardio_allure": "", "contenu": contenu, "nutrition": ""}


SEMAINE = [
    seance("Lundi", "Natation", 45, 1.8),
    seance("Mardi", "Course à pied", 50, 9.0, "Seuil", "3 x 10 min au seuil"),
    seance("Mercredi", "Vélo", 90, 30.0),
    seance("Jeudi", "Natation", 50, 2.0),
    seance("Jeudi", "Renforcement", 60),
    seance("Vendredi", "Course à pied", 45, 8.0),
    seance("Samedi", "Vélo", 180, 80.0),
    seance("Dimanche", "Course à pied", 80, 14.0),
]
LUNDI = EXEMPLE["lundi_s01"] + timedelta(weeks=4)  # S05 du plan : ni objectif ni course


def generer(seances, enveloppe, profil=None, lundi=LUNDI):
    journal = []
    res = gf.normaliser_et_valider_seances_semaine(
        seances_brutes=[dict(s) for s in seances], profil_entrainement=profil or PROFIL, profil_athlete=ATHLETE,
        lundi_semaine=lundi, completer_jours_repos=True, journal=journal, enveloppe=enveloppe)
    return res, journal


def endurance(res):
    return sum(int(s["duree_min"]) for s in res if utils.canoniser_discipline(s["discipline"]) in gfc.DISCIPLINES_VOLUME_ENDURANCE)


base, _ = generer(SEMAINE, {"volume_min": 0, "phase": "Développement (Build)"})
v0 = endurance(base)
print("volume d'endurance de la semaine :", v0)

# 1. Semaine à ~85 % : complétée jusqu'au volume visé
cible = int(v0 / 0.85)
res, journal = generer(SEMAINE, {"volume_min": cible, "phase": "Développement (Build)", "source": "structure de saison, S06",
                                 "allonger_sous": True})
v1 = endurance(res)
verifier("semaine à 85 % complétée à ±5 min du volume visé", abs(v1 - cible) <= 5, f"{v1} pour {cible}")
avant = {(s["jour"], utils.canoniser_discipline(s["discipline"])): int(s["duree_min"]) for s in base}
apres = {(s["jour"], utils.canoniser_discipline(s["discipline"])): int(s["duree_min"]) for s in res}
verifier("aucune séance allongée de plus d'un quart",
         all(apres[k] <= int(avant[k] * 1.25) for k in avant), str({k: (avant[k], apres[k]) for k in avant}))
seuil = next(s for s in res if "Seuil" in (s.get("intensite") or ""))
renfo = next(s for s in res if utils.canoniser_discipline(s["discipline"]) == "renfo")
verifier("séance intense et renfo inchangés", int(seuil["duree_min"]) == 50 and int(renfo["duree_min"]) == 60,
         f"{seuil['duree_min']} {renfo['duree_min']}")
velo = next(s for s in res if s["jour"] == "Samedi")
verifier("sortie longue vélo : distance et consigne suivent", velo["distance_km"] > 80.0 and velo["consignes"].startswith(
    "[Volume de la semaine] Séance allongée de 3h00"), f"{velo['distance_km']} {velo['consignes'][:80]}")
nat = next(s for s in res if s["jour"] == "Lundi")
verifier("natation : distance en mètres recalculée", nat["distance_cible"].endswith(" m") and nat["duree_min"] > 45,
         f"{nat['distance_cible']} {nat['duree_min']}")
note = next((n for n in journal if "allongée" in n), "")
verifier("journal : allongements notés", "plus de 5 % en dessous" in note and "Samedi — Vélo de 3h00" in note, note)
print("   ", note)

# 2. Semaine à 97 % : rien ne bouge
res, journal = generer(SEMAINE, {"volume_min": int(v0 / 0.97), "phase": "Développement (Build)", "allonger_sous": True})
verifier("semaine à 97 % inchangée", endurance(res) == v0 and not any("allongée" in n for n in journal))

# 3. Semaine trop chargée : toujours raccourcie
res, journal = generer(SEMAINE, {"volume_min": int(v0 / 1.25), "phase": "Développement (Build)", "allonger_sous": True})
verifier("semaine à 125 % raccourcie comme avant", endurance(res) <= int(int(v0 / 1.25) * 1.1) + 5
         and any("raccourcie" in n for n in journal), str(endurance(res)))

# 4. Coach hebdo (sans allonger_sous) : jamais allongée, simple signalement
res, journal = generer(SEMAINE, {"volume_min": cible, "phase": "Développement (Build)", "signaler_sous": True})
verifier("hebdo : pas d'allongement, signalement", endurance(res) == v0 and any("de moins" in n for n in journal), str(journal))

# 5. Plafonds du profil hors IA auto : vélo 3h10, course 15 km
profil_plafonds = {**PROFIL, "sortie_longue_ia_auto_velo": False, "sortie_longue_ia_auto_course": False,
                   "sortie_longue_ia_auto": False, "duree_max_sortie_longue_velo": 190, "distance_max_sortie_longue_cap": 15.0}
res, journal = generer(SEMAINE, {"volume_min": int(v0 / 0.80), "phase": "Développement (Build)", "allonger_sous": True},
                       profil_plafonds)
velo = next(s for s in res if s["jour"] == "Samedi")
cap = next(s for s in res if s["jour"] == "Dimanche")
verifier("plafond vélo 3h10 respecté", int(velo["duree_min"]) <= 190, str(velo["duree_min"]))
verifier("plafond course 15 km respecté", float(cap["distance_km"]) <= 15.0 + 1e-9, str(cap["distance_km"]))
verifier("manque restant signalé si les plafonds bloquent", any("encore environ" in n for n in journal) or
         endurance(res) >= int(v0 / 0.80) * 0.95, str(journal))

# 6. Semaine de la course principale : volume non contrôlé
lundi_course = EXEMPLE["date_course"] - timedelta(days=EXEMPLE["date_course"].weekday())
res, journal = generer(SEMAINE, {"volume_min": 2000, "phase": "Compétition — semaine de course", "allonger_sous": True},
                       lundi=lundi_course)
verifier("semaine de course : aucun allongement", not any("allongée" in n for n in journal))

# 7. Jours encadrant un objectif intermédiaire : jamais allongés
profil_obj = {**PROFIL, "objectifs_intermediaires": [{"nom": "10 km test", "date": str(LUNDI + timedelta(days=5)), "sport": "course",
                                                      "distance": "10 km", "niveau": 2, "objectif": ""}]}
res, journal = generer(SEMAINE, {"volume_min": int(v0 / 0.80), "phase": "Développement (Build)", "allonger_sous": True},
                       profil_obj)
vendredi = [s for s in res if s["jour"] == "Vendredi"]  # veille du 10 km du samedi
dimanche = [s for s in res if s["jour"] == "Dimanche"]  # lendemain
verifier("veille et lendemain de l'objectif non allongés",
         all("allongée" not in (s.get("consignes") or "") for s in vendredi + dimanche),
         str([(s["discipline"], s["duree_min"]) for s in vendredi + dimanche]))
verifier("semaine d'un objectif niveau 2 : aucun allongement", not any("allongée" in (s.get("consignes") or "") for s in res))
profil_obj1 = {**PROFIL, "objectifs_intermediaires": [{**profil_obj["objectifs_intermediaires"][0], "niveau": 1}]}
res, journal = generer(SEMAINE, {"volume_min": int(v0 / 0.80), "phase": "Développement (Build)", "allonger_sous": True},
                       profil_obj1)
verifier("semaine d'un objectif niveau 1 (course d'entraînement) : allongement maintenu",
         any("allongée" in (s.get("consignes") or "") for s in res))
banc.terminer()
