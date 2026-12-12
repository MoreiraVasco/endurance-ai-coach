"""
État de forme déclaré avant la génération du coach hebdomadaire (fenêtre « Ton état cette semaine ») : consigne
transmise au coach, sports à éviter retirés par le garde-fou, remplacements bornés aux séances libérées, validation
des entrées, enregistrement avec le rapport. Règles : README, section « État de forme de la semaine ». Aucun réseau.
"""
import contextlib
import io
import json
from collections import Counter
from datetime import date

import banc

DOSSIER = banc.preparer("etat_forme")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

from pydantic import ValidationError  # noqa: E402

import routers.coach as r_coach  # noqa: E402
import services.prompts as prompts  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repositories import get_historique_plans_coach  # noqa: E402
from core.repo_profils import get_profil_athlete  # noqa: E402
from core.utils import canoniser_discipline  # noqa: E402
from services.garde_fous import normaliser_et_valider_seances_semaine  # noqa: E402

verifier, egal = banc.verifier, banc.egal


def seance_gemini(jour, discipline, duree, km, volume):
    return {"jour": jour, "discipline": discipline, "duree_min": duree, "distance_km": km, "volume": volume,
            "intensite": "Z2", "cible_cardio_allure": "", "consignes": "Endurance", "nutrition": "",
            "justification_ecart_excel": "", "etapes_garmin": []}


# Gemini simulé qui ignore volontairement la blessure : course et enchaînement vélo-course le week-end (jamais passé)
REPONSE = {
    "bilan_semaine": "Semaine régulière.", "points_forts": [], "alertes_fatigue": [],
    "ajustements_cles": ["État pris en compte : course retirée, natation renforcée."],
    "programme_semaine_suivante": [
        seance_gemini("Samedi", "Vélo", 180, 80, "3h"),
        seance_gemini("Samedi", "Enchaînement vélo-course", 75, 30, "1h15"),
        seance_gemini("Dimanche", "Course à pied", 80, 14, "14 km"),
        seance_gemini("Dimanche", "Natation", 45, 1.8, "1 800 m"),
    ],
}


def generer(etat):
    """Route du coach hebdo avec un état (dict ou None) ; renvoie (plan, prompt envoyé à Gemini)."""
    g.reinitialiser([g.ok(REPONSE)])
    corps = r_coach.EtatFormeInput(**etat).model_dump() if etat is not None else None
    with contextlib.redirect_stdout(io.StringIO()):
        plan = r_coach._generer_training_sync(corps)
    return plan, g.texte_prompt(g.REQUETES[0])


def familles(plan):
    return [canoniser_discipline(s["discipline"]) for s in plan["programme_semaine_suivante"] if s["discipline"] != "Repos"]


banc.titre("E1 - Sans état : aucun bloc dans le prompt, rien retiré")
plan, prompt = generer(None)
verifier("ÉTAT DE FORME DÉCLARÉ" not in prompt, "pas de bloc état de forme dans le prompt")
verifier("course" in familles(plan) and "brick" in familles(plan), "course et enchaînement gardés", familles(plan))
verifier(not plan.get("etat_forme_declare"), "aucun état enregistré avec le plan")

banc.titre("E2 - Blessure, course à éviter : consigne prioritaire, course et enchaînement retirés")
plan, prompt = generer({"etat": "blessure", "precisions": "Douleur genou droit en descente (4/10), vélo OK",
                        "disciplines_a_eviter": ["course"]})
verifier("ÉTAT DE FORME DÉCLARÉ" in prompt and "Douleur genou droit" in prompt, "bloc état de forme et précisions transmis")
verifier(prompt.index("ÉTAT DE FORME DÉCLARÉ") < prompt.index("DONNÉES TÉLÉMÉTRIQUES"), "état placé avant les données")
verifier("course" not in familles(plan) and "brick" not in familles(plan), "aucune course ni enchaînement",
         familles(plan))
verifier("velo" in familles(plan) and "natation" in familles(plan), "vélo et natation gardés", familles(plan))
verifier(any("déclarée" in c for c in plan.get("corrections_garde_fous", [])), "retrait annoncé dans les corrections",
         plan.get("corrections_garde_fous"))
egal("état enregistré avec le plan", (plan.get("etat_forme_declare") or {}).get("etat"), "blessure")
with get_connection() as conn:
    sauve = json.loads(conn.execute("SELECT contenu_json FROM coach_rapports ORDER BY id DESC LIMIT 1").fetchone()[0])
    dernier = get_historique_plans_coach(conn, limit=1)[-1]
egal("état enregistré dans le rapport", sauve.get("etat_forme_declare", {}).get("etat"), "blessure")
verifier(dernier.get("etat_forme_declare", {}).get("libelle"), "état transmis au coach de la semaine suivante", dernier)

banc.titre("E3 - Fatigue, maladie, en forme, rien à signaler : consigne transmise, aucun retrait par le garde-fou")
for etat in ({"etat": "fatigue", "precisions": "mal dormi"}, {"etat": "malade"}, {"etat": "bien"},
             {"etat": "rien", "precisions": "déplacement mercredi"}):
    plan, prompt = generer(etat)
    verifier("course" in familles(plan) and "brick" in familles(plan), f"{etat['etat']} : aucune séance retirée",
             familles(plan))
    verifier(not any("déclarée" in c for c in plan.get("corrections_garde_fous", [])),
             f"{etat['etat']} : aucune correction liée à l'état")
    if etat["etat"] in ("fatigue", "malade"):
        verifier("ÉTAT DE FORME DÉCLARÉ" in prompt, f"{etat['etat']} : consigne transmise au coach")
    if etat.get("precisions"):
        verifier(etat["precisions"] in prompt, f"{etat['etat']} : précisions transmises")

banc.titre("E4 - Validation des entrées")
try:
    r_coach.EtatFormeInput(etat="zombie")
    verifier(False, "état inconnu refusé")
except ValidationError:
    verifier(True, "état inconnu refusé (HTTP 422)")
try:
    r_coach.EtatFormeInput(etat="blessure", precisions="x" * 501)
    verifier(False, "précisions de plus de 500 caractères refusées")
except ValidationError:
    verifier(True, "précisions de plus de 500 caractères refusées")
norm = prompts.normaliser_etat_forme({"etat": "BLESSURE", "precisions": "  genou   droit ",
                                      "disciplines_a_eviter": ["course", "ski", "Velo"]})
verifier(norm and norm["etat"] == "blessure" and norm["precisions"] == "genou droit"
         and set(norm["disciplines_a_eviter"]) == {"course", "velo"}, "normalisation (casse, espaces, sport inconnu)", norm)
egal("état absent : ignoré", prompts.normaliser_etat_forme(None), None)
egal("état inconnu : ramené à « rien à signaler », les sports à éviter restent",
     {k: v for k, v in prompts.normaliser_etat_forme({"etat": "?", "disciplines_a_eviter": ["course", "golf"]}).items()
      if k in ("etat", "disciplines_a_eviter")}, {"etat": "rien", "disciplines_a_eviter": ["course"]})

banc.titre("E5 - Semaine de course et vélo à éviter : pas de déblocage vélo ajouté la veille")
with get_connection() as conn:
    pa = get_profil_athlete(conn)
journal: list[str] = []
res = normaliser_et_valider_seances_semaine(
    [{"jour": "Mardi", "discipline": "Vélo", "duree_min": 60}, {"jour": "Mercredi", "discipline": "Natation", "duree_min": 45}],
    {"date_competition": "2026-12-13", "format_epreuve": "Triathlon longue distance (3,8 / 180 / 42,2 km)", "nom_competition": "Test",
     "jours_repos": [], "jours_fixes": {}, "quotas_ia_auto": 1},
    pa, lundi_semaine=date(2026, 12, 7), journal=journal,
    disciplines_a_eviter=["velo"], motif_eviction="blessure déclarée, discipline à éviter",
)
egal("aucun vélo dans la semaine de course", [s["jour"] for s in res if canoniser_discipline(s["discipline"]) == "velo"], [])

banc.titre("E6 - Remplacement d'un sport à éviter : borné aux séances libérées, jamais pour un sport au quota 0")
MOTIF = {"motif_eviction": "blessure déclarée, discipline à éviter"}
AUTO_COURSE = {"quotas_ia_auto_natation": 0, "quotas_ia_auto_velo": 0, "quotas_ia_auto_course": 1, "quotas_ia_auto_renfo": 0}


def profil(**k):
    base = {"quotas_ia_auto": 0, "nb_natation": 2, "nb_velo": 2, "nb_course": 3, "nb_renfo": 1,
            "jours_repos": ["Vendredi"], "jours_fixes": {}, "sortie_longue_ia_auto": 1}
    base.update(k)
    return base


def seance(jour, disc):
    return {"jour": jour, "discipline": disc, "duree_min": 50}


def compter(seances, prof, **kw):
    res = normaliser_et_valider_seances_semaine(seances, prof, {}, journal=[], **kw)
    return Counter(canoniser_discipline(s["discipline"]) for s in res if s["discipline"] != "Repos")


NAT4 = [seance(j, "Natation") for j in ("Lundi", "Mardi", "Mercredi", "Jeudi")]
c = compter(NAT4 + [seance("Samedi", "Vélo"), seance("Dimanche", "Course à pied")], profil(), disciplines_a_eviter=["course"], **MOTIF)
egal("a) course à éviter (quota 3) : 4 natations gardées pour un quota de 2", (c["natation"], c["course"]), (4, 0))
c = compter(NAT4 + [seance("Samedi", "Natation"), seance("Dimanche", "Natation")], profil(), disciplines_a_eviter=["course"], **MOTIF)
egal("b) 6 natations : 2 + 3 remplacements = 5 gardées", c["natation"], 5)
c = compter(NAT4[:2] + [seance("Samedi", "Vélo")], profil(nb_natation=0), disciplines_a_eviter=["course"], **MOTIF)
egal("c) natation au quota 0 : aucune natation malgré la blessure", c["natation"], 0)
c = compter(list(NAT4), profil())
egal("d) sans sport à éviter : quota de 2 natations", c["natation"], 2)
c = compter(NAT4 + [seance("Mardi", "Course à pied"), seance("Jeudi", "Course à pied")], profil(**AUTO_COURSE),
            disciplines_a_eviter=["course"], **MOTIF)
egal("e) course en IA auto, 2 courses retirées : 2 remplacements", (c["natation"], c["course"]), (4, 0))
c = compter(list(NAT4), profil(), disciplines_a_eviter=["course"], quotas_consommes={"course": 2}, **MOTIF)
egal("f) course déjà faite 2 fois sur 3 : un seul remplacement", c["natation"], 3)
c = compter(NAT4 + [seance(j, "Course à pied") for j in ("Lundi", "Mardi", "Mercredi", "Jeudi", "Samedi", "Dimanche", "Dimanche")],
            profil(), disciplines_a_eviter=["velo", "renfo"], **MOTIF)
verifier(c["velo"] == 0 and c["natation"] + c["course"] <= 2 + 3 + 3,
         "g) vélo et renfo à éviter : remplacements bornés aux 3 séances libérées", dict(c))
c = compter(NAT4 + [seance("Samedi", "Natation")], profil(**AUTO_COURSE), disciplines_a_eviter=["course"],
            seances_habituelles={"course": 2.6, "natation": 1.0}, **MOTIF)
egal("h) course en IA auto, habitude 2,6 séances/sem : 3 remplacements", c["natation"], 5)
c = compter(NAT4 + [seance("Samedi", "Natation")], profil(**AUTO_COURSE), disciplines_a_eviter=["course"],
            seances_habituelles={"course": 2.6}, quotas_consommes={"course": 1}, **MOTIF)
egal("i) idem avec une course déjà faite : 2 remplacements", c["natation"], 4)
c = compter(list(NAT4), profil(**AUTO_COURSE), disciplines_a_eviter=["course"], seances_habituelles={"course": None}, **MOTIF)
egal("j) habitude inconnue : aucun remplacement, quota de 2", c["natation"], 2)

banc.terminer()
