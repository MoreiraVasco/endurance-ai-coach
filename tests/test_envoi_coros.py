"""
Essai de l'envoi des séances du plan vers COROS (et de la route commune Garmin / COROS), sans aucun appel réseau
extérieur : base d'exemple, faux serveur COROS local avec calendrier, Garmin et Gemini bloqués, toute connexion
hors de 127.0.0.1 refusée. Chaque séance reçue par le faux COROS est contrôlée selon le schéma et les règles relevés
sur le vrai serveur COROS (validateur_course.py).
"""
import json
import os
import sqlite3
import sys
import threading
import time
from datetime import date, timedelta

import banc
from faux_coros import FauxCoros, creer_serveur
from validateur_course import controler

# Faux COROS d'abord : son adresse est un réglage lu par config.py
etat = FauxCoros()
serveur_coros = creer_serveur(etat)
threading.Thread(target=serveur_coros.serve_forever, daemon=True).start()

DOSSIER = banc.preparer("envoi_coros", COROS_MCP_GATEWAY=etat.base, GEMINI_API_KEY="cle-factice",
                        GARMIN_EMAIL="factice@example.invalid", GARMIN_PASSWORD="factice")
ESSAI = str(DOSSIER)
BASE = str(DOSSIER / "essai.db")
DOSSIER_JETONS = str(DOSSIER / "coros_jetons")
os.makedirs(DOSSIER / "garmin_jetons", exist_ok=True)

import donnees_exemple  # noqa: E402

donnees_exemple.creer_base(avec_rapport=True)

import services.coach_unifier as cu  # noqa: E402
import services.garmin_service as gs  # noqa: E402


class _Bloque:
    def __init__(self, *a, **k):
        raise RuntimeError("APPEL GARMIN/GEMINI BLOQUÉ PAR L'ESSAI")


gs.Garmin = _Bloque
cu.genai.Client = _Bloque

import requests  # noqa: E402
import uvicorn  # noqa: E402

import app  # noqa: E402
import config  # noqa: E402
import routers.montre as routeur_montre  # noqa: E402
import services.coros_seances as cse  # noqa: E402

assert config.DB_PATH == BASE and config.COROS_TOKEN_DIR == DOSSIER_JETONS and config.COROS_MCP_GATEWAY == etat.base
routeur_montre.CHEMIN_DIAGNOSTIC_COROS = os.path.join(ESSAI, "diagnostic_coros.json")

PORT = banc.port_libre()
serveur_app = banc.demarrer_serveur_appli(PORT)
API = f"http://127.0.0.1:{PORT}"



verifier = banc.verifier

def appel(methode, chemin, **kw):
    r = requests.request(methode, API + chemin, timeout=120, **kw)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


AUJ = date.today()


def d(n):
    return (AUJ + timedelta(days=n)).isoformat()


def dc(n):
    return (AUJ + timedelta(days=n)).strftime("%Y%m%d")


FRACTIONNE = [
    {"type_etape": "echauffement", "description": "Footing progressif", "distance_m": None, "duree_sec": 900,
     "cible_type": "fc", "cible_min": "120", "cible_max": "135"},
    {"type_etape": "repetition", "repetitions": 6, "etapes": [
        {"type_etape": "corps", "description": "1000 m allure seuil", "distance_m": 1000, "duree_sec": None,
         "cible_type": "allure", "cible_min": "4:10", "cible_max": "4:20"},
        {"type_etape": "recuperation", "description": "Trot", "distance_m": None, "duree_sec": 120,
         "cible_type": "fc", "cible_min": "110", "cible_max": "130"},
    ]},
    {"type_etape": "retour_calme", "description": "Retour au calme", "distance_m": None, "duree_sec": 600,
     "cible_type": "aucune", "cible_min": None, "cible_max": None},
]
VELO = [
    {"type_etape": "echauffement", "duree_sec": 1200, "cible_type": "puissance", "cible_min": "150", "cible_max": "170",
     "description": "Montée progressive"},
    {"type_etape": "repetition", "repetitions": 2, "etapes": [
        {"type_etape": "corps", "duree_sec": 1200, "cible_type": "puissance", "cible_min": "230 W", "cible_max": "245 W",
         "description": "Sweet spot"},
        {"type_etape": "recuperation", "duree_sec": 300, "cible_type": "puissance", "cible_min": "120", "cible_max": "140"},
    ]},
    {"type_etape": "corps", "duree_sec": 600, "cible_type": "cadence", "cible_min": "85", "cible_max": "95",
     "description": "Vélocité"},
    {"type_etape": "corps", "duree_sec": 300, "cible_type": "allure", "cible_min": "2:00", "cible_max": "2:10"},
    {"type_etape": "retour_calme", "duree_sec": 600, "cible_type": "fc", "cible_min": "100", "cible_max": "125"},
]


def seance(discipline="Course à pied", jours=1, etapes=None, **autres):
    s = {"jour": "Lundi", "discipline": discipline, "volume": "12 km", "intensite": "Seuil",
         "cible_cardio_allure": "4:10-4:20/km", "consignes": "Fractionné au seuil, relâché sur les récupérations.",
         "date_iso": d(jours), "etapes_garmin": FRACTIONNE if etapes is None else etapes}
    s.update(autres)
    return s


def preparer(s, avant=None):
    return cse.preparer_seance(s, avant, prefixe="IM27", aujourd_hui=AUJ)


def conforme(prep, message):
    ecarts = controler("createScheduledWorkout", {"date": prep.date_coros, "course": prep.course}, AUJ)
    verifier(not ecarts, f"{message} : conforme au schéma COROS {ecarts[:3] if ecarts else ''}")


def refusee(s, mot, message):
    try:
        preparer(s)
    except cse.SeanceNonEnvoyable as exc:
        verifier(mot in str(exc), f"{message} : refusée ({exc})")
        return
    verifier(False, f"{message} : aurait dû être refusée")


# ================================================================== 1. traduction des séances (sans réseau)
print("== 1. Traduction d'une séance du plan en séance COROS")
p = preparer(seance())
verifier(p.course["sportType"] == 1, "course à pied -> sport COROS 1")
verifier(p.course["sections"] == [
    {"sectionType": 1, "targetType": 2, "targetValue": 900, "intensityType": 1, "intensityValueStart": 120,
     "intensityValueEnd": 135},
    {"intervalGroup": True, "repeats": 6, "sets": [
        {"sectionType": 2, "targetType": 1, "targetValue": 1000, "intensityType": 2, "intensityValueStart": 250,
         "intensityValueEnd": 260},
        {"sectionType": 3, "targetType": 2, "targetValue": 120}]},
    {"sectionType": 4, "targetType": 2, "targetValue": 600},
], f"fractionné : échauffement FC, 6 x (1000 m à 4:10-4:20/km, récup 2 min sans cible), retour au calme "
   f"{json.dumps(p.course['sections'])}")
verifier(p.course["courseName"] == "IM27 - Course à pied (12 km)", f"nom : {p.course['courseName']!r}")
desc = p.course["courseDescription"]
verifier(desc.startswith("Fractionné au seuil") and "Repères : Seuil | 4:10-4:20/km" in desc
         and "Étapes : Footing progressif ; 1000 m allure seuil ; Trot ; Retour au calme" in desc, f"description : {desc!r}")
verifier(p.date_coros == dc(1) and p.cle == f"{d(1)}|course|0" and p.remarque is None, f"date {p.date_coros}, clé {p.cle}")
conforme(p, "fractionné course")

p = preparer(seance("Vélo", etapes=VELO))
verifier(p.course["sportType"] == 2 and p.course["sections"] == [
    {"sectionType": 1, "targetType": 2, "targetValue": 1200, "intensityType": 4, "intensityValueStart": 150,
     "intensityValueEnd": 170},
    {"intervalGroup": True, "repeats": 2, "sets": [
        {"sectionType": 2, "targetType": 2, "targetValue": 1200, "intensityType": 4, "intensityValueStart": 230,
         "intensityValueEnd": 245},
        {"sectionType": 3, "targetType": 2, "targetValue": 300}]},
    {"sectionType": 2, "targetType": 2, "targetValue": 600},
    {"sectionType": 2, "targetType": 2, "targetValue": 300},
    {"sectionType": 4, "targetType": 2, "targetValue": 600, "intensityType": 1, "intensityValueStart": 100,
     "intensityValueEnd": 125},
], f"vélo : puissance en W, cadence et allure (impossibles à vélo) sans cible {json.dumps(p.course['sections'])}")
conforme(p, "vélo")

print("== 1b. Séances que COROS ne peut pas recevoir")
refusee(seance("Natation"), "natation", "natation")
refusee(seance("Renforcement musculaire"), "course à pied, de vélo ou de trail", "renforcement")
refusee(seance("Enchaînement vélo + CAP"), "enchaînement", "enchaînement")
refusee(seance("Repos"), "course à pied, de vélo ou de trail", "repos")
refusee(seance(jours=-1), "passée", "séance d'hier")
refusee(seance(jours=91), "trop lointaine", "séance à J+91")
verifier(preparer(seance(jours=0)).date_coros == dc(0) and preparer(seance(jours=90)).date_coros == dc(90),
         "aujourd'hui et J+90 acceptés")
verifier(cse.motif_non_envoyable(seance("Natation")) == "COROS : course et vélo uniquement"
         and cse.motif_non_envoyable(seance(jours=-1)) == "Date passée"
         and cse.motif_non_envoyable(seance(jours=91)) == "Au-delà de 90 jours"
         and cse.motif_non_envoyable(seance("Vélo", jours=0)) is None
         and cse.motif_non_envoyable(seance("Trail long")) is None, "raisons courtes affichées sur les cartes")
sans_date = seance(jours=1)
sans_date.pop("date_iso")
sans_date["jour"] = "Dimanche"
attendue = gs.calculer_date_seance("Dimanche")
if attendue >= AUJ.isoformat():
    verifier(preparer(sans_date).jour.isoformat() == attendue, f"sans date_iso : date du jour de la semaine ({attendue})")
else:
    refusee(sans_date, "passée", f"sans date_iso, dimanche déjà passé ({attendue})")

print("== 1c. Trail, longues séries, cibles libres, fractionné résumé dans les consignes")
TRAIL_DISTANCES = [
    {"type_etape": "echauffement", "distance_m": 2000, "cible_type": "fc", "cible_min": 120, "cible_max": 135},
    {"type_etape": "corps", "distance_m": 15000, "cible_type": "allure", "cible_min": "6:00", "cible_max": "6:30"},
    {"type_etape": "retour_calme", "distance_m": 1000},
]
p = preparer(seance("Trail", etapes=TRAIL_DISTANCES))
verifier(p.course["sportType"] == 5 and p.remarque is None, "trail tout en distances -> sport COROS 5")
conforme(p, "trail en distances")
p = preparer(seance("Trail vallonné", etapes=TRAIL_DISTANCES + [{"type_etape": "corps", "duree_sec": 600}]))
verifier(p.course["sportType"] == 1 and "Trail Run" in (p.remarque or "") and p.course["courseDescription"].startswith(p.remarque),
         "trail avec une étape en durée -> course à pied, remarque en tête de description")
conforme(p, "trail avec durée")

p = preparer(seance(etapes=[{"type_etape": "repetition", "repetitions": 45, "etapes": [
    {"type_etape": "corps", "distance_m": 200, "cible_type": "allure", "cible_min": "3:40", "cible_max": "3:50"},
    {"type_etape": "recuperation", "duree_sec": 45}]}]))
groupes = p.course["sections"]
verifier([g["repeats"] for g in groupes] == [20, 20, 5] and all(g["sets"] == groupes[0]["sets"] for g in groupes),
         "45 répétitions -> blocs de 20, 20 et 5")
conforme(p, "45 répétitions")

p = preparer(seance(etapes=[{"type_etape": "corps", "cible_type": "fc", "cible_min": "140", "cible_max": "150"}]))
verifier(p.course["sections"] == [{"sectionType": 2, "targetType": 4, "intensityType": 1, "intensityValueStart": 140,
                                   "intensityValueEnd": 150}], "étape sans durée ni distance -> fin au bouton tour")
conforme(p, "étape libre")

p = preparer(seance(consignes="Séance VMA : 6 x 3 min r 2 min",
                    etapes=[{"type_etape": "corps", "duree_sec": 2400, "cible_type": "fc", "cible_min": 150, "cible_max": 165}]))
verifier(p.course["sections"] == [{"intervalGroup": True, "repeats": 6, "sets": [
    {"sectionType": 2, "targetType": 2, "targetValue": 180, "intensityType": 1, "intensityValueStart": 150,
     "intensityValueEnd": 165},
    {"sectionType": 3, "targetType": 2, "targetValue": 120}]}],
    f"« 6 x 3 min r 2 min » déplié en 6 x (3 min + 2 min) {json.dumps(p.course['sections'])}")
conforme(p, "fractionné résumé")

print("== 1d. Bornes, valeurs uniques, blocs particuliers")


def intensite(etape):
    s = preparer(seance(etapes=[{"type_etape": "corps", "duree_sec": 600, **etape}])).course["sections"][0]
    return {k: v for k, v in s.items() if k.startswith("intensity")}


verifier(intensite({"cible_type": "fc", "cible_min": "20", "cible_max": "25"}) == {}, "FC hors bornes COROS -> sans cible")
verifier(intensite({"cible_type": "fc", "cible_min": "150", "cible_max": None})
         == {"intensityType": 1, "intensityValueStart": 150, "intensityValueEnd": 150}, "une seule borne -> valeur fixe")
verifier(intensite({"cible_type": "allure", "cible_min": "5:00"})
         == {"intensityType": 2, "intensityValueStart": 300, "intensityValueEnd": 300}, "allure seule 5:00 -> 300 s/km")
verifier(intensite({"cible_type": "allure", "cible_min": "4.5", "cible_max": "4.6"})
         == {"intensityType": 2, "intensityValueStart": 270, "intensityValueEnd": 276}, "allure en min/km décimales")
verifier(intensite({"cible_type": "puissance", "cible_min": "250", "cible_max": "3000"}) == {}, "puissance > 2000 W -> sans cible")
verifier(intensite({"cible_type": "cadence", "cible_min": "85", "cible_max": "95"}) == {}, "cadence -> sans cible")

p = preparer(seance(etapes=[{"type_etape": "repetition", "repetitions": 1, "etapes": [
    {"type_etape": "echauffement", "duree_sec": 600}, {"type_etape": "corps", "duree_sec": 1200}]}]))
verifier(p.course["sections"] == [{"sectionType": 1, "targetType": 2, "targetValue": 600},
                                  {"sectionType": 2, "targetType": 2, "targetValue": 1200}], "bloc d'une seule répétition déplié")
p = preparer(seance(etapes=[{"type_etape": "corps", "repetitions": 4, "distance_m": 400, "cible_type": "allure",
                             "cible_min": "3:30", "cible_max": "3:40"}]))
verifier(p.course["sections"] == [{"intervalGroup": True, "repeats": 4, "sets": [
    {"sectionType": 2, "targetType": 1, "targetValue": 400, "intensityType": 2, "intensityValueStart": 210,
     "intensityValueEnd": 220}]}], "étape répétée sans sous-étapes -> groupe")
p = preparer(seance(etapes=[{"type_etape": "repetition", "repetitions": 3, "etapes": [
    {"type_etape": "echauffement", "duree_sec": 60, "cible_type": "fc", "cible_min": 120, "cible_max": 130},
    {"type_etape": "corps", "duree_sec": 120}]}]))
verifier(p.course["sections"][0]["sets"][0] == {"sectionType": 3, "targetType": 2, "targetValue": 60, "intensityType": 1,
                                                "intensityValueStart": 120, "intensityValueEnd": 130},
         "échauffement dans une série -> récupération (seuls effort et récupération y sont permis)")
conforme(p, "série avec échauffement")

long_nom = preparer(seance(volume="x" * 150)).course["courseName"]
verifier(len(long_nom) <= 100 and long_nom.endswith("…"), f"nom tronqué à 100 caractères ({len(long_nom)})")
longue = preparer(seance(consignes="mot " * 600)).course["courseDescription"]
verifier(len(longue) <= 1000 and longue.endswith("…"), f"description tronquée à 1000 caractères ({len(longue)})")
vide = preparer(seance(consignes="", intensite="", cible_cardio_allure="",
                       etapes=[{"type_etape": "corps", "duree_sec": 1800}])).course["courseDescription"]
verifier(vide == "Séance préparée par Endurance AI Coach.", f"description par défaut : {vide!r}")
verifier(preparer(seance("Footing"), ["Course à pied"]).cle == f"{d(1)}|course|1"
         and preparer(seance("Vélo", etapes=VELO), ["Course à pied"]).cle == f"{d(1)}|velo|0",
         "rang dans la journée par famille de sport")
verifier(preparer(seance()).empreinte == preparer(seance()).empreinte
         and preparer(seance()).empreinte != preparer(seance(volume="14 km")).empreinte, "empreinte du contenu")

# ================================================================== 2. connexion au faux COROS
print("== 2. Connexion COROS (faux serveur) et choix de la montre")
code, c = appel("POST", "/api/montre/coros/connexion")
appel("POST", "/api/montre/coros/connexion/verifier")
appel("POST", "/api/montre/coros/connexion/verifier")
verifier(os.path.exists(os.path.join(DOSSIER_JETONS, "connexion.json")), "compte COROS connecté")
code, m = appel("PUT", "/api/montre", json={"marque": "coros"})
verifier(code == 200, "montre COROS choisie")

code, dash = appel("GET", "/api/dashboard")
programme = json.loads((dash.get("rapport") or {}).get("contenu") or "{}").get("programme_semaine_suivante") or []
verifier(programme and all("envoi_coros" in s for s in programme)
         and all(s["envoi_coros"] == cse.motif_non_envoyable(s) for s in programme),
         "tableau de bord : raison d'envoi COROS impossible sur chaque séance "
         + str([(s.get("jour"), s.get("discipline"), s.get("envoi_coros")) for s in programme]))


# ================================================================== 3. envoi par la route commune
def envoyer(s, avant=None, **kw):
    return appel("POST", "/api/envoyer-seance-montre", json={"seance": s, "disciplines_avant": avant or []}, **kw)


def nb(nom):
    return sum(1 for n, _ in etat.appels if n == nom)


def au_calendrier(jours):
    return [i for i, x in etat.calendrier.items() if x["date"] == dc(jours)]


def registre():
    return json.load(open(os.path.join(DOSSIER_JETONS, "seances_envoyees.json"), encoding="utf-8"))["seances"]


print("== 3. Création, renvoi inchangé, mise à jour")
code, r = envoyer(seance(jours=1))
verifier(code == 200 and r.get("action") == "creee" and r.get("marque") == "coros" and r.get("date_planifiee") == d(1),
         f"séance créée au calendrier : {code} {r}")
verifier(len(au_calendrier(1)) == 1, "une séance au calendrier COROS")
entree = registre().get(f"{d(1)}|course|0") or {}
verifier(entree.get("id_in_plan") == au_calendrier(1)[0] and entree.get("etat") == "envoyee", f"registre : {entree}")
verifier("idInPlan" not in json.dumps(r) and "id_in_plan" not in json.dumps(r), "identifiant COROS jamais renvoyé à la page")
avant = (nb("createScheduledWorkout"), nb("updateScheduledWorkout"))
code, r = envoyer(seance(jours=1))
verifier(code == 200 and r.get("action") == "inchangee" and (nb("createScheduledWorkout"), nb("updateScheduledWorkout")) == avant,
         f"renvoi identique : rien n'est renvoyé ({r.get('action')})")
ancien_id = au_calendrier(1)[0]
code, r = envoyer(seance(jours=1, volume="14 km"))
verifier(code == 200 and r.get("action") == "mise_a_jour" and nb("updateScheduledWorkout") == avant[1] + 1,
         f"séance modifiée : mise à jour ({r.get('action')})")
verifier(len(au_calendrier(1)) == 1 and au_calendrier(1)[0] != ancien_id
         and registre()[f"{d(1)}|course|0"]["id_in_plan"] == au_calendrier(1)[0],
         "toujours une seule séance ; nouvel identifiant rendu par COROS retenu")
verifier(etat.calendrier[au_calendrier(1)[0]]["course"]["courseName"] == "IM27 - Course à pied (14 km)"
         or etat.calendrier[au_calendrier(1)[0]]["course"]["courseName"].endswith("(14 km)"), "contenu mis à jour chez COROS")

print("== 3b. Séance supprimée dans l'app COROS, puis réalisée")
etat.calendrier.pop(au_calendrier(1)[0])
code, r = envoyer(seance(jours=1, volume="15 km"))
verifier(code == 200 and r.get("action") == "creee" and len(au_calendrier(1)) == 1, f"supprimée dans l'app : recréée ({r.get('action')})")
etat.calendrier[au_calendrier(1)[0]]["realisee"] = True
code, r = envoyer(seance(jours=1, volume="16 km"))
verifier(code == 400 and "plus modifiable" in str(r) and len(au_calendrier(1)) == 1, f"séance réalisée : refus clair ({code} {r})")

print("== 3c. Réponse de COROS perdue après création")
etat.perdre_reponse_creation = True
code, r = envoyer(seance(jours=2))
verifier(code == 502 and "pas confirmé" in str(r) and len(au_calendrier(2)) == 1, f"réponse perdue : message ({code} {r})")
entree = registre().get(f"{d(2)}|course|0") or {}
verifier(entree.get("etat") == "en_cours" and not entree.get("id_in_plan"), f"intention notée sans identifiant : {entree}")
code, r = envoyer(seance(jours=2))
verifier(code == 200 and r.get("action") == "mise_a_jour" and len(au_calendrier(2)) == 1,
         f"renvoi : séance retrouvée au calendrier par son nom, pas de doublon ({r.get('action')})")
verifier(registre()[f"{d(2)}|course|0"].get("etat") == "envoyee", "registre réparé")

print("== 3d. Réponses COROS en texte libre (rédigées pour une IA)")
etat.format_reponses = "texte"
code, r = envoyer(seance(jours=3))
verifier(code == 200 and r.get("action") == "creee" and registre()[f"{d(3)}|course|0"].get("id_in_plan") == au_calendrier(3)[0],
         "identifiant lu dans le texte")
code, r = envoyer(seance(jours=3, volume="9 km"))
verifier(code == 200 and r.get("action") == "mise_a_jour" and len(au_calendrier(3)) == 1, "« Editable: Yes » lu : mise à jour")
etat.calendrier[au_calendrier(3)[0]]["realisee"] = True
code, r = envoyer(seance(jours=3, volume="10 km"))
verifier(code == 400 and "plus modifiable" in str(r), "« Editable: No (completed) » lu : refus")
etat.format_reponses = "json"

print("== 3e. Deux séances de course le même jour")
code, r1 = envoyer(seance(jours=4))
seance2 = seance(jours=4, volume="6 km", consignes="Footing de récupération.",
                 etapes=[{"type_etape": "corps", "duree_sec": 2400, "cible_type": "fc", "cible_min": 120, "cible_max": 135}])
code2, r2 = envoyer(seance2, ["Course à pied"])
verifier(code == 200 and code2 == 200 and r1.get("action") == "creee" and r2.get("action") == "creee"
         and len(au_calendrier(4)) == 2, "deux séances distinctes au calendrier")
verifier(r2.get("autres_seances") == ["IM27 - Course à pied (12 km)"], f"autre séance du jour signalée : {r2.get('autres_seances')}")
premiere = next(i for i in au_calendrier(4) if etat.calendrier[i]["course"]["courseName"].endswith("(12 km)"))
code, r = envoyer({**seance2, "volume": "7 km"}, ["Course à pied"])
verifier(code == 200 and r.get("action") == "mise_a_jour" and premiere in au_calendrier(4) and len(au_calendrier(4)) == 2,
         "la 2e séance se met à jour sans toucher la 1re")

print("== 3f. Refus avant tout appel à COROS")
nb_appels = len(etat.appels)
code, r = envoyer(seance("Natation"))
verifier(code == 400 and "natation" in str(r), f"natation refusée ({code})")
code, r = envoyer(seance(jours=-1))
verifier(code == 400 and "passée" in str(r), f"date passée refusée ({code})")
code, r = envoyer(seance(jours=91))
verifier(code == 400 and "lointaine" in str(r), f"J+91 refusée ({code})")
code, r = envoyer(seance(jours=6), headers={"Origin": "http://malveillant.example"})
verifier(code == 403, f"demande venue d'un autre site refusée ({code})")
verifier(len(etat.appels) == nb_appels, "aucun appel à COROS pour ces refus")
code, r = envoyer(seance(jours=6), headers={"Origin": API})
verifier(code == 200 and r.get("action") == "creee", "même demande depuis la page de l'application : acceptée")

print("== 3g. Refus explicite de COROS")
etat.refus_creation = "Daily creation limit reached."
code, r = envoyer(seance(jours=5))
verifier(code == 502 and "COROS a refusé la séance : Daily creation limit reached." in str(r), f"message de COROS ({code} {r})")
verifier(f"{d(5)}|course|0" not in registre() and not au_calendrier(5), "rien de retenu après un refus")
code, r = envoyer(seance(jours=5))
verifier(code == 200 and r.get("action") == "creee", "nouvel essai accepté")
verifier(not etat.ecarts_schema, f"toutes les séances reçues sont conformes au schéma COROS {etat.ecarts_schema[:3]}")

print("== 4. Diagnostic, Garmin, déconnexion")
code, dg = appel("POST", "/api/montre/coros/diagnostic")
diag = json.load(open(os.path.join(ESSAI, "diagnostic_coros.json"), encoding="utf-8"))
verifier("queryTrainingSchedule" in diag.get("reponses", {}) and "resultat" in diag["reponses"]["queryTrainingSchedule"],
         "diagnostic : calendrier des 7 prochains jours enregistré")
appel("PUT", "/api/montre", json={"marque": "garmin"})
nb_appels = len(etat.appels)
code, r = envoyer(seance(jours=7))
verifier(code != 200 and "COROS" not in str(r) and len(etat.appels) == nb_appels,
         f"montre Garmin : la séance part vers Garmin (bloqué ici), pas vers COROS ({code} {str(r)[:120]})")
appel("PUT", "/api/montre", json={"marque": "coros"})
appel("POST", "/api/montre/coros/deconnexion")
code, r = envoyer(seance(jours=8))
verifier(code == 400 and "Aucun compte COROS" in str(r), f"compte déconnecté : message de connexion ({code})")
verifier(os.path.exists(os.path.join(DOSSIER_JETONS, "seances_envoyees.json")), "registre des envois conservé")

print()
serveur_app.should_exit = True
serveur_coros.shutdown()
banc.terminer()
