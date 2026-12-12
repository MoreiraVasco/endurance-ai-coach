"""Tests unitaires de la structure de saison (aucun appel réseau : banc Gemini simulé, base d'exemple)."""
import os
import sys
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("structure_saison")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

import services.structure_saison as ss  # noqa: E402



def verifier(nom, condition, detail=""):
    banc.verifier(condition, nom, detail)



def types(st):
    return "".join({"charge": "C", "pic": "P", "allegee": "a", "affutage": "t", "course": "R", "apres_course": "x"}[s["type"]] for s in st["semaines"])


def charges_ok(st, pct=8):
    """Hausse d'une semaine de charge à la suivante <= pct (arrondi 5 min toléré) ; allégée = 70 % de la précédente."""
    prec = None
    ok = True
    for s in st["semaines"]:
        if s["type"] in ("charge", "pic"):
            if prec is not None and s["volume_total_min"] > prec * (1 + pct / 100) + 5:
                ok = False
            prec = s["volume_total_min"]
        elif s["type"] == "allegee" and prec is not None and abs(s["volume_total_min"] - 0.7 * prec) > 5:
            ok = False
    return ok


L = date(2026, 12, 7)
COURSE = date(2027, 5, 8)
LD = "Triathlon longue distance (3,8 / 180 / 42,2 km)"
HIST_USER = [{"allegee": False}, {"allegee": True}, {"allegee": False}, {"allegee": False}]
CHARGE = {"allegee": False}
LEGERE = {"allegee": True}

# 1. Ton plan : 22 semaines, montée régulière et au plus vite
for mode in ("reguliere", "rapide"):
    st = ss.construire_structure_saison(L, 22, 562, 960, 60, mode, COURSE, LD, HIST_USER)
    verifier(f"[{mode}] calendrier S04/S08/S12/S16 allégées, pic S17-S19, affûtage S20-S21, course S22",
             types(st) == "CCCaCCCaCCCaCCCaPPPttR", types(st))
    verifier(f"[{mode}] S01 = 9h20 au total dont 1h renfo", st["semaines"][0]["volume_total_min"] == 560
             and st["semaines"][0]["renfo_min"] == 60 and st["semaines"][0]["endurance_min"] == 500,
             str(st["semaines"][0]))
    verifier(f"[{mode}] pic = 16h00 (S17-S19)", all(st["semaines"][i]["volume_total_min"] == 960 for i in (16, 17, 18)))
    verifier(f"[{mode}] hausse <= 8 % et allégées à -30 %", charges_ok(st))
    verifier(f"[{mode}] affûtage 80/65 % du pic puis 40 % en semaine de course, sans renfo",
             [s["volume_total_min"] for s in st["semaines"][19:]] == [770, 625, 385] and st["semaines"][21]["renfo_min"] == 0,
             str([s["volume_total_min"] for s in st["semaines"][19:]]))
    verifier(f"[{mode}] semaine de course non marquée assimilation, affûtage marqué",
             not st["semaines"][21]["is_recovery_week"] and st["semaines"][19]["is_recovery_week"])
reg = ss.construire_structure_saison(L, 22, 562, 960, 60, "reguliere", COURSE, LD, HIST_USER)
rap = ss.construire_structure_saison(L, 22, 562, 960, 60, "rapide", COURSE, LD, HIST_USER)
verifier("régulière : +4,6 % par semaine de charge, cible atteinte en S17", reg["hausse_semaine_charge_pct"] == 4.6
         and reg["semaine_volume_cible"] == 17, f"{reg['hausse_semaine_charge_pct']} {reg['semaine_volume_cible']}")
verifier("au plus vite : cible atteinte en S10 puis plateau", rap["semaine_volume_cible"] == 10
         and all(s["volume_total_min"] == 960 for s in rap["semaines"][9:19] if s["type"] in ("charge", "pic")))
verifier("phases : Base -> Développement -> Spécifique, jamais « Compétition » avant la course",
         all("ompétition" not in s["phase"] for s in reg["semaines"][:21]) and reg["semaines"][12]["phase"] == "Spécifique",
         str([s["phase"] for s in reg["semaines"]]))
r = ss.resume_structure(reg)
verifier("résumé régulière", r["montee"] == "montée régulière : 9h20 pour la première semaine de charge, 16h00 au pic "
         "(S17-S19), +4,6 % par semaine de charge", r["montee"])
verifier("repères", r["reperes"] == "semaines allégées (-30 %) : S04, S08, S12, S16 ; affûtage : S20-S21 ; course : S22",
         r["reperes"])
verifier("résumé au plus vite", ss.resume_structure(rap)["montee"].endswith(
    "+8 % par semaine de charge jusqu'au volume cible (atteint en S10)"), ss.resume_structure(rap)["montee"])
lignes = [ss.ligne_semaine(s) for s in reg["semaines"]]
verifier("lignes sans libellé en double", lignes[16] == "S17 (lundi 2027-03-29) Spécifique — pic de volume : 16h00 au "
         "total, renfo compris (natation + vélo + course à pied ≈ 15h00, renfo ≈ 1h00)" and lignes[21] ==
         "S22 (lundi 2027-05-03) Compétition — semaine de course : environ 6h25 hors course, sans renfo"
         and lignes[3].startswith("S04 (lundi 2026-12-28) Assimilation — semaine allégée : 7h10"), "\n".join(lignes))

# 2. Même course, départ une semaine plus tard (21 semaines) : mêmes dates de semaines allégées
st = ss.construire_structure_saison(L + timedelta(days=7), 21, 562, 960, 60, "reguliere", COURSE, LD, HIST_USER)
verifier("21 semaines : semaines allégées aux mêmes dates", [s["lundi"] for s in st["semaines"] if s["type"] == "allegee"]
         == [s["lundi"] for s in reg["semaines"] if s["type"] == "allegee"], types(st))

# 3. Premier cycle selon les semaines de charge réelles enchaînées (S01 sur une semaine allégée : course en S23)
c23 = COURSE + timedelta(days=7)
for hist, attendu in (([LEGERE], "C"), ([CHARGE, LEGERE], "C"), ([CHARGE, CHARGE, LEGERE], "a"),
                      ([CHARGE, CHARGE, CHARGE, LEGERE], "a"), ([CHARGE] * 4, "a")):
    st = ss.construire_structure_saison(L, 23, 562, 960, 60, "reguliere", c23, LD, hist)
    verifier(f"S01 sur une semaine allégée, {ss._charges_enchainees(hist)} semaine(s) de charge avant : S01 = {attendu}",
             types(st)[:5] == attendu + "CCCa", types(st))
st = ss.construire_structure_saison(L, 23, 562, 960, 60, "reguliere", c23, LD, [CHARGE, CHARGE, LEGERE])
verifier("S01 allégée = 70 % du repère, S02 reprend au repère", st["semaines"][0]["volume_total_min"] == 395
         and st["semaines"][1]["volume_total_min"] == 560, f"{st['semaines'][0]['volume_total_min']} {st['semaines'][1]['volume_total_min']}")
verifier("résumé : départ = première semaine de charge", ss.resume_structure(st)["montee"].startswith(
    "montée régulière : 9h20 pour la première semaine de charge"))
# 3 semaines de charge avant, semaine allégée prévue en S04 : avancée en S01
st = ss.construire_structure_saison(L, 22, 562, 960, 60, "reguliere", COURSE, LD, [CHARGE, CHARGE, CHARGE, LEGERE])
verifier("3 semaines de charge avant et S04 allégée : S01 allégée, puis S04 comme prévu", types(st)[:8] == "aCCaCCCa", types(st))
st = ss.construire_structure_saison(L, 22, 562, 960, 60, "reguliere", COURSE, LD, [CHARGE, CHARGE, LEGERE])
verifier("2 semaines de charge avant et S04 allégée : calendrier inchangé", types(st)[:4] == "CCCa", types(st))
# Semaine allégée prévue en S02 : S01 reste une semaine de charge même après 3 semaines de charge
c20 = COURSE - timedelta(days=14)
st = ss.construire_structure_saison(L, 20, 562, 960, 60, "reguliere", c20, LD, [CHARGE] * 4)
verifier("S02 allégée prévue : S01 reste en charge", types(st)[:2] == "Ca", types(st))

# 4. Mi-distance : affûtage de 2 semaines
st = ss.construire_structure_saison(L, 22, 562, 960, 60, "reguliere", COURSE, "Triathlon mi-distance (1,9 / 90 / 21,1 km)", HIST_USER)
verifier("mi-distance : pic S18-S20, affûtage S21 (65 %), course S22 (40 %)", types(st)[-6:] == "aPPPtR"
         and [s["volume_total_min"] for s in st["semaines"][-2:]] == [625, 385] and not st["longue_distance"], types(st))

# 5. Course au-delà de l'horizon : mêmes volumes que le plan complet
st = ss.construire_structure_saison(L, 12, 562, 960, 60, "reguliere", COURSE, LD, HIST_USER)
verifier("12 semaines, course en S22 : mêmes volumes que les 12 premières du plan complet",
         [s["volume_total_min"] for s in st["semaines"]] == [s["volume_total_min"] for s in reg["semaines"][:12]]
         and len(st["semaines"]) == 12 and st["semaine_course"] == 22)
# 6. Semaines après la course
st = ss.construire_structure_saison(L, 24, 562, 960, 60, "reguliere", COURSE, LD, HIST_USER)
verifier("S23-S24 après la course à 50 % du pic", types(st)[-2:] == "xx" and st["semaines"][-1]["volume_total_min"] == 480
         and st["semaines"][-1]["phase"].startswith("Transition"), types(st))
verifier("résumé : récupération après la course", "récupération après la course : S23-S24" in ss.resume_structure(st)["reperes"])

# 7. Sans course : cycle de l'athlète poursuivi
for hist, attendu in ((HIST_USER, "CCaCCCaCCCaC"), ([LEGERE], "CCCaCCCaCCCa"), ([CHARGE] * 3, "aCCCaCCCaCCC"),
                      ([CHARGE, CHARGE, LEGERE], "CaCCCaCCCaCC")):
    st = ss.construire_structure_saison(L, 12, 562, 960, 60, "reguliere", None, LD, hist)
    verifier(f"sans course, {ss._charges_enchainees(hist)} semaine(s) de charge avant : {attendu}", types(st) == attendu, types(st))
st = ss.construire_structure_saison(L, 12, 562, 960, 60, "reguliere", None, LD, HIST_USER)
verifier("sans course : volume cible à la dernière semaine de charge", st["semaines"][-1]["volume_total_min"] == 960
         and st["semaine_course"] is None and charges_ok(st), str([s["volume_total_min"] for s in st["semaines"]]))
st = ss.construire_structure_saison(L, 12, 562, 960, 60, "reguliere", date(2026, 12, 1), LD, HIST_USER)
verifier("course déjà passée = sans course", st["semaine_course"] is None and types(st) == "CCaCCCaCCCaC")

# 8. Plan très court
st = ss.construire_structure_saison(L, 2, 562, 960, 60, "reguliere", L + timedelta(days=12), LD, HIST_USER)
verifier("course en S02 (longue distance) : S01 affûtage à 65 % du repère, S02 course à 40 %", types(st) == "tR"
         and [s["volume_total_min"] for s in st["semaines"]] == [365, 225], str([s["volume_total_min"] for s in st["semaines"]]))
st = ss.construire_structure_saison(L, 1, 562, 960, 60, "reguliere", L + timedelta(days=5), LD, HIST_USER)
verifier("course cette semaine : semaine de course seule", types(st) == "R")
st = ss.construire_structure_saison(L, 5, 562, 960, 60, "reguliere", L + timedelta(days=33), LD, HIST_USER)
verifier("course en S05 : S01-S02 pic au repère, affûtage, course", types(st) == "PPttR"
         and st["semaines"][0]["volume_total_min"] == 560, types(st))

# 9. Départ au-dessus de la cible
st = ss.construire_structure_saison(L, 22, 1100, 960, 60, "reguliere", COURSE, LD, HIST_USER)
verifier("départ au-dessus de la cible : plafonné au volume cible", st["semaines"][0]["volume_total_min"] == 960
         and st["volume_pic_min"] == 960 and "volume cible dès la première semaine de charge" in ss.resume_structure(st)["montee"],
         ss.resume_structure(st)["montee"])

# 10. Objectif intermédiaire « performance maximale »
obj = [{"date": "2027-02-07", "nom": "10 km des Champs"}]
st = ss.construire_structure_saison(L, 22, 562, 960, 60, "reguliere", COURSE, LD, HIST_USER, obj)
verifier("objectif niveau 3 le 07/02 : S09 allégée, pic et affûtage inchangés", types(st) == "CCCaCCCaaCCaCCCaPPPttR"
         and st["semaines"][8]["phase"] == "Assimilation — objectif « 10 km des Champs »", types(st))
st = ss.construire_structure_saison(L, 22, 562, 960, 60, "reguliere", COURSE, LD, HIST_USER, [{"date": "2027-01-27", "nom": "X"}])
verifier("objectif dans une semaine déjà allégée : phase annotée", st["semaines"][7]["phase"] == "Assimilation — objectif « X »")

# 11. Écart trop grand : le pic reste sous la cible
st = ss.construire_structure_saison(L, 22, 300, 960, 0, "reguliere", COURSE, LD, HIST_USER)
verifier("départ 5h00, cible 16h00 : +8 % maximum, pic sous la cible signalé", st["pic_sous_cible"]
         and st["hausse_semaine_charge_pct"] == 8.0 and st["volume_pic_min"] < 960 and charges_ok(st)
         and "hors d'atteinte" in ss.resume_structure(st)["montee"], f"{st['volume_pic_min']}")
verifier("sans renfo : endurance = total", all(s["endurance_min"] == s["volume_total_min"] for s in st["semaines"]))
verifier("sans volume de départ ou sans cible : pas de structure",
         ss.construire_structure_saison(L, 22, 0, 960) is None and ss.construire_structure_saison(L, 22, 500, 0) is None)

# 12. Raccord profil + repère
ref = {"cible_s01_endurance_min": 502, "renfo_min": 60, "semaines": HIST_USER}
profil = {"volume_hebdo_cible_h": 16.0, "nb_renfo": 1, "quotas_ia_auto_renfo": False, "montee_volume": "rapide",
          "format_epreuve": LD, "date_competition": "2027-05-08",
          "objectifs_intermediaires": [{"nom": "10 km", "date": "2027-02-07", "niveau": 2},
                                       {"nom": "Semi", "date": "2027-03-14", "niveau": 3},
                                       {"nom": "Principale", "date": "2027-05-08", "niveau": 3}]}
st = ss.calculer_structure_saison(L, 22, ref, profil, "2027-05-08")
verifier("raccord : départ 502 + 60 = 562, cible 960, mode du profil", st["volume_depart_min"] == 562
         and st["volume_cible_min"] == 960 and st["mode_montee"] == "rapide" and st["renfo_min"] == 60)
verifier("raccord : seul l'objectif niveau 3 hors course principale allège (S14)",
         [s["semaine"] for s in st["semaines"] if s["objectif"]] == [14], str([s["semaine"] for s in st["semaines"] if s["objectif"]]))
verifier("renfo : 45 min par séance fixe sans renfo réel", ss.renfo_hebdo_min({"nb_renfo": 2, "quotas_ia_auto_renfo": False}, {"renfo_min": 0}) == 90)
verifier("renfo : quota fixe nul", ss.renfo_hebdo_min({"nb_renfo": 0, "quotas_ia_auto_renfo": False}, {"renfo_min": 60}) == 0)
verifier("renfo : IA auto sans renfo réel", ss.renfo_hebdo_min({"nb_renfo": 0, "quotas_ia_auto_renfo": True}, {"renfo_min": 0}) == 0)
verifier("renfo : IA auto avec renfo réel", ss.renfo_hebdo_min({"nb_renfo": 0, "quotas_ia_auto_renfo": True}, {"renfo_min": 40}) == 40)
verifier("raccord : pas de repère = pas de structure", ss.calculer_structure_saison(L, 22, None, profil, "2027-05-08") is None)
verifier("raccord : montée absente = régulière", ss.calculer_structure_saison(L, 22, ref, {**profil, "montee_volume": None},
                                                                               "2027-05-08")["mode_montee"] == "reguliere")
verifier("raccord : date de course invalide = sans course",
         ss.calculer_structure_saison(L, 22, ref, profil, "pas-une-date")["semaine_course"] is None)
banc.terminer()
