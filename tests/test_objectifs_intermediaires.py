"""
Objectifs intermédiaires (courses pendant la préparation) dans le garde-fou commun des coachs
(services/garde_fous.normaliser_et_valider_seances_semaine, services/objectifs_intermediaires.py) : séance de course posée le jour J, jour réservé,
veille et lendemain encadrés selon le niveau, blessure, estimations de durée, section du prompt, route du coach.
Règles : README, section « Objectifs intermédiaires ». Aucun appel réseau.
"""
import contextlib
import copy
import io
import json
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("objectifs_intermediaires")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

import routers.coach as r_coach  # noqa: E402
import services.coach_unifier as cu  # noqa: E402
import core.utils as utils  # noqa: E402,PLC0415
import services.objectifs_intermediaires as oi  # noqa: E402,PLC0415
import services.garde_fous as gf  # noqa: E402,PLC0415
import services.prompts as prompts  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repo_profils import get_profil_entrainement_actif, modifier_profil_entrainement  # noqa: E402
from services.metrics_service import calculer_zones_physiologiques  # noqa: E402

verifier, egal = banc.verifier, banc.egal

LUNDI = date(2026, 12, 7)  # semaine du lundi 07/12 au dimanche 13/12/2026 (le garde-fou reçoit ce lundi)
PA = {"allure_seuil_cap_sec": 285, "css_natation_sec": 105, "plafond_z2_bpm": 152}
PA_Z = {**PA, "zones_calculees": calculer_zones_physiologiques(72, 240, 285, 105, 152)}


def jour(n: int) -> str:
    return (LUNDI + timedelta(days=n)).isoformat()


def profil(objectifs, **k):
    base = {"quotas_ia_auto": 0, "nb_natation": 2, "nb_velo": 2, "nb_course": 3, "nb_renfo": 1,
            "jours_repos": ["Vendredi"], "jours_fixes": {}, "sortie_longue_ia_auto": 1,
            "date_competition": "2027-05-08", "objectifs_intermediaires": objectifs}
    base.update(k)
    return base


def s(jour_fr, disc, duree=50, **k):
    return {"jour": jour_fr, "discipline": disc, "duree_min": duree, **k}


SEMAINE = [
    s("Lundi", "Natation", 50), s("Mardi", "Course à pied", 50, consignes="Fractionné 6x1000"),
    s("Mercredi", "Vélo", 90), s("Jeudi", "Course à pied", 45), s("Jeudi", "Renforcement", 30),
    s("Samedi", "Vélo", 270, distance_km=120, consignes="Sortie longue 4h30",
      etapes_garmin=[{"type_etape": "corps", "duree_sec": 16200}]),
    s("Dimanche", "Course à pied", 120, distance_km=22, consignes="Sortie longue"),
    s("Dimanche", "Natation", 40),
]
DIX_KM = {"nom": "10 km de Noël", "date": jour(6), "sport": "course", "distance": "10 km", "niveau": 2,
          "objectif": "sous 40 min"}


def cas(seances, prof, pa=PA, **kw):
    journal: list[str] = []
    res = gf.normaliser_et_valider_seances_semaine(copy.deepcopy(seances), prof, pa, lundi_semaine=LUNDI,
                                                    journal=journal, **kw)
    return [x for x in res if x["discipline"] != "Repos"], journal


def du_jour(res, jour_fr):
    return [x for x in res if x["jour"] == jour_fr]


def objectifs(res):
    return [x for x in res if "Objectif" in x["discipline"]]


def famille(x):
    return utils.canoniser_discipline(x["discipline"])


def resume(res):
    return [(x["jour"], x["discipline"], x["duree_min"]) for x in res]


banc.titre("G1 - 10 km niveau 2 le dimanche : course posée, quota course respecté, jour J réservé, veille plafonnée")
res, journal = cas(SEMAINE, profil([DIX_KM]))
obj = objectifs(res)
verifier(len(obj) == 1 and obj[0]["jour"] == "Dimanche" and obj[0]["discipline"] == "Course à pied — Objectif",
         "une séance « Course à pied — Objectif » le dimanche", resume(res))
egal("la séance objectif compte comme une course", famille(obj[0]) if obj else None, "course")
verifier(sum(famille(x) == "course" for x in res) <= 3, "quota de 3 courses respecté, objectif compris", resume(res))
egal("jour J réservé à la course (sortie longue et natation du dimanche retirées)",
     [x["discipline"] for x in du_jour(res, "Dimanche")], ["Course à pied — Objectif"])
veille = du_jour(res, "Samedi")
verifier(len(veille) <= 1 and all(x["duree_min"] <= 45 for x in veille), "veille : une séance facile de 45 min au plus",
         resume(veille))
verifier(obj and 35 <= obj[0]["duree_min"] <= 60, "durée de la course tirée du chrono (sous 40 min)", resume(obj))
verifier(journal, "corrections annoncées dans le journal du coach")

banc.titre("G2 - Gemini a déjà posé la course, avec stratégie et étapes : fusionnée, pas doublée")
sem = [x for x in SEMAINE if x["jour"] != "Dimanche"] + [
    s("Dimanche", "Course à pied — Objectif", 70, consignes="Départ 4:05/km, finir fort.", nutrition="Gel à 5 km",
      etapes_garmin=[{"type_etape": "echauffement", "duree_sec": 900}])]
res, _ = cas(sem, profil([DIX_KM]))
obj = objectifs(res)
egal("une seule séance objectif", len(obj), 1)
verifier(obj and "4:05/km" in obj[0]["consignes"] and obj[0]["nutrition"] == "Gel à 5 km",
         "stratégie et nutrition du coach gardées", obj)

banc.titre("G3 - Niveau 1 (plaisir) le samedi : course d'entraînement, ni veille ni lendemain encadrés")
sem = SEMAINE + [s("Samedi", "Course à pied", 40, consignes="Footing")]
res, _ = cas(sem, profil([{"nom": "Parkrun", "date": jour(5), "sport": "course", "distance": "5 km", "niveau": 1}]))
samedi = du_jour(res, "Samedi")
verifier(any("Objectif" in x["discipline"] for x in samedi), "course posée le samedi", resume(samedi))
verifier(any(x["discipline"] == "Vélo" and x["duree_min"] == 270 for x in samedi), "vélo du samedi gardé", resume(samedi))
egal("footing du samedi remplacé par la course", [x for x in samedi if x["discipline"] == "Course à pied"], [])
verifier(sum(famille(x) == "course" for x in res) <= 3, "la course compte dans le quota de 3 courses", resume(res))
verifier(any(x["discipline"] == "Natation" and x["duree_min"] == 40 for x in du_jour(res, "Dimanche")),
         "lendemain non encadré : natation du dimanche gardée telle quelle", resume(du_jour(res, "Dimanche")))

banc.titre("G4 - Niveau 3 le samedi : veille limitée, lendemain au repos complet")
res, _ = cas(SEMAINE, profil([{"nom": "Semi de Noël", "date": jour(5), "sport": "course", "distance": "Semi-marathon",
                               "niveau": 3}]))
egal("lendemain (dimanche) : repos complet", du_jour(res, "Dimanche"), [])
verifier(all(x["duree_min"] <= 30 for x in du_jour(res, "Vendredi")), "veille : 30 min au plus",
         resume(du_jour(res, "Vendredi")))
egal("jour J réservé à la course", [x["discipline"] for x in du_jour(res, "Samedi")], ["Course à pied — Objectif"])

banc.titre("G5 - Course le lundi suivant (niveau 2) : seul le dimanche (veille) est encadré")
res, _ = cas(SEMAINE, profil([{"nom": "10 km du lundi", "date": jour(7), "sport": "course", "distance": "10 km",
                               "niveau": 2}]))
egal("pas de course cette semaine", objectifs(res), [])
dimanche = du_jour(res, "Dimanche")
verifier(len(dimanche) <= 1 and all(x["duree_min"] <= 45 for x in dimanche), "dimanche (veille) : une séance de 45 min au plus",
         resume(dimanche))
verifier(any(x["discipline"] == "Vélo" and x["duree_min"] == 270 for x in du_jour(res, "Samedi")),
         "samedi non concerné : sortie vélo gardée")

banc.titre("G6 - Course le dimanche précédent (niveau 3) : lundi (lendemain) au repos")
res, _ = cas(SEMAINE, profil([{"nom": "Marathon", "date": jour(-1), "sport": "course", "distance": "marathon", "niveau": 3}]))
egal("lundi : repos complet", du_jour(res, "Lundi"), [])

banc.titre("G7 - Blessure (course à éviter) : l'objectif course n'est pas programmé")
res, _ = cas(SEMAINE, profil([DIX_KM]), disciplines_a_eviter=["course"], motif_eviction="blessure déclarée, discipline à éviter")
egal("aucune séance objectif", objectifs(res), [])
egal("aucune course", [x for x in res if famille(x) == "course"], [])

banc.titre("G8 - Triathlon S niveau 1 le dimanche : jour réservé à la course multisport")
res, _ = cas(SEMAINE, profil([{"nom": "Tri de Noël", "date": jour(6), "sport": "triathlon", "distance": "S", "niveau": 1}]))
egal("dimanche : seulement la compétition", [x["discipline"] for x in du_jour(res, "Dimanche")],
     ["Compétition — Objectif intermédiaire"])

banc.titre("G9 - Objectif le jour de la compétition principale : ignoré")
res, _ = cas(SEMAINE[:3], profil([{"nom": "Doublon", "date": jour(6), "sport": "course", "niveau": 2}],
                                 date_competition=jour(6), format_epreuve="Triathlon longue distance (3,8 / 180 / 42,2 km)"))
egal("pas de séance d'objectif intermédiaire", objectifs(res), [])

banc.titre("G10 - Course un jour de repos obligatoire (vendredi) : maintenue, rien d'autre ce jour-là")
sem = SEMAINE + [s("Vendredi", "Vélo", 60, consignes="posé sur le jour de repos")]
res, _ = cas(sem, profil([{"nom": "Corrida", "date": jour(4), "sport": "course", "distance": "10 km", "niveau": 2}]))
egal("vendredi : seulement la course", [x["discipline"] for x in du_jour(res, "Vendredi")], ["Course à pied — Objectif"])

banc.titre("G11 - Sans objectif : résultat identique à un profil sans le champ")
a, _ = cas(SEMAINE, profil([]))
b, _ = cas(SEMAINE, {k: v for k, v in profil([]).items() if k != "objectifs_intermediaires"})
verifier(a == b, "liste vide = champ absent")

banc.titre("G12 - Estimation de la durée et de la distance d'une course")
for o, duree_attendue in (
    ({"sport": "course", "distance": "10 km", "objectif": "sous 40 min"}, 40),
    ({"sport": "course", "distance": "Semi-marathon", "objectif": "1h25"}, 85),
    ({"sport": "course", "distance": "marathon", "objectif": "sub 3h"}, 180),
    ({"sport": "course", "distance": "42,2 km", "objectif": "3:05:00"}, 185),
):
    duree, km = oi.estimer_duree_objectif(o, PA)
    egal(f"chrono lu : {o['distance']} « {o['objectif']} »", duree, duree_attendue)
for o, km_min, km_max in (
    ({"sport": "course", "distance": "10 km", "objectif": ""}, 10, 10),
    ({"sport": "velo", "distance": "110 km", "objectif": ""}, 110, 110),
    ({"sport": "natation", "distance": "1 500 m", "objectif": ""}, 1.5, 1.5),
    ({"sport": "triathlon", "distance": "70.3", "objectif": ""}, 100, 125),
    ({"sport": "triathlon", "distance": "M", "objectif": ""}, 45, 60),
):
    duree, km = oi.estimer_duree_objectif(o, PA)
    verifier(km_min <= km <= km_max and duree >= 10 and duree % 5 == 0,
             f"estimation sans chrono : {o['sport']} {o['distance']}", (duree, km))
duree, km = oi.estimer_duree_objectif({"sport": "course", "distance": "", "objectif": ""}, PA)
verifier(duree >= 10, "distance inconnue : une durée par défaut", (duree, km))

banc.titre("G13 à G18 - Veille et lendemain : séance gardée rendue courte et facile")
res, _ = cas(SEMAINE, profil([DIX_KM]), PA_Z)
velo = [x for x in du_jour(res, "Samedi") if x["discipline"] == "Vélo"]
verifier(velo and velo[0]["duree_min"] <= 45 and "4h30" not in velo[0]["consignes"]
         and sum(e.get("duree_sec") or 0 for e in velo[0]["etapes_garmin"]) <= 45 * 60,
         "G13 veille : sortie longue 4h30 raccourcie, consignes et étapes à l'échelle", velo)

sans_jeudi_cap = [x for x in SEMAINE if not (x["jour"] == "Jeudi" and x["discipline"] == "Course à pied")]
sem = [x for x in sans_jeudi_cap if x["jour"] != "Samedi"] + [
    s("Samedi", "Course à pied", 40, intensite="VMA", cible_cardio_allure="Z5 3:30/km", consignes="8x400 m VMA",
      etapes_garmin=[{"type_etape": "repetition", "repetitions": 8, "etapes": [{"type_etape": "corps", "distance_m": 400}]}])]
res, _ = cas(sem, profil([DIX_KM]), PA_Z)
cap = [x for x in du_jour(res, "Samedi") if x["discipline"] == "Course à pied"]
verifier(cap and "VMA" not in cap[0]["intensite"] and "Z5" not in cap[0]["cible_cardio_allure"]
         and len(cap[0]["etapes_garmin"]) == 1, "G14 veille : fractionné rendu facile, étape unique", cap)

sem = [x for x in sans_jeudi_cap if x["jour"] != "Samedi"] + [
    s("Samedi", "Course à pied", 30, consignes="Footing souple + 4 lignes droites, veille de course")]
res, _ = cas(sem, profil([DIX_KM]), PA_Z)
cap = [x for x in du_jour(res, "Samedi") if x["discipline"] == "Course à pied"]
verifier(cap and "Footing souple + 4 lignes droites, veille de course" in cap[0]["consignes"],
         "G15 veille : footing facile déjà court, consignes du coach gardées", cap)

sem = [x for x in SEMAINE if x["discipline"] != "Renforcement"] + [
    s("Samedi", "Renforcement", 30, consignes="3x15 squats, gainage 3x45 s")]
res, _ = cas(sem, profil([DIX_KM]), PA_Z)
samedi = du_jour(res, "Samedi")
verifier([x["discipline"] for x in samedi] == ["Renforcement"] and "squats" in samedi[0]["consignes"],
         "G16 veille : seul le renfo est gardé, en léger, exercices conservés", resume(samedi))

DIX_KM_AVANT = {**DIX_KM, "date": jour(-1)}
sem = [x for x in SEMAINE if x["jour"] not in ("Lundi", "Mardi")] + [
    s("Lundi", "Course à pied", 50, intensite="Tempo Z3", consignes="3x10 min tempo")]
res, _ = cas(sem, profil([DIX_KM_AVANT]), PA_Z)
lundi = du_jour(res, "Lundi")
verifier(len(lundi) == 1 and lundi[0]["duree_min"] <= 60 and "Z3" not in lundi[0]["intensite"]
         and len(lundi[0]["etapes_garmin"]) <= 1, "G17 lendemain : tempo transformé en récupération facile", lundi)

sem = [x for x in SEMAINE if x["jour"] != "Lundi"] + [
    s("Lundi", "Natation", 40, distance_km=1.8, consignes="3x400 m seuil CSS")]
res, _ = cas(sem, profil([DIX_KM_AVANT]), PA_Z)
lundi = du_jour(res, "Lundi")
verifier(len(lundi) == 1 and lundi[0]["discipline"] == "Natation" and "seuil" not in lundi[0]["consignes"].lower(),
         "G18 lendemain : natation au seuil rendue facile", lundi)

banc.titre("G19 - Volume affiché de la séance objectif")
x = oi._seance_objectif_intermediaire({**DIX_KM, "jour": "Dimanche", "sport_canon": None, "base": None}, PA)
verifier("10" in x["volume"] and "km" in x["volume"], "10 km affiché", x["volume"])
x = oi._seance_objectif_intermediaire({**DIX_KM, "sport": "triathlon", "distance": "70.3", "objectif": "",
                                       "jour": "Dimanche", "sport_canon": None, "base": None}, PA)
verifier(x["duree_min"] >= 240, "triathlon 70.3 : durée de course réaliste", (x["volume"], x["duree_min"]))

banc.titre("P1 - Section « objectifs intermédiaires » du prompt")
auj = date.today()
objs = [{"nom": "10 km de Noël", "date": (auj + timedelta(days=6)).isoformat(), "sport": "course", "distance": "10 km",
         "niveau": 2, "objectif": "sous 40 min"},
        {"nom": "Semi de Paris", "date": (auj + timedelta(days=90)).isoformat(), "sport": "course",
         "distance": "Semi-marathon", "niveau": 3},
        {"nom": "Cross ancien", "date": (auj - timedelta(days=40)).isoformat(), "sport": "course", "niveau": 1},
        {"nom": "Parkrun", "date": (auj - timedelta(days=7)).isoformat(), "sport": "course", "distance": "5 km",
         "niveau": 1}]
p = profil(objs, nom_profil="Test", nom_competition="Triathlon", format_epreuve="Triathlon longue distance",
           date_competition=(auj + timedelta(days=150)).isoformat())
cadre = cu.formater_cadre_profil_unifie(p, {"plafond_z2_bpm": 152})
section = cadre[cadre.index("5. OBJECTIFS"):] if "5. OBJECTIFS" in cadre else ""
verifier("10 km de Noël" in section and "Semi de Paris" in section, "courses à venir listées", section[:300])
verifier("Parkrun" in section and "courue il y a 7 jour(s)" in section, "course de moins de 14 jours gardée")
verifier("Cross ancien" not in section, "course de plus de 14 jours retirée")
verifier("Niveau 2" in section and "Niveau 3" in section and "Niveau 1" in section, "règles de chaque niveau rappelées")
bloc = prompts._bloc_objectifs_semaine(p, {"lundi": (auj + timedelta(days=6 - (auj + timedelta(days=6)).weekday())).isoformat()})
verifier("10 km de Noël" in bloc, "bloc de la semaine du coach hebdo : la course de la semaine", bloc[:200])
verifier("5. OBJECTIFS" not in cu.formater_cadre_profil_unifie(profil([]), {"plafond_z2_bpm": 152}),
         "sans objectif : pas de section")

banc.titre("R1 - Route du coach hebdo avec un 10 km niveau 2 le dimanche de la semaine planifiée")
dimanche_s01 = EXEMPLE["lundi_s01"] + timedelta(days=6)
with get_connection() as conn:
    actif = get_profil_entrainement_actif(conn)
    donnees = {k: v for k, v in actif.items() if k not in ("id", "est_actif", "date_creation", "date_maj", "echeance")}
    donnees["objectifs_intermediaires"] = [{**DIX_KM, "date": dimanche_s01.isoformat()}]
    modifier_profil_entrainement(conn, actif["id"], donnees)
reponse = donnees_exemple.programme_semaine(EXEMPLE["lundi_s01"])
reponse["programme_semaine_suivante"] = [x for x in reponse["programme_semaine_suivante"] if x["jour"] != "Dimanche"] + [
    {"jour": "Dimanche", "discipline": "Course à pied — Objectif", "duree_min": 45, "distance_km": 10, "volume": "10 km",
     "intensite": "Course", "cible_cardio_allure": "", "consignes": "Départ 4:05/km, accélérer après 7 km.",
     "nutrition": "Un gel avant le départ", "justification_ecart_excel": "", "etapes_garmin": []}]
g.reinitialiser([g.ok(reponse)])
with contextlib.redirect_stdout(io.StringIO()):
    plan = r_coach._generer_training_sync(None)
prompt = g.texte_prompt(g.REQUETES[0])
verifier("5. OBJECTIFS INTERMÉDIAIRES" in prompt, "section des objectifs dans le prompt")
verifier(f"CETTE SEMAINE, le Dimanche {dimanche_s01:%d/%m}" in prompt, "course de la semaine annoncée au coach")
course = [x for x in plan["programme_semaine_suivante"] if "Objectif" in x["discipline"]]
verifier(len(course) == 1 and course[0].get("date_iso", "")[:10] == dimanche_s01.isoformat()
         and "4:05/km" in course[0]["consignes"], "course du dimanche dans le plan, stratégie gardée",
         json.dumps(course, ensure_ascii=False)[:300])

banc.terminer()
