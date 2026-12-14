"""
Coaching adapté à l'athlète : bibliothèque de séances, forces et faiblesses lues dans les séances de la montre, thème de
chaque bloc choisi par l'IA puis vérifié par l'application, séances clés du macro-planning et du coach hebdomadaire,
reprise d'une génération interrompue, export Excel et routes. Règles : README, section « Thèmes des blocs ». Aucun réseau.
"""
import asyncio
import contextlib
import io
import json
import re
import sqlite3
from collections import defaultdict
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("themes_blocs")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

from fastapi import HTTPException  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from pydantic import ValidationError  # noqa: E402

import routers.coach as r_coach  # noqa: E402
import routers.macro_plan as r_macro  # noqa: E402
import routers.profile as r_profil  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repo_profils import get_profil_athlete, get_profil_entrainement_actif  # noqa: E402
from services.bibliotheque_seances import TYPES_SEANCES, evenement_principal, nombre_niveaux, rendre_seance  # noqa: E402
from services.garde_fous_charge import _seance_dure  # noqa: E402
from services.profil_performance import evaluer_athlete  # noqa: E402
from services.prompts import nettoyer_et_valider_json  # noqa: E402
from services.strategie_blocs import construire_strategie, decouper_blocs, lire_strategie, semaine_strategie  # noqa: E402

verifier, egal = banc.verifier, banc.egal
LUNDI = EXEMPLE["lundi_s01"]

with get_connection() as conn:
    ATHLETE = get_profil_athlete(conn)
    PROFIL = get_profil_entrainement_actif(conn)


# ------------------------------------------------------------------------------------------------ bibliothèque
banc.titre("T1 - Bibliothèque : chaque séance s'écrit à tous ses niveaux")
evenement = evenement_principal(PROFIL)
identiques, incoherentes, sans_etapes = [], [], []
for cle, t in TYPES_SEANCES.items():
    corps = []
    for niveau in range(1, nombre_niveaux(cle) + 1):
        s = rendre_seance(cle, niveau, ATHLETE, evenement if t["qualite"] == "allure" else None)
        corps.append(s["corps"])
        if _seance_dure(s) != s["dur"]:
            incoherentes.append(cle)
        if not s["etapes_garmin"]:
            sans_etapes.append(cle)
    if len(set(corps)) != len(corps):
        identiques.append(cle)
egal("deux niveaux d'une même séance ne sont jamais identiques", identiques, [])
egal("séance intense reconnue comme telle par les garde-fous", incoherentes, [])
egal("étapes de montre présentes", sans_etapes, [])


# ------------------------------------------------------------------------------------------------ forces et faiblesses
def tours(*liste):
    """(km, secondes par km, bpm) -> tours de la montre."""
    return json.dumps([{"distance_km": km, "duree_min": km * allure / 60, "bpm_moy": bpm} for km, allure, bpm in liste])


def ajouter_course(ident, jours, laps):
    minutes = sum(t["duree_min"] for t in json.loads(laps))
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO activites (activity_id, date_act, sport, distance_km, duree_min, laps_json) VALUES (?, ?, 'running', 10, ?, ?)",
            (ident, f"{date.today() - timedelta(days=jours)} 08:00:00", minutes, laps),
        )


def niveaux(evaluation, sport):
    return {q["qualite"]: q["niveau"] for q in evaluation["sports"][sport]}


banc.titre("T2 - Forces et faiblesses")
with get_connection() as conn:
    vide = evaluer_athlete(conn, PROFIL)
egal("sans tours ni puissance, rien n'est deviné", {n for s in vide["sports"] for n in niveaux(vide, s).values()}, {"inconnu"})
# Seuil enregistré : 4:40/km (280 s). 400 m très rapides, seuil proche de l'enregistré, footings lents
ajouter_course("force_1", 20, tours(*[(0.4, 200, 170), (0.2, 420, 130)] * 6))
ajouter_course("force_2", 13, tours((2, 350, 135), *[(1, 285, 165)] * 4, (2, 350, 135)))
ajouter_course("force_3", 6, tours(*[(1, 375, 142)] * 8))
with get_connection() as conn:
    EVALUATION = evaluer_athlete(conn, PROFIL)
course = niveaux(EVALUATION, "course")
egal("VMA forte, seuil et endurance à travailler", (course["vma"], course["seuil"], course["endurance"]), ("fort", "faible", "faible"))
egal("force : jamais devinée", course["force"], "inconnu")
verifier(all(q["preuve"] for s in EVALUATION["sports"].values() for q in s), "chaque jugement est expliqué")
verifier(EVALUATION["estimations"]["course"]["allure"], "seuil estimé", EVALUATION["estimations"]["course"])
egal("seuil enregistré jamais modifié", ATHLETE["allure_seuil_cap"], "4:40")

rendu = r_profil.enregistrer_forces_faiblesses(r_profil.ForcesFaiblessesInput(avis={"course.seuil": "fort", "velo.pma": "faible", "course.nimporte": "fort"}))
seuil = next(q for q in rendu["sports"]["course"] if q["qualite"] == "seuil")
egal("l'avis de l'athlète passe avant la montre, la mesure reste visible", (seuil["niveau"], seuil["niveau_montre"], seuil["source"]), ("fort", "faible", "athlete"))
egal("avis relu par la route", niveaux(r_profil.lire_forces_faiblesses(), "velo")["pma"], "faible")
r_profil.mettre_a_jour_profil(r_profil.ProfilAthleteInput(
    poids_kg=72, ftp_velo_w=250, allure_seuil_cap="4:40", css_natation="1:45", plafond_z2_bpm=148))
egal("enregistrer les seuils garde l'avis", niveaux(r_profil.lire_forces_faiblesses(), "velo")["pma"], "faible")
try:
    r_profil.ForcesFaiblessesInput(avis={"course.vma": "génial"})
    verifier(False, "niveau inconnu refusé")
except ValidationError:
    verifier(True, "niveau inconnu refusé")
r_profil.enregistrer_forces_faiblesses(r_profil.ForcesFaiblessesInput(avis={}))
egal("retour à la mesure de la montre", niveaux(r_profil.lire_forces_faiblesses(), "course")["seuil"], "faible")


# ------------------------------------------------------------------------------------------------ thèmes
def proposition(bloc, sport, qualite, cles, entretien=(), test=False, texte="Parce que tes données le disent.", secondaire=""):
    return {"bloc": bloc, "sport_prioritaire": sport, "qualite": qualite, "seances_cles": list(cles), "entretien": list(entretien),
            "seance_secondaire": secondaire, "apport_objectif": "Tenir le marathon.", "test_fin_bloc": test, "fil_conducteur": "Un cran de plus chaque semaine.", "justification": texte}


def generer(scenario=None, themes=None):
    g.reinitialiser(scenario or [g.bloc_macro] * 3)
    g.THEMES[:] = themes or []
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            contenu = asyncio.run(_exporter())
            return 200, contenu
        except HTTPException as exc:
            return exc.status_code, str(exc.detail)


async def _exporter():
    reponse = await r_macro.export_macro_planning_excel(0, EXEMPLE["profil_id"])
    return b"".join([m async for m in reponse.body_iterator])


def strategie():
    with get_connection() as conn:
        return lire_strategie(conn)


def seances_plan():
    with get_connection() as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM planning_macro_seances ORDER BY date_seance, id")]


def niveaux_cles(plan):
    """{(bloc, type): [niveaux des semaines de charge]}."""
    suivi = defaultdict(list)
    for b in plan["blocs"]:
        for s in b["semaines"]:
            for x in s["seances"]:
                if x["role"] in ("cle", "secondaire") and not x["rappel"]:
                    suivi[(b["bloc"], x["type"])].append(x["niveau"])
    return suivi


banc.titre("T3 - L'IA ne propose rien d'exploitable : l'application choisit, le plan se fait quand même")
statut, _ = generer()
plan = strategie()
egal("plan généré", (statut, plan["source"]), (200, "application"))
NB_BLOCS = len(plan["blocs"])
egal("blocs jointifs sur les 22 semaines", [s["semaine"] for b in plan["blocs"] for s in b["semaines"]], list(range(1, 23)))
verifier(all(1 <= len(b["types"]) <= 2 for b in plan["blocs"]), "une ou deux séances clés par bloc")
verifier(len({b["libelle"] for b in plan["blocs"]}) >= 3, "thèmes différents au fil de la saison", [b["libelle"] for b in plan["blocs"]])
egal("une seule demande de thèmes", len(g.REQUETES_THEMES), 1)
prompt = g.texte_prompt(g.REQUETES_THEMES[0])
verifier("VMA = point fort" in prompt and "Seuil = à travailler" in prompt, "les forces et faiblesses sont données à l'IA")
statut, _ = generer(themes=[g.erreur(400, "INVALID_ARGUMENT", "non")])
egal("demande de thèmes refusée par l'IA : plan généré quand même", (statut, strategie()["source"]), (200, "application"))

banc.titre("T4 - Thèmes de l'IA : gardés s'ils sont cohérents, corrigés sinon")
COHERENT = proposition(1, "course", "seuil", ["course_seuil_1000", "course_seuil_long"], ["velo_force"], texte="Ton seuil est loin de tes 400 m.",
                       secondaire="velo_pma_courte")
reponse = {"vision": "Le seuil d'abord.", "blocs": [
    COHERENT,
    proposition(2, "course", "vma", ["course_vma_courte"]),                         # déjà un point fort
    proposition(3, "velo", "seuil", ["course_vma_courte", "velo_seuil"]),           # séance d'un autre sport
    *[proposition(k, "velo", "pma", ["velo_pma_courte"]) for k in range(4, NB_BLOCS + 1)],  # PMA jusqu'à la course
]}
statut, xlsx = generer(themes=[g.ok(reponse)])
plan = strategie()
b1, b2, b3, dernier = plan["blocs"][0], plan["blocs"][1], plan["blocs"][2], plan["blocs"][-1]
egal("thème cohérent gardé avec sa justification", (statut, b1["choix"], b1["types"], b1["justification"]),
     (200, "ia", ["course_seuil_1000", "course_seuil_long"], "Ton seuil est loin de tes 400 m."))
verifier(b2["qualite"] != "vma" and "point fort" in " ".join(b2["corrections"]), "point fort refusé comme priorité", b2["corrections"])
verifier(all(TYPES_SEANCES[t]["sport"] == "velo" for t in b3["types"]) and b3["corrections"], "séance d'un autre sport retirée", b3["types"])
verifier(dernier["qualite"] != "pma" and dernier["corrections"], "pas de PMA pendant l'affûtage", dernier["libelle"])

banc.titre("T5 - Une progression, pas une répétition")
for nom, p in (("thèmes de l'IA", plan), ("application", None)):
    if p is None:
        generer()
        p = strategie()
    fixes = {k: v for k, v in niveaux_cles(p).items() if any(b <= a for a, b in zip(v, v[1:]))}
    egal(f"chaque séance clé monte d'une semaine à l'autre dans son bloc ({nom})", fixes, {})
with get_connection() as conn:
    evaluation = evaluer_athlete(conn, PROFIL)
charge = [{"semaine": i + 1, "lundi": (LUNDI + timedelta(weeks=i)).isoformat(), "type": "allegee" if i % 4 == 3 else "charge",
           "phase": "Développement (Build)"} for i in range(12)]
blocs = decouper_blocs(charge)
repete = construire_strategie(blocs, {**PROFIL, "objectifs_intermediaires": [], "date_competition": ""}, evaluation, {"blocs": [
    proposition(k, "velo", "endurance", ["velo_longue_tempo"]) for k in (1, 2)]})
suites = [v for (b, t), v in niveaux_cles(repete).items() if t == "velo_longue_tempo"]
verifier(len(suites) >= 2 and all(len(set(v)) == len(v) for v in suites), "thème repris au bloc suivant : toujours pas deux semaines identiques", suites)

banc.titre("T5b - Équilibre des sports et objectif principal")


def choisir(*propositions, profil=PROFIL, nb=24, minutes=600):
    semaines = [{"semaine": i + 1, "lundi": (LUNDI + timedelta(weeks=i)).isoformat(), "type": "allegee" if i % 4 == 3 else "charge",
                 "phase": "Développement (Build)", "endurance_min": minutes} for i in range(nb)]
    profil = {**profil, "objectifs_intermediaires": [], "date_competition": ""}
    return construire_strategie(decouper_blocs(semaines), profil, evaluation, {"blocs": list(propositions)} if propositions else None)["blocs"]


def equilibre(blocs):
    sports = [b["sport"] for b in blocs]
    trois = any(len(set(sports[i:i + 3])) == 1 for i in range(len(sports) - 2))
    return sports.count("velo") >= sports.count("course") and not trois


TYPES_COURSE = {"seuil": ["course_seuil_1000"], "endurance": ["course_tempo"], "force": ["course_cotes_longues"]}
tout_course = [proposition(k, "course", q, TYPES_COURSE[q]) for k, q in enumerate(["seuil", "endurance", "force"] * 2, 1)]
blocs = choisir(*tout_course)
verifier(equilibre(blocs), "une IA qui met la course partout est rééquilibrée", [b["libelle"] for b in blocs])
verifier(any("vélo" in c or "blocs de suite" in c for b in blocs for c in b["corrections"]), "et la raison est dite")
verifier(equilibre(choisir()), "équilibre aussi quand l'application choisit")
desequilibres = [nb for nb in range(8, 53, 4) if not equilibre(choisir(nb=nb)) or not equilibre(choisir(*[
    proposition(k, "course", q, TYPES_COURSE[q]) for k, q in enumerate(["seuil", "endurance", "force"] * 5, 1)], nb=nb))]
egal("équilibre tenu pour toutes les longueurs de plan, de 8 à 52 semaines", desequilibres, [])
tout_natation = choisir(*[proposition(k, "natation", "endurance", ["natation_endurance"]) for k in range(1, 7)])
egal("natation prioritaire dans un bloc sur quatre au plus", sum(b["sport"] == "natation" for b in tout_natation), 1)
course_seule = choisir(*tout_course, profil={**PROFIL, "format_epreuve": "Marathon"})
egal("préparation d'un marathon : la course reste la priorité partout", {b["sport"] for b in course_seule}, {"course"})
verifier(not any(b["secondaire"] for b in course_seule), "et pas de deuxième sport imposé")

for b in blocs:
    if not b["secondaire"] or TYPES_SEANCES[b["secondaire"]]["sport"] == b["sport"]:
        verifier(False, "chaque bloc a une séance clé d'un deuxième sport", b["libelle"])
secondaires = lambda bs: [sum(x["role"] == "secondaire" for x in s["seances"]) for s in bs[0]["semaines"]]  # noqa: E731
egal("deuxième séance clé : chaque semaine de charge, pas en semaine allégée", secondaires(choisir()), [1, 1, 1, 0])
egal("petit volume : une semaine sur deux", secondaires(choisir(minutes=240)), [1, 0, 1, 0])
garde, refuse = choisir(proposition(1, "course", "seuil", ["course_seuil_1000"], secondaire="velo_pma_longue"),
                        proposition(2, "velo", "seuil", ["velo_seuil"], secondaire="velo_pma_longue"), nb=8)
egal("deuxième séance clé de l'IA gardée", (garde["secondaire"], garde["apport"]), ("velo_pma_longue", "Tenir le marathon."))
verifier(TYPES_SEANCES[refuse["secondaire"]]["sport"] != "velo" and refuse["corrections"], "refusée si c'est le même sport", refuse["corrections"])
generer()
prompt = g.texte_prompt(g.REQUETES_THEMES[0])
verifier("OBJECTIF PRINCIPAL" in prompt and "Triathlon d'essai" in prompt and "la moitié de l'épreuve" in prompt, "objectif principal rappelé à l'IA")
verifier("PAS que tout va bien" in prompt and "ÉQUILIBRE DES SPORTS" in prompt, "« non mesuré » expliqué, équilibre demandé")

banc.titre("T6 - Le macro-planning suit les thèmes")


def seance(jour, discipline, duree, intensite, contenu, type_seance="libre"):
    return {"jour": jour, "moment": "libre", "discipline": discipline, "duree_min": duree, "distance_km": duree / 6 if "pied" in discipline else duree / 2.2,
            "volume": "", "intensite": intensite, "cible_cardio_allure": "", "contenu": contenu, "nutrition": "", "type_seance": type_seance}


MONOTONE = [
    seance("Lundi", "Natation", 50, "Z2", "Technique"), seance("Mardi", "Course à pied", 65, "Seuil Z4", "3 x 8 min au seuil"),
    seance("Mercredi", "Vélo", 80, "Z3 Tempo", "2 x 20 min"), seance("Jeudi", "Vélo", 70, "Seuil Z4", "3 x 10 min"),
    seance("Vendredi", "Course à pied", 45, "Z2", "Footing"), seance("Samedi", "Vélo", 200, "Z2", "Sortie longue"),
    seance("Dimanche", "Course à pied", 90, "Z2", "Sortie longue"),
]


def bloc_monotone(req):
    n = g.semaines_demandees({"corps": req})
    return g.ok({"plan_title": "Plan", "macro_strategy": "S", "weeks": [
        {"phase": "Base", "is_recovery_week": False, "target_tss": 400, "focus_nutrition": "", "brick_session": "Aucune",
         "coach_rationale": "Reprise après assimilation, avant la récupération.", "seances": MONOTONE}] * n})(req)


statut, xlsx = generer([bloc_monotone] * 3, [g.ok(reponse)])
plan, lignes = strategie(), seances_plan()
par_semaine = defaultdict(list)
for l in lignes:
    par_semaine[l["semaine_code"]].append(l)
dures = {s: [l for l in par_semaine[f"S{s:02d}"] if re.match(r"Vélo|Course", l["discipline"]) and "Objectif" not in l["discipline"]
             and _seance_dure({"intensite": l["intensite"]})] for s in range(1, 23)}
hors = {s: [l["contenu"][:60] for l in ls if not l["contenu"].startswith(("[Séance clé", "[Test", "[Entretien"))] for s, ls in dures.items()}
egal("aucune séance intense en dehors du thème", {s: v for s, v in hors.items() if v}, {})
contenus = [next((l["contenu"] for l in par_semaine[f"S{s:02d}"] if l["contenu"].startswith("[Séance clé")), "") for s in (1, 2)]
verifier(all(contenus) and contenus[0] != contenus[1], "séance clé différente en S01 et S02", contenus)
for code in ("S01", "S02"):
    cles = [(l["discipline"], l["date_seance"]) for l in par_semaine[code] if l["contenu"].startswith("[Séance clé")]
    jours = sorted(date.fromisoformat(j) for _, j in cles)
    verifier(len({d for d, _ in cles}) == 2 and (jours[1] - jours[0]).days >= 2, f"{code} : une séance clé en course et une à vélo, pas deux jours de suite", cles)
verifier(any("Hors thème" in l["contenu"] for l in lignes), "séance hors thème devenue facile, et dite")
veille = {l["date_seance"] for l in lignes if "Objectif" in l["discipline"]}
verifier(not any(l["contenu"].startswith("[Séance clé") and (date.fromisoformat(l["date_seance"]) + timedelta(days=1)).isoformat() in veille
                 for l in lignes), "pas de séance clé la veille d'une course")
prompt = g.texte_prompt(g.REQUETES[0])
verifier("THÈMES DES BLOCS" in prompt and "course_seuil_1000" in prompt, "les thèmes sont donnés à l'IA qui écrit les semaines")
feuille = load_workbook(io.BytesIO(xlsx))["Reperes_Objectifs"]
textes = [str(c.value) for ligne in feuille.iter_rows() for c in ligne if c.value]
verifier("Thèmes des blocs" in textes and b1["libelle"] in textes, "thèmes écrits dans l'Excel")

from services.excel_service import _est_assimilation_label  # noqa: E402

with get_connection() as conn:
    allegees = [r[0] for r in conn.execute("SELECT semaine_code FROM planning_macro_hebdo WHERE est_assimilation = 1 ORDER BY semaine_code")]
prevues = [f"S{s['semaine']:02d}" for b in plan["blocs"] for s in b["semaines"] if s["type"] in ("allegee", "affutage")]
egal("semaines allégées : exactement celles de la structure, quoi que disent les consignes", allegees, prevues)
egal("la colonne « Assimilation » décide, puis la phase, pas les consignes",
     [_est_assimilation_label("Développement", "reprise après assimilation", "Non"), _est_assimilation_label("Développement", "avant l'assimilation S15"),
      _est_assimilation_label("Développement", "", "Oui"), _est_assimilation_label("Assimilation"), _est_assimilation_label("", "semaine allégée")],
     [0, 0, 1, 1, 1])

banc.titre("T7 - Affichage des thèmes")
affiche = r_macro.lire_blocs()
egal("thèmes affichés", (affiche["actif"], affiche["source"], affiche["vision"], len(affiche["blocs"])), (True, "ia", "Le seuil d'abord.", NB_BLOCS))
verifier(all(x["corps"] for b in affiche["blocs"] for s in b["semaines"] for x in s["seances"]), "séances écrites en clair")
verifier(sum(b["en_cours"] for b in affiche["blocs"]) <= 1, "un seul bloc en cours au plus")

banc.titre("T8 - Génération interrompue : les thèmes déjà choisis sont repris")
SATURE = g.erreur(503, "UNAVAILABLE", "high demand")
statut, _ = generer([bloc_monotone, SATURE, SATURE], [g.ok(reponse)])
verifier(statut >= 500, "interruption au 2e bloc de semaines", statut)
statut, _ = generer([bloc_monotone] * 2)
repris = strategie()
egal("reprise sans nouvelle demande de thèmes", (statut, len(g.REQUETES_THEMES)), (200, 0))
egal("mêmes thèmes qu'avant l'interruption", [b["libelle"] for b in repris["blocs"]], [b["libelle"] for b in plan["blocs"]])

statut, _ = generer([bloc_monotone, SATURE, SATURE], [g.ok(reponse)])
with sqlite3.connect(config.DB_PATH) as c:
    c.execute("UPDATE macro_generation_en_cours SET strategie_blocs_json = NULL")
statut, _ = generer([bloc_monotone] * 2, [g.ok(reponse)])
s1 = [l["contenu"] for l in seances_plan() if l["semaine_code"] == "S01"]
egal("génération commencée par une version sans thèmes : thèmes choisis à la reprise", (statut, len(g.REQUETES_THEMES), strategie()["source"]), (200, 1, "ia"))
verifier(any(x.startswith("[Séance clé") for x in s1), "ses semaines déjà obtenues suivent les thèmes", s1)

# ------------------------------------------------------------------------------------------------ coach hebdomadaire
banc.titre("T9 - Coach hebdomadaire")
THEME = semaine_strategie(repris, LUNDI.isoformat())
cle_s1 = next(x["type"] for x in THEME[1]["seances"] if x["role"] == "cle")


def hebdo(seances, theme=THEME, **options):
    programme = [{**{k: v for k, v in s.items() if k != "contenu"}, "consignes": s["contenu"], "justification_ecart_excel": "",
                  "etapes_garmin": []} for s in seances]
    return json.loads(nettoyer_et_valider_json({"programme_semaine_suivante": programme}, PROFIL, ATHLETE, lundi_semaine=LUNDI, theme=theme, **options))


typee = [seance("Mardi", "Course à pied", 65, "Z4", "ce que l'IA veut", cle_s1), *MONOTONE[2:]]
rendu = hebdo(typee)
cles = [s for s in rendu["programme_semaine_suivante"] if s["consignes"].startswith("[Séance clé")]
egal("séances clés écrites par la bibliothèque, au jour choisi par l'IA : course, et vélo en deuxième",
     [(s["jour"], s["discipline"], bool(s["etapes_garmin"])) for s in cles], [("Mardi", "Course à pied", True), ("Jeudi", "Vélo", True)])
verifier(not any(k.startswith("_") for s in rendu["programme_semaine_suivante"] for k in s), "aucun champ interne ne reste")
faciles = [MONOTONE[0], MONOTONE[4], MONOTONE[5], MONOTONE[6]]
rendu = hebdo(faciles)
verifier(not any(s["consignes"].startswith("[Séance clé") for s in rendu["programme_semaine_suivante"]),
         "semaine allégée par le coach : la séance clé n'est pas ajoutée de force")
verifier("non programmée" in " ".join(rendu["corrections_garde_fous"]), "et c'est signalé")
rendu = hebdo(faciles, jours_exclus=["Lundi", "Mardi"])
verifier("non programmée" not in " ".join(rendu["corrections_garde_fous"]), "semaine entamée : pas de fausse alerte, elle a pu être faite")


def route(etat=None):
    week_end = [seance("Samedi", "Vélo", 150, "Z2", "Sortie longue"), seance("Dimanche", "Course à pied", 80, "Z2", "Sortie longue")]
    g.reinitialiser([g.ok({"bilan_semaine": "b", "points_forts": [], "alertes_fatigue": [], "ajustements_cles": [],
                           "programme_semaine_suivante": [{**{k: v for k, v in s.items() if k != "contenu"}, "consignes": s["contenu"],
                                                           "justification_ecart_excel": "", "etapes_garmin": []} for s in week_end]})])
    with contextlib.redirect_stdout(io.StringIO()):
        r_coach._generer_training_sync(r_coach.EtatFormeInput(**etat).model_dump() if etat else None)
    return g.texte_prompt(g.REQUETES[0])


prompt = route()
verifier("THÈME DU BLOC" in prompt and cle_s1 in prompt, "thème et séance clé de la semaine donnés au coach")
verifier("FORCES ET FAIBLESSES" in prompt, "forces et faiblesses données au coach")
for etat in ({"etat": "fatigue"}, {"etat": "malade"}, {"etat": "blessure", "disciplines_a_eviter": ["course"]}):
    verifier("THÈME DU BLOC" not in route(etat), f"{etat['etat']} : le thème attend, la récupération passe avant")

banc.titre("T9b - Sport absent de l'épreuve")
from services.coach_unifier import formater_cadre_profil_unifie  # noqa: E402
from services.excel_service import _construire_en_tete_objectif  # noqa: E402
from services.excel_trame import _prestructurer_creneaux_semaine  # noqa: E402
from services.garde_fous import normaliser_et_valider_seances_semaine  # noqa: E402
from services.regles_profil import _jours_fixes_par_discipline, extraire_flags_profil, lignes_jours_fixes  # noqa: E402
from services.strategie_blocs import _Contexte, _prompt_strategie, sports_du_plan  # noqa: E402

DIX_KM = {
    "nom_profil": "10 km", "format_epreuve": "10 km", "nb_natation": 2, "nb_velo": 2, "nb_course": 3, "nb_renfo": 1,
    "quotas_ia_auto_natation": True, "quotas_ia_auto_velo": True, "quotas_ia_auto_course": False, "quotas_ia_auto_renfo": False,
    "jours_fixes": {"natation": ["Lundi", "Jeudi"]}, "volume_hebdo_cible_h": 6.0,
}
cadre = formater_cadre_profil_unifie(DIX_KM)
verifier("Natation : AUCUNE séance" in cadre and "Natation : Lundi" not in cadre, "10 km, natation en IA auto : aucune séance ni jour fixe")
verifier("Vélo : IA AUTO, sport FACULTATIF" in cadre, "10 km, vélo en IA auto : complément facultatif")
egal("seule la course à pied a des séances de thème", sports_du_plan(DIX_KM), ["course"])
egal("jours fixes de natation ignorés", (_jours_fixes_par_discipline(DIX_KM), lignes_jours_fixes(DIX_KM)), ({}, []))
egal("l'export affiche ce qui est appliqué", _construire_en_tete_objectif(DIX_KM)["quotas_profil"]["natation"], 0)
trame = _prestructurer_creneaux_semaine(DIX_KM, 360, "Base", False)
verifier(trame and not any("nat" in str(c["discipline"]).lower() for c in trame), "trame Excel sans natation")
semaine_ia = [
    {"jour": j, "discipline": d, "duree_min": m, "distance_km": km, "intensite": "Z2", "contenu": "x"}
    for j, d, m, km in (("Lundi", "Natation", 45, 2.0), ("Mardi", "Course à pied", 50, 9.0), ("Mercredi", "Vélo", 60, 25.0))
]
gardees = [s["discipline"] for s in normaliser_et_valider_seances_semaine(semaine_ia, DIX_KM, ATHLETE)]
verifier("Natation" not in gardees and "Vélo" in gardees, "natation ajoutée par l'IA : retirée, le vélo reste", gardees)
strat = construire_strategie(decouper_blocs(charge), DIX_KM, evaluation, None)
verifier(all(b["sport"] == "course" and not b["entretien"] for b in strat["blocs"]), "aucun entretien imposé dans les blocs")
verifier("liste vide, un seul sport" in _prompt_strategie(_Contexte(decouper_blocs(charge), DIX_KM, evaluation), "", {}),
         "l'IA n'a pas d'entretien à choisir")

from services.gemini_macro_planner import _plafonner_planchers_sorties_longues  # noqa: E402

depart = {"sortie_longue_velo_min": 180, "sortie_longue_course_min": 90, "sortie_longue_course_km": 15.0}
_plafonner_planchers_sorties_longues(depart, DIX_KM)
egal("pas de sortie longue vélo exigée, la course longue reste", (depart["sortie_longue_velo_min"], depart["sortie_longue_course_min"]), (0, 90))

for cas, modif, attendu in (
    ("quota fixe de 2 : respecté", {"quotas_ia_auto_natation": False}, (False, 2)),
    ("consigne qui parle de natation : l'IA choisit", {"consignes_specifiques": "J'aime nager le lundi"}, (True, 2)),
    ("triathlon : l'IA choisit", {"format_epreuve": "Triathlon Olympique (1,5 / 40 / 10 km)"}, (True, 2)),
    ("épreuve non reconnue : l'IA choisit", {"format_epreuve": "Mon format"}, (True, 2)),
    ("cyclosportive : pas de natation", {"format_epreuve": "Cyclosportive 120 km"}, (False, 0)),
    ("triathlon pendant la préparation : l'IA choisit", {"objectifs_intermediaires": [
        {"nom": "Tri", "date": (date.today() + timedelta(days=60)).isoformat(), "sport": "triathlon", "distance": "S", "niveau": 2}]}, (True, 2)),
):
    f = extraire_flags_profil({**DIX_KM, **modif})
    egal(cas, (f["q_nat_auto"], f["nb_natation"]), attendu)

banc.titre("T10 - Plan venu d'ailleurs et base d'une version précédente")
from services.excel_service import importer_fichier_excel  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    importer_fichier_excel(xlsx, "plan.xlsx")
egal("importer un Excel efface les anciens thèmes", r_macro.lire_blocs(), {"actif": False, "blocs": []})
verifier("THÈME DU BLOC" not in route(), "le coach hebdomadaire fonctionne sans thème")
for table, colonne in (("profil_athlete", "forces_faiblesses"), ("macro_generation_en_cours", "strategie_blocs_json")):
    with sqlite3.connect(config.DB_PATH) as c:
        sql = c.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
    import core.database as bdd  # noqa: E402

    ancienne = DOSSIER / f"ancienne_{table}.db"
    with sqlite3.connect(ancienne) as c:
        c.execute(re.sub(r",\s*" + colonne + r"\b[^,)]*", "", sql))
        avant = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
    vraie, bdd.DB_PATH = bdd.DB_PATH, str(ancienne)
    try:
        bdd.init_db()
    finally:
        bdd.DB_PATH = vraie
    c = sqlite3.connect(ancienne)
    apres = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
    c.close()
    egal(f"{table}.{colonne} ajoutée à une ancienne base", (colonne in avant, colonne in apres), (False, True))

banc.terminer()
