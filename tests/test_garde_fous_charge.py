"""
Contrôles de charge du garde-fou commun des coachs (services/garde_fous.normaliser_et_valider_seances_semaine, services/garde_fous_charge.py) :
détection des séances dures, jours intenses consécutifs, nombre de séances intenses par phase, règles d'agencement
cochées dans le profil, volume d'endurance de la semaine, natation intense hors contrôles, enveloppe (macro figé
ou profil) et route du coach hebdo.
Règles : README, section « Règles d'entraînement ». Aucun appel réseau.
"""
import copy
from datetime import date

import banc

DOSSIER = banc.preparer("garde_fous_charge")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

import routers.coach as r_coach  # noqa: E402
import core.utils as utils  # noqa: E402,PLC0415
import services.garde_fous as gf  # noqa: E402,PLC0415
import services.garde_fous_charge as gfc  # noqa: E402,PLC0415
import services.prompts as prompts  # noqa: E402

verifier, egal = banc.verifier, banc.egal

# Le garde-fou ne dépend que du lundi reçu et de la date de course du profil : dates fixes.
LUNDI = date(2026, 12, 14)
ATHLETE = {
    "plafond_z2_bpm": 150,
    "zones_calculees": {
        "zones_velo_watts": {"Z2_endurance": "134–180 W", "Z1_recuperation": "< 130 W"},
        "zones_course_allure": {"Z2_endurance_fondamentale": "5:35–6:05 /km", "Z1_recuperation": "> 6:10 /km"},
        "zones_natation_css": {"Z2_endurance_aerobie": "1:51–1:57 /100m", "Z1_technique_echauffement": "> 1:57 /100m"},
        "zones_cardio_bpm": {"Z1_recuperation": "< 130 BPM"},
    },
}
PROFIL = {
    "id": 99, "nom_profil": "Test", "nom_competition": "LD Test", "date_competition": "2027-06-20",
    "format_epreuve": "Triathlon longue distance", "volume_hebdo_cible_h": 12,
    "quotas_ia_auto_natation": True, "quotas_ia_auto_velo": True, "quotas_ia_auto_course": True,
    "quotas_ia_auto_renfo": True, "sortie_longue_ia_auto_velo": True, "sortie_longue_ia_auto_course": True,
    "jours_fixes": {}, "jours_repos": ["Vendredi"], "regles_agencement": [], "objectifs_intermediaires": [],
}
BASE = {"phase": "Base"}
MACRO = {"phase": "Seuil/tempo", "source": "semaine S09 du macro-planning", "signaler_sous": True}


def s(jour, disc, duree, intensite="Z2", cible="", consignes="", km=0.0, etapes=None):
    return {"jour": jour, "discipline": disc, "duree_min": duree, "distance_km": km, "intensite": intensite,
            "cible_cardio_allure": cible, "consignes": consignes or f"{disc} {intensite}",
            "etapes_garmin": etapes or [{"type_etape": "corps", "description": "x", "duree_sec": duree * 60,
                                         "cible_type": "aucune"}]}


def essai(seances, profil=None, enveloppe=None, jours_exclus=None):
    notes: list[str] = []
    res = gf.normaliser_et_valider_seances_semaine(
        seances_brutes=copy.deepcopy(seances), profil_entrainement=profil or PROFIL, profil_athlete=ATHLETE,
        lundi_semaine=LUNDI, completer_jours_repos=False, jours_exclus=jours_exclus, journal=notes,
        enveloppe=enveloppe,
    )
    return res, notes


def endurance(res) -> int:
    return sum(int(x["duree_min"] or 0) for x in res
               if utils.canoniser_discipline(x["discipline"]) in gfc.DISCIPLINES_VOLUME_ENDURANCE)


def seance(res, jour, debut_discipline):
    trouvees = [x for x in res if x["jour"] == jour and x["discipline"].startswith(debut_discipline)]
    return trouvees[0] if len(trouvees) == 1 else None


def facile(x) -> bool:
    return bool(x) and x["intensite"].startswith("Facile")


def durees(res) -> list:
    return [(x["jour"], x["discipline"], int(x["duree_min"])) for x in res]


def duree_etapes(etapes) -> int:
    total = 0
    for e in etapes or []:
        if e.get("etapes"):
            total += int(e.get("repetitions") or 1) * duree_etapes(e["etapes"])
        else:
            total += int(e.get("duree_sec") or 0)
    return total


# ---------------------------------------------------------------------------------------------------------------
banc.titre("D - Détection des séances dures (intensité + cible, négations retirées)")
CAS_DURS = [
    ("Course à pied", "Z4 Seuil lactique contrôlé", "Blocs Seuil Z4 : 4:40–4:55 /km", True),
    ("Vélo", "Z2 / Tempo Z3", "Tempo Z3 : 182–210 W (76–88% FTP)", False),
    ("Natation", "Technique & Endurance Z2 stricte", "1:51–1:57 /100m | CSS 1:45 /100m", False),
    ("Course à pied", "Seuil contrôlé", "", True),
    ("Course à pied", "Allure longue distance", "", False),
    ("Vélo", "Z2", "Z2 sans seuil ni VMA", False),
    ("Course à pied", "Endurance sous le seuil", "", False),
    ("Course à pied", "VMA courte 10x30/30", "", True),
    ("Brick (Vélo -> Course à pied)", "Z2", "Z2/Z3 • ≤ 150 BPM", False),
    ("Renforcement", "Force & Gainage", "RPE 7/10 | Récupération 90–120s entre séries", False),
    ("Course à pied", "Récupération Z1", "", False),
    ("Vélo", "Z5 PMA", "", True),
    ("Vélo", "Sweet spot 88-94 % FTP", "", True),
    ("Natation", "Zone 4", "", True),
    ("Course à pied", "Endurance Z2, jamais Z4", "", False),
    ("Vélo", "Z2 (pas de fractionné)", "", False),
    ("Course à pied — Objectif", "Compétition — Bien performer", "40 min", True),
    ("Natation", "Éducatifs + 10x100 m aérobie", "", False),
]
for disc, inten, cible, attendu in CAS_DURS:
    egal(f"{disc} | {inten} | {cible or '-'} : {'dure' if attendu else 'facile'}",
         gfc._seance_dure({"discipline": disc, "intensite": inten, "cible_cardio_allure": cible}), attendu)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("I - Séances intenses : jours consécutifs, nombre par phase, courses")
SEMAINE_TYPE = [
    s("Lundi", "Natation", 45, "Z1/Z2", consignes="Endurance continue et récupération active", km=1.8),
    s("Mardi", "Course à pied", 65, "Seuil", "Blocs Seuil Z4 : 4:40–4:55 /km", "Échauffement Z2 + 5x5 min seuil", km=12),
    s("Mercredi", "Vélo", 80, "Z2/Tempo", "Tempo Z3 : 182–210 W", "Endurance Z2 + 3x12 min tempo stable", km=35),
    s("Jeudi", "Natation", 55, "Technique/Z2", consignes="Éducatifs + 12x100 m aérobie", km=2.2),
    s("Samedi", "Vélo", 210, "Z2", consignes="Sortie longue Z2 séparée (pas de brick)", km=90),
    s("Dimanche", "Course à pied", 85, "Z2", consignes="Sortie longue Z2 strictement < 150 bpm", km=14),
]
res, notes = essai(SEMAINE_TYPE, enveloppe=dict(MACRO, volume_min=540))
egal("I1 semaine type (seuil mardi, tempo mercredi) : aucune correction", notes, [])
egal("I1 durées inchangées", durees(res), [(x["jour"], x["discipline"], x["duree_min"]) for x in SEMAINE_TYPE])
egal("I1 seuil du mardi conservé", seance(res, "Mardi", "Course")["intensite"], "Seuil")

DEUX = [
    s("Mardi", "Course à pied", 60, "Z4 Seuil", "Blocs Z4 4:40 /km", km=11,
      etapes=[{"type_etape": "echauffement", "duree_sec": 900, "cible_type": "aucune"},
              {"type_etape": "repetition", "repetitions": 5, "etapes": [
                  {"type_etape": "corps", "duree_sec": 300, "cible_type": "allure"},
                  {"type_etape": "recuperation", "duree_sec": 120, "cible_type": "aucune"}]}]),
    s("Mercredi", "Vélo", 75, "Seuil Z4", "4x8 min à 250-260 W", km=30),
    s("Jeudi", "Natation", 50, "Z2", km=2.0),
]
res, notes = essai(DEUX, enveloppe=BASE)
mer, mar = seance(res, "Mercredi", "Vélo"), seance(res, "Mardi", "Course")
verifier(facile(mer), "I2 seuil mardi puis seuil mercredi : mercredi rendu facile", mer and mer["intensite"])
egal("I2 même durée", mer["duree_min"], 75)
verifier("Z2" in mer["cible_cardio_allure"] and "4x8" not in mer["cible_cardio_allure"], "I2 cible Z2",
         mer["cible_cardio_allure"])
egal("I2 une seule étape continue de la même durée",
     [(e["type_etape"], e.get("duree_sec")) for e in mer["etapes_garmin"]], [("corps", 4500)])
verifier(mar["intensite"] == "Z4 Seuil" and any(e.get("etapes") for e in mar["etapes_garmin"]),
         "I2 le seuil du mardi garde ses répétitions")
verifier(len(notes) == 1 and "Mercredi" in notes[0] and "deux jours intenses de suite" in notes[0],
         "I2 correction notée", notes)

TROIS = [
    s("Lundi", "Vélo", 75, "Seuil", "3x12 min Z4", km=30),
    s("Mercredi", "Course à pied", 60, "VMA", "10x400 m", km=11),
    s("Samedi", "Vélo", 90, "Seuil", "3x12 min Z4", km=35),
    s("Dimanche", "Course à pied", 70, "Z2", km=12),
]
res, notes = essai(TROIS, enveloppe=BASE)
verifier(facile(seance(res, "Samedi", "Vélo")) and not facile(seance(res, "Lundi", "Vélo"))
         and not facile(seance(res, "Mercredi", "Course")),
         "I3a 3 séances intenses de vélo/course en phase « Base » : la dernière (samedi) devient facile", notes)
verifier(len(notes) == 1 and "Samedi" in notes[0], "I3a une seule correction, sur le samedi", notes)
res, notes = essai(TROIS, enveloppe={"phase": "Spécifique LD 1"})
egal("I3b les mêmes en phase « Spécifique LD 1 » : 3 autorisées", notes, [])
res, notes = essai(TROIS)
verifier(facile(seance(res, "Samedi", "Vélo")),
         "I3c sans enveloppe : phase du profil (Base Aérobie à 27 semaines de la course), samedi facile", notes)
AVEC_NATATION = [s("Lundi", "Natation", 45, "CSS Z4", "1:45 /100m", km=2.0)] + TROIS[1:]
res, notes = essai(AVEC_NATATION, enveloppe=BASE)
egal("I3d la natation intense ne compte pas dans le plafond (2 vélo/course + 1 natation en Base)", notes, [])

profil_obj = dict(PROFIL, objectifs_intermediaires=[
    {"nom": "10 km de Test", "date": "2026-12-20", "sport": "course", "distance": "10 km", "objectif": "", "niveau": 1}])
res, notes = essai([s("Mercredi", "Vélo", 75, "Z2", km=30), s("Samedi", "Course à pied", 50, "Seuil Z4", km=10),
                    s("Dimanche", "Course à pied", 45, "Allure course 10 km", "Objectif 10 km", "Course objectif", km=10)],
                   profil=profil_obj, enveloppe=BASE)
verifier(facile(seance(res, "Samedi", "Course")), "I4 seuil la veille d'une course niveau 1 : samedi facile", notes)
verifier(seance(res, "Dimanche", "Course à pied — Objectif") is not None, "I4 la course du dimanche reste",
         durees(res))
verifier(any("course le Dimanche" in n for n in notes), "I4 correction notée", notes)
res, notes = essai([s("Mardi", "Course à pied", 60, "Z2 sans seuil", km=11),
                    s("Mercredi", "Vélo", 75, "Endurance, jamais Z4", km=30)], enveloppe=BASE)
egal("I5 « Z2 sans seuil » et « jamais Z4 » ne comptent pas comme intenses", notes, [])

# ---------------------------------------------------------------------------------------------------------------
banc.titre("R - Règles d'agencement cochées dans le profil")
VEILLE = [s("Mercredi", "Course à pied", 60, "Seuil", km=11), s("Jeudi", "Vélo", 160, "Z2", km=70),
          s("Samedi", "Natation", 45, "Z2", km=2.0)]
res, notes = essai(VEILLE, profil=dict(PROFIL, regles_agencement=["pas_intense_veille_sortie_longue"]), enveloppe=BASE)
verifier(facile(seance(res, "Mercredi", "Course")) and any("veille de la sortie longue" in n for n in notes),
         "R1a pas_intense_veille_sortie_longue : seuil la veille d'un vélo de 2h40 rendu facile", notes)
res, notes = essai(VEILLE, enveloppe=BASE)
verifier(not notes and seance(res, "Mercredi", "Course")["intensite"] == "Seuil", "R1b règle non cochée : inchangée",
         notes)

MEME_JOUR = [s("Mercredi", "Natation", 45, "Z2", km=2.0), s("Samedi", "Vélo", 240, "Z2", km=100),
             s("Samedi", "Course à pied", 90, "Z2", km=15)]
SEPARER = ["separer_sorties_longues_weekend"]
res, notes = essai(MEME_JOUR, profil=dict(PROFIL, regles_agencement=SEPARER), enveloppe=BASE)
verifier(seance(res, "Samedi", "Vélo") and seance(res, "Dimanche", "Course"),
         "R2a vélo 4h + course 1h30 le samedi : la course passe au dimanche", durees(res))
verifier(any("déplacée du Samedi au Dimanche" in n for n in notes), "R2a déplacement noté", notes)
res, notes = essai(MEME_JOUR, profil=dict(PROFIL, regles_agencement=SEPARER, jours_repos=["Dimanche"]), enveloppe=BASE)
verifier(seance(res, "Samedi", "Vélo") and seance(res, "Samedi", "Course")
         and any("aucun autre jour du week-end" in n for n in notes),
         "R2b dimanche jour de repos : rien ne bouge, signalement seulement", notes)
res, notes = essai(MEME_JOUR, profil=dict(PROFIL, regles_agencement=SEPARER, jours_fixes={"course": ["Samedi"]}),
                   enveloppe=BASE)
verifier(seance(res, "Samedi", "Course") and seance(res, "Dimanche", "Vélo"),
         "R2c samedi jour fixe de la course : c'est le vélo qui passe au dimanche", durees(res))

NAT_CAP = [s("Mardi", "Natation", 45, "CSS Z4", km=2.0), s("Mardi", "Course à pied", 50, "VMA", km=10),
           s("Jeudi", "Vélo", 60, "Z2", km=25)]
res, notes = essai(NAT_CAP, profil=dict(PROFIL, regles_agencement=["pas_enchainement_nat_cap_intense"]), enveloppe=BASE)
nat = seance(res, "Mardi", "Natation")
verifier(facile(nat) and seance(res, "Mardi", "Course")["intensite"] == "VMA",
         "R3a natation Z4 + VMA le mardi : la natation devient facile, la VMA reste", notes)
egal("R3a natation facile : une nage continue sur la même distance",
     [(e["type_etape"], e.get("distance_m")) for e in nat["etapes_garmin"]], [("corps", 2000)])
res, notes = essai(NAT_CAP, enveloppe=BASE)
egal("R3b règle non cochée : inchangée (2 séances intenses le même jour admises)", notes, [])

# ---------------------------------------------------------------------------------------------------------------
banc.titre("V - Volume d'endurance de la semaine")
SAMEDI_4H = s("Samedi", "Vélo", 240, "Z2", km=100, etapes=[
    {"type_etape": "echauffement", "duree_sec": 900, "cible_type": "aucune"},
    {"type_etape": "corps", "duree_sec": 12600, "cible_type": "puissance", "cible_min": "134", "cible_max": "180"},
    {"type_etape": "retour_calme", "duree_sec": 900, "cible_type": "aucune"}])
SEMAINE_605 = [
    s("Lundi", "Natation", 45, "Z1/Z2", km=1.8),
    s("Mardi", "Course à pied", 65, "Seuil", km=12),
    s("Mercredi", "Vélo", 80, "Z2", km=35),
    s("Jeudi", "Natation", 55, "Technique/Z2", km=2.2),
    SAMEDI_4H,
    s("Dimanche", "Course à pied", 120, "Z2", km=21),
    s("Dimanche", "Renforcement", 40, "Gainage"),
]
egal("V0 semaine d'essai : 605 min d'endurance", endurance(SEMAINE_605), 605)
AVANT = {(x["jour"], x["discipline"]): x["duree_min"] for x in SEMAINE_605}

res, notes = essai(SEMAINE_605, enveloppe=dict(MACRO, volume_min=540))
sam = seance(res, "Samedi", "Vélo")
egal("V1 605 min pour 540 prévues (+12 %) : la plus longue (vélo 4h) passe à 3h45", sam["duree_min"], 225)
egal("V1 étapes Garmin remises à l'échelle", duree_etapes(sam["etapes_garmin"]), 225 * 60)
egal("V1 les autres séances ne bougent pas", [d for d in durees(res) if d[0] != "Samedi"],
     [(j, d, m) for (j, d), m in AVANT.items() if j != "Samedi"])
verifier(len(notes) == 1 and "10h05 pour 9h00" in notes[0], "V1 correction notée", notes)

res, notes = essai(SEMAINE_605, enveloppe=dict(MACRO, volume_min=560))
verifier(not notes and endurance(res) == 605, "V2 605 min pour 560 prévues (+8 %) : toléré", notes)

res, notes = essai(SEMAINE_605, enveloppe=dict(MACRO, volume_min=400))
reduites = {(x["jour"], x["discipline"]): x["duree_min"] for x in res}
verifier(all(reduites[k] >= 0.75 * v - 0.01 for k, v in AVANT.items()),
         "V3 605 pour 400 : chaque séance raccourcie d'un quart au plus", durees(res))
verifier(all(reduites[k] >= 30 for k, v in AVANT.items() if v >= 30), "V3 jamais sous 30 min", durees(res))
egal("V3 le seuil n'est pas raccourci", reduites[("Mardi", "Course à pied")], 65)
egal("V3 le renforcement n'est pas compté ni raccourci", reduites[("Dimanche", "Renforcement")], 40)
verifier(endurance(res) < 605 and any("encore environ" in n for n in notes),
         "V3 le reste du dépassement est signalé", notes)

res, notes = essai(SEMAINE_605, enveloppe=dict(MACRO, volume_min=700))
verifier(endurance(res) == 605 and len(notes) == 1 and "14 % de moins" in notes[0],
         "V4 605 pour 700 prévues par le macro : rien ne bouge, simple signalement", notes)
res, notes = essai(SEMAINE_605, enveloppe={"volume_min": 700, "phase": "Base", "source": "volume cible du profil"})
egal("V5 605 pour 700 prévues par le profil : pas de signalement", notes, [])

res, notes = essai(SEMAINE_605, enveloppe=dict(MACRO, volume_min=540, deja_realise_min=150),
                   jours_exclus=["Lundi", "Mardi"])
verifier(not any(x["jour"] in ("Lundi", "Mardi") for x in res), "V6 jours passés retirés", durees(res))
egal("V6 495 restantes + 150 faites pour 540 : le vélo du samedi passe à 3h05", seance(res, "Samedi", "Vélo")["duree_min"],
     185)
verifier(any("dont 2h30 déjà réalisées" in n for n in notes), "V6 le déjà réalisé est compté", notes)

res, notes = essai(SEMAINE_605 + [s("Samedi", "Course à pied", 40, "VMA", km=8)],
                   profil=dict(PROFIL, date_competition="2026-12-20"), enveloppe=dict(MACRO, volume_min=300))
dim = [x for x in res if x["jour"] == "Dimanche"]
verifier(len(dim) == 1 and dim[0]["discipline"].startswith("Compétition"),
         "V7 semaine de la course : le dimanche ne porte que la compétition", durees(res))
verifier([x["discipline"] for x in res if x["jour"] == "Samedi"] == ["Vélo"]
         and seance(res, "Samedi", "Vélo")["duree_min"] <= 30,
         "V7 la veille : un court réveil musculaire, la VMA disparaît", durees(res))
verifier(not any("Volume d'endurance" in n for n in notes), "V7 volume non plafonné la semaine de la course", notes)

res, notes = essai([s("Mardi", "Natation", 80, "Z2", km=3.2), s("Jeudi", "Natation", 70, "Z2", km=2.8),
                    s("Samedi", "Vélo", 60, "Z2", km=25)], enveloppe=dict(MACRO, volume_min=160))
egal("V8 natations raccourcies : mètres arrondis à 100 m",
     [(x["duree_min"], x["distance_km"], x["volume"].split(" (")[0]) for x in res if x["discipline"] == "Natation"],
     [(60, 2.4, "2 400 m"), (55, 2.2, "2 200 m")])

# ---------------------------------------------------------------------------------------------------------------
banc.titre("N - Natation intense hors contrôles (plafond, jours consécutifs, veille de sortie longue, volume)")
res, notes = essai([s("Lundi", "Natation", 50, "CSS Z4", "1:45 /100m", km=2.2),
                    s("Mardi", "Course à pied", 60, "VMA", "10x400 m", km=11), s("Jeudi", "Vélo", 75, "Z2", km=30)],
                   enveloppe=BASE)
egal("N1 natation CSS Z4 le lundi puis VMA le mardi : pas deux jours intenses de suite", notes, [])
res, notes = essai([s("Lundi", "Course à pied", 60, "VMA", "10x400 m", km=11), s("Mardi", "Natation", 50, "Zone 4", km=2.2),
                    s("Jeudi", "Vélo", 75, "Z2", km=30)], enveloppe=BASE)
egal("N2 VMA le lundi puis natation Zone 4 le mardi : inchangé", notes, [])
res, notes = essai([s("Mercredi", "Natation", 50, "CSS Z4", km=2.2), s("Jeudi", "Vélo", 160, "Z2", km=70)],
                   profil=dict(PROFIL, regles_agencement=["pas_intense_veille_sortie_longue"]), enveloppe=BASE)
egal("N3 natation Z4 la veille d'un vélo de 2h40 (règle cochée) : inchangée", notes, [])
res, notes = essai([s("Lundi", "Natation", 50, "CSS Z4", km=2.2), s("Mardi", "Course à pied", 60, "VMA", km=11),
                    s("Jeudi", "Natation", 50, "Zone 4", km=2.2), s("Samedi", "Vélo", 90, "Seuil", "3x12 min Z4", km=35)],
                   enveloppe=BASE)
egal("N4 phase « Base » : 2 natations Z4 + VMA + seuil vélo, plafond de 2 respecté", notes, [])
TROIS_VC = [s("Mardi", "Course à pied", 60, "VMA", km=11), s("Jeudi", "Vélo", 75, "Seuil", "3x10 min Z4", km=30),
            s("Samedi", "Course à pied", 70, "Seuil", "3x10 min seuil", km=13)]
res, notes = essai(TROIS_VC, enveloppe=BASE)
verifier(facile(seance(res, "Samedi", "Course")) and any("en phase « Base »" in n for n in notes),
         "N5 phase « Base » : 3 séances intenses de vélo / course, la troisième devient facile", notes)
res, notes = essai([s("Lundi", "Natation", 120, "CSS Z4", km=5.0), s("Mercredi", "Vélo", 100, "Z2", km=40),
                    s("Samedi", "Course à pied", 90, "Z2", km=15)],
                   enveloppe={"volume_min": 250, "phase": "Base", "source": "test", "signaler_sous": True})
egal("N7 310 min pour 250 avec une natation Z4 de 2h : seules les séances faciles sont raccourcies",
     durees(res), [("Lundi", "Natation", 120), ("Mercredi", "Vélo", 75), ("Samedi", "Course à pied", 80)])
profil_nat = dict(PROFIL, regles_agencement=["pas_enchainement_nat_cap_intense"], objectifs_intermediaires=[
    {"nom": "Traversée test", "date": "2026-12-19", "sport": "natation", "distance": "2 km", "objectif": "", "niveau": 1}])
res, notes = essai([s("Samedi", "Course à pied", 40, "VMA", km=8), s("Mercredi", "Vélo", 75, "Z2", km=30)],
                   profil=profil_nat, enveloppe=BASE)
verifier(facile(seance(res, "Samedi", "Course à pied")) and seance(res, "Samedi", "Natation — Objectif") is not None,
         "N8 course de natation + VMA le samedi (règle « même jour ») : la VMA devient facile, la course reste",
         durees(res))

banc.titre("P - Plafond de séances intenses de vélo / course selon le nom de la phase")
PLAFONDS = {
    "Récupération/reprise": 2, "Reprise technique": 2, "Base": 2, "Assimilation": 2, "Développement": 3,
    "Seuil/tempo": 3, "Endurance 1": 3, "Endurance 2": 3, "Spécifique LD 1": 3, "Spécifique LD 2 (Pic)": 3,
    "Affûtage 1": 2, "Affûtage 2": 2, "Semaine course": 2, "Base Aérobie": 2, "Développement (Build)": 3,
    "Spécifique Compétition": 3, "Affûtage (Taper)": 2, "Transition / Récupération post-objectif": 2,
    "Entretien / Développement général": 3, "Foncier": 2, "Semaine allégée": 2, "Construction": 3, "Pic": 3,
}
for phase, plafond in PLAFONDS.items():
    res, notes = essai(TROIS_VC, enveloppe={"phase": phase})
    egal(f"phase « {phase} » : {plafond} séances intenses", 3 - sum(facile(x) for x in res), plafond)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("E - Enveloppe de la semaine (macro figé à l'import, sinon profil)")
SEMAINE_MACRO = {"semaine_code": "S10", "date_debut": "2026-12-14", "date_fin": "2026-12-20", "phase": "Seuil/tempo",
                 "volume_total_min": 615, "min_muscu": 60, "volume_endurance_initial_min": 540}
egal("E1 semaine du macro : volume figé à l'import, déjà réalisé transmis",
     gfc.enveloppe_volume_semaine(PROFIL, {"actif": True, "semaine_a_planifier": SEMAINE_MACRO}, LUNDI, 30),
     {"volume_min": 540, "phase": "Seuil/tempo", "source": "semaine S10 du macro-planning", "signaler_sous": True,
      "deja_realise_min": 30})
sans_fige = {k: v for k, v in SEMAINE_MACRO.items() if k != "volume_endurance_initial_min"}
egal("E2 sans volume figé : total moins le renforcement (615 - 60)",
     gfc.enveloppe_volume_semaine(PROFIL, {"actif": True, "semaine_a_planifier": sans_fige}, LUNDI)["volume_min"], 555)
PAR_PROFIL = {"volume_min": 720, "phase": "Base Aérobie", "source": "volume cible du profil", "signaler_sous": False,
              "deja_realise_min": 0}
decalee = dict(SEMAINE_MACRO, date_debut="2026-12-21", date_fin="2026-12-27")
egal("E3 semaine du macro décalée : volume cible du profil (12 h)",
     gfc.enveloppe_volume_semaine(PROFIL, {"actif": True, "semaine_a_planifier": decalee}, LUNDI), PAR_PROFIL)
egal("E4 sans macro : volume cible du profil", gfc.enveloppe_volume_semaine(PROFIL, {"actif": False}, LUNDI), PAR_PROFIL)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("T - Route du coach hebdo (Gemini simulé) sur la base d'exemple")
# Les deux séances dures sont le week-end : toujours à venir dans la semaine planifiée, quel que soit le jour du test.
PLAN = {
    "bilan_semaine": "Semaine chargée.", "points_forts": ["Régularité"], "alertes_fatigue": ["RAS"],
    "ajustements_cles": ["Volume en hausse"],
    "programme_semaine_suivante": [
        {"jour": "Samedi", "discipline": "Vélo", "duree_min": 120, "distance_km": 50, "volume": "2h",
         "intensite": "Seuil Z4", "cible_cardio_allure": "3x15 min à 250 W", "consignes": "Seuil vélo",
         "nutrition": "", "justification_ecart_excel": "ok", "etapes_garmin": []},
        {"jour": "Dimanche", "discipline": "Course à pied", "duree_min": 70, "distance_km": 13, "volume": "13 km",
         "intensite": "VMA", "cible_cardio_allure": "8x600 m", "consignes": "VMA courte", "nutrition": "",
         "justification_ecart_excel": "ok", "etapes_garmin": []},
    ],
}
prompts_vus: list[str] = []


def faux_hebdo(prompt, etiquette="", temperature=0.2, **_kw):
    prompts_vus.append(prompt)
    return copy.deepcopy(PLAN)


prompts.appeler_gemini_json = faux_hebdo
plan = r_coach._generer_training_sync(None)
programme = plan["programme_semaine_suivante"]
verifier(facile(seance(programme, "Dimanche", "Course")) and not facile(seance(programme, "Samedi", "Vélo")),
         "T1 seuil samedi puis VMA dimanche : la VMA du dimanche devient facile", plan["corrections_garde_fous"])
verifier(any("Dimanche" in n and "deux jours intenses de suite" in n for n in plan["corrections_garde_fous"]),
         "T1 correction remontée dans le plan", plan["corrections_garde_fous"])
verifier(len(prompts_vus) == 1 and "Contrôles automatiques" in prompts_vus[0],
         "T1 le prompt annonce les contrôles automatiques")
plan2 = r_coach._generer_training_sync(None)
egal("T2 plan régénéré : mêmes corrections (pas d'effet cliquet)", plan2["corrections_garde_fous"],
     plan["corrections_garde_fous"])

banc.terminer()
