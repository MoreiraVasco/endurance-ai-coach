"""
Fréquence cardiaque et zones (services/metrics_service, services/garmin_service) : FC de repos de référence (nuits
mesurées, relevés de journée, valeur par défaut), FC max estimée (pics isolés écartés), plafond Z2 automatique
(Karvonen 68 % FCR), temps en zones, synchro de récupération Garmin simulée, charge TRIMP, carte FC repos du tableau
de bord, contexte du coach et préfixe des séances envoyées à Garmin. Données fabriquées, aucun appel réseau.
"""
import json
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("fc_zones")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

import services.coach_unifier as cu  # noqa: E402
import services.garmin_seances as gsea  # noqa: E402
import services.garmin_service as gs  # noqa: E402
import services.metrics_service as ms  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repositories import get_donnees_dashboard  # noqa: E402
from core.repo_profils import get_profil_entrainement_actif  # noqa: E402

verifier, egal = banc.verifier, banc.egal

AUJ = date.today()
REF = AUJ.isoformat()


def il_y_a(n: int) -> str:
    return (AUJ - timedelta(days=n)).isoformat()


def remplir_repos(lignes) -> None:
    """lignes : (il y a n jours, fc_repos, hrv_nuit)."""
    with get_connection() as conn:
        conn.execute("DELETE FROM etat_physiologique")
        for n, fc, hrv in lignes:
            conn.execute("INSERT INTO etat_physiologique (date_jour, fc_repos, hrv_nuit) VALUES (?, ?, ?)",
                         (il_y_a(n), fc, hrv))


def repos(**k) -> dict:
    with get_connection() as conn:
        return ms.estimer_fc_repos_reference(conn, REF, **k)


def ajouter_activite(act_id, n, sport, minutes, bpm_moy, bpm_max, courbe=None) -> None:
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO activites (activity_id, date_act, sport, nom_seance, distance_km, duree_min, bpm_moy, bpm_max,"
            " courbe_json) VALUES (?, ?, ?, ?, 10, ?, ?, ?, ?)",
            (act_id, il_y_a(n) + " 08:00:00", sport, act_id, minutes, bpm_moy, bpm_max,
             json.dumps(courbe) if courbe is not None else None))


def courbe_montante(pic: int, nb: int = 40) -> list:
    """Courbe régulière de 120 BPM jusqu'à `pic` (le 98e centile vaut à peu près `pic`)."""
    return [{"t": i * 0.5, "hr": 120 + round((pic - 120) * i / (nb - 1))} for i in range(nb)]


# ---------------------------------------------------------------------------------------------------------------
banc.titre("Z1 - FC de repos de référence (30 derniers jours)")
remplir_repos([])
r = repos()
verifier(r["fc_repos_bpm"] == ms.FC_REPOS_PAR_DEFAUT and "défaut" in r["methode"], "aucun relevé : valeur par défaut", r)
remplir_repos([(1, 60, None), (2, 58, None)])
r = repos()
verifier(r["fc_repos_bpm"] == 58 and r["nb_nuits"] == 0, "moins de 3 relevés de journée : le plus bas", r)
remplir_repos([(1, 60, None), (2, 62, None), (3, 64, None), (4, 58, None), (5, 70, None)])
r = repos()
verifier(r["fc_repos_bpm"] == 60 and "quartile bas" in r["methode"],
         "relevés de journée seulement : quartile bas (une journée ne peut que surestimer)", r)
remplir_repos([(1, 47, 70), (2, 49, 65), (3, 48, None), (4, 62, None), (5, 65, None)])
with get_connection() as conn:  # la 3e nuit est reconnue par un score de sommeil, sans HRV
    conn.execute("UPDATE etat_physiologique SET score_sommeil = 80 WHERE date_jour = ?", (il_y_a(3),))
r = repos()
verifier(r["fc_repos_bpm"] == 48 and r["nb_nuits"] == 3 and r["nb_releves"] == 5,
         "nuits mesurées (HRV ou score de sommeil) : leur médiane prime sur les relevés de journée", r)
remplir_repos([(1, 47, 70), (2, 125, 60), (3, 25, 60), (40, 40, 60)])
r = repos()
verifier(r["fc_repos_bpm"] == 47 and r["nb_releves"] == 1,
         "valeurs hors 30-120 BPM et relevés de plus de 30 jours ignorés", r)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("Z2 - FC max estimée (12 derniers mois, course et vélo)")
with get_connection() as conn:
    conn.execute("DELETE FROM activites")
    f = ms.estimer_fc_max(conn, REF)
verifier(f["fc_max_bpm"] == ms.FC_MAX_PAR_DEFAUT and f["seance_reference"] is None,
         "aucune séance : valeur par défaut", f)
ajouter_activite("cap_190", 10, "running", 50, 160, 190, courbe_montante(188))
with get_connection() as conn:
    f = ms.estimer_fc_max(conn, REF)
verifier(f["fc_max_bpm"] == 190 and "unique" in f["methode"], "une seule séance : sa FC max", f)
ajouter_activite("velo_pic", 20, "cycling", 90, 140, 215, courbe_montante(180))   # pic isolé : 98e centile
ajouter_activite("cap_sans_courbe", 30, "running", 45, 155, 186)                  # pas de courbe : FC max Garmin
ajouter_activite("natation_199", 5, "lap_swimming", 45, 150, 199)                 # natation : ignorée
ajouter_activite("cap_ancienne", 400, "running", 45, 170, 205, courbe_montante(204))  # plus d'un an : ignorée
with get_connection() as conn:
    f = ms.estimer_fc_max(conn, REF)
egal("pic isolé du vélo remplacé par la courbe, natation et séance de plus d'un an ignorées : 3 séances",
     f["nb_seances"], 3)
verifier(f["fc_max_bpm"] == 186 and f["seance_reference"] == {"date": il_y_a(30), "sport": "running"},
         "FC max retenue : la 2e plus haute (190, 186, 180), une valeur aberrante ne suffit pas", f)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("Z3 - Plafond Z2 automatique (Karvonen 68 % de la FC de réserve)")
remplir_repos([(1, 47, 70), (2, 49, 65), (3, 48, 66)])
with get_connection() as conn:
    z = ms.calculer_z2_automatique(conn, REF)
egal("FC repos 48, FC max 186 : 48 + 0,68 x 138 = 142", (z["fc_repos_bpm"], z["fc_max_estimee_bpm"], z["plafond_z2_bpm"]),
     (48, 186, 142))
verifier("Karvonen" in z["detail_calcul"] and "142 BPM" in z["detail_calcul"], "détail du calcul lisible", z["detail_calcul"])
remplir_repos([(1, 100, 70)])
with get_connection() as conn:
    conn.execute("DELETE FROM activites")
    conn.execute("INSERT INTO activites (activity_id, date_act, sport, duree_min, bpm_max) VALUES "
                 "('a', ?, 'running', 40, 220), ('b', ?, 'running', 40, 220)", (il_y_a(1), il_y_a(2)))
    z = ms.calculer_z2_automatique(conn, REF)
egal("valeurs extrêmes : plafond borné à 175", z["plafond_z2_bpm"], 175)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("Z4 - Répartition du temps en zones")
PLAFOND = 152
courbe = [{"t": round(i * 360 / 154, 2), "hr": 140 if i % 10 < 7 else 160} for i in range(154)]
z2, z3 = ms.repartir_temps_zones(courbe, 360.0, 145, PLAFOND)
egal("sortie de 6 h échantillonnée à 154 points : les deux temps totalisent la durée", round(z2 + z3, 1), 360.0)
egal("6 h : part en Z2 au prorata des points (109 sur 154)", z2, round(360 * 109 / 154, 1))
courbe = [{"t": i * 0.5, "hr": 135} for i in range(60)] + [{"t": 50 + i * 0.5, "hr": 165} for i in range(60)]
z2, z3 = ms.repartir_temps_zones(courbe, 60.0, 150, PLAFOND)
verifier(round(z2 + z3, 1) == 60.0 and abs(z2 - z3) <= 2,
         "footing de 60 min avec 20 min de pause montre en marche : la pause ne compte presque pas", (z2, z3))
egal("sans courbe, FC moyenne 140 : tout en Z2", ms.repartir_temps_zones([], 45.0, 140, PLAFOND), (45.0, 0.0))
egal("sans courbe, FC moyenne 160 : tout au-dessus", ms.repartir_temps_zones(None, 45.0, 160, PLAFOND), (0.0, 45.0))
egal("sans FC : rien", ms.repartir_temps_zones([], 45.0, 0, PLAFOND), (0.0, 0.0))
with get_connection() as conn:
    conn.execute("DELETE FROM activites")
ajouter_activite("long", 3, "cycling", 360, 145, 170, courbe_montante(170, 154))
ajouter_activite("court", 2, "running", 45, 160, 175, courbe_montante(175, 20))
ajouter_activite("sans_courbe", 1, "running", 40, 140, 150)
with get_connection() as conn:
    nb = ms.recalculer_temps_z2_activites(conn, PLAFOND)
    lignes = conn.execute("SELECT activity_id, duree_min, temps_z2_min, temps_z3_plus_min FROM activites").fetchall()
egal("recalcul sur toutes les séances", nb, 3)
egal("chaque séance : Z2 + au-dessus = durée",
     [(a, round(z + y, 1)) for a, d, z, y in lignes], [(a, round(d, 1)) for a, d, z, y in lignes])

# ---------------------------------------------------------------------------------------------------------------
banc.titre("Z5 - Synchro récupération (Garmin simulé) : FC de repos haute conservée, implausible écartée")
remplir_repos([(20, 95, None)])


class FauxGarmin:
    def get_rhr_day(self, jour):
        valeur = {il_y_a(3): 85, il_y_a(2): 125}.get(jour, 49)
        return {"allMetrics": {"metricsMap": {"WELLNESS_RESTING_HEART_RATE": [{"value": valeur}]}}}

    def get_hrv_data(self, jour):
        return {"hrvSummary": {"lastNightAvg": 70}} if jour == il_y_a(1) else {}

    def get_sleep_data(self, jour):
        return {}

    def get_training_readiness(self, jour):
        if jour == il_y_a(4):
            raise RuntimeError("panne simulée")
        return []


bilan = gs.synchroniser_etat_physiologique(FauxGarmin())
with get_connection() as conn:
    fc = dict(conn.execute("SELECT date_jour, fc_repos FROM etat_physiologique").fetchall())
egal("bilan : 7 jours, 6 FC de repos plausibles, 1 HRV",
     {k: bilan[k] for k in ("jours", "fc_repos", "hrv")}, {"jours": 7, "fc_repos": 6, "hrv": 1})
verifier("readiness" in bilan["erreurs"] and "panne simulée" in bilan["erreurs"]["readiness"],
         "échec de lecture résumé dans le bilan (plus silencieux)", bilan["erreurs"])
egal("relevé d'il y a 20 jours (hors fenêtre) conservé", fc.get(il_y_a(20)), 95)
egal("FC de repos haute (85) conservée telle quelle", fc.get(il_y_a(3)), 85)
egal("FC de repos implausible (125) non enregistrée", fc.get(il_y_a(2)), None)
r = repos()
verifier(r["fc_repos_bpm"] == 49 and r["nb_nuits"] == 1, "référence après synchro : la seule nuit mesurée (49)", r)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("Z6 - Charge estimée (TRIMP / TSS) avec les valeurs de l'athlète")
generique = gs._estimer_charge_si_absente(60, 140, 0, 240, "running")
athlete = gs._estimer_charge_si_absente(60, 140, 0, 240, "running", 47, 201)
egal("valeurs incohérentes (repos 150, max 160) : repli sur les valeurs génériques 52 / 200",
     gs._estimer_charge_si_absente(60, 140, 0, 240, "running", 150, 160), generique)
verifier(athlete != generique and athlete > 0, "FC de l'athlète prise en compte", (generique, athlete))
egal("vélo avec puissance : TSS (1 h à la FTP = 100)", gs._estimer_charge_si_absente(60, 0, 240, 240, "cycling"), 100.0)
egal("natation sans capteur : 0,85 par minute", gs._estimer_charge_si_absente(40, 0, 0, 240, "lap_swimming"), 34.0)
egal("durée nulle : 0", gs._estimer_charge_si_absente(0, 140, 0, 240, "running"), 0.0)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("Z9 - Tableau de bord : carte FC repos")
with get_connection() as conn:
    _, _, physio = get_donnees_dashboard(conn)
egal("dernière FC de repos, sa date, mesurée de nuit, référence",
     {k: physio[k] for k in ("fc_repos", "fc_repos_date", "fc_repos_de_nuit", "fc_repos_reference")},
     {"fc_repos": 49, "fc_repos_date": il_y_a(0) if fc.get(il_y_a(0)) else il_y_a(1), "fc_repos_de_nuit":
      fc.get(il_y_a(0)) is None, "fc_repos_reference": 49})
verifier("nuit" in physio["fc_repos_reference_methode"], "méthode de la référence affichée",
         physio["fc_repos_reference_methode"])

banc.titre("Z10 - Contexte du coach : FC de repos et fiabilité de chaque jour")
with get_connection() as conn:
    ctx = cu.construire_contexte_unifie_athlete(conn, reference_date=REF)
jours = {j["date"]: j for j in ctx["recuperation_7_derniers_jours"]}
verifier(jours.get(il_y_a(1), {}).get("mesure_de_nuit") is True and jours.get(il_y_a(3), {}).get("mesure_de_nuit") is False,
         "chaque jour indique si la FC de repos a été mesurée de nuit",
         [(j["date"], j["fc_repos_bpm"], j["mesure_de_nuit"]) for j in ctx["recuperation_7_derniers_jours"]])
verifier(isinstance(ctx["seuils_physiologiques"]["plafond_z2_bpm"], int), "plafond Z2 transmis au coach",
         ctx["seuils_physiologiques"]["plafond_z2_bpm"])

# ---------------------------------------------------------------------------------------------------------------
banc.titre("Z7 - Préfixe des séances envoyées à Garmin")
CAS_PREFIXE = [
    ("longue distance 2027", {"format_epreuve": "Triathlon longue distance (3,8 / 180 / 42,2 km)", "date_competition": "2027-05-08"}, "LD27"),
    ("mi-distance en 2028", {"format_epreuve": "Triathlon mi-distance (1,9 / 90 / 21,1 km)", "date_competition": "2028-06-04"},
     "MD28"),
    ("ancien libellé mi-distance", {"format_epreuve": "Triathlon 70.3", "date_competition": "2028-06-04"}, "MD28"),
    ("format personnalisé", {"format_epreuve": "Trail 45 km", "nom_competition": "Ecotrail de Paris",
                             "date_competition": "2027-03-20"}, "Ecotrail 2027"),
    ("sans objectif", {}, "Coach IA"),
    ("sans profil", None, "Coach IA"),
]
for nom, p, attendu in CAS_PREFIXE:
    egal(nom, gsea.prefixe_seances_garmin(p), attendu)
for nom, p in [("Marathon", {"format_epreuve": "Marathon (42,2 km)", "date_competition": "2027-04-11"}),
               ("Semi", {"format_epreuve": "Semi-Marathon (21,1 km)", "date_competition": "2027-03-07"}),
               ("Olympique", {"format_epreuve": "Triathlon Olympique (1,5 / 40 / 10 km)", "date_competition": "2027-07-01"}),
               ("Longue distance sans date", {"format_epreuve": "Triathlon longue distance (3,8 / 180 / 42,2 km)", "date_competition": ""})]:
    prefixe = gsea.prefixe_seances_garmin(p)
    verifier(prefixe and prefixe != "Coach IA" and len(prefixe) <= 16
             and (("27" in prefixe) if p["date_competition"] else not any(c.isdigit() for c in prefixe)),
             f"{nom} : abréviation courte + année", prefixe)

envois = []
gsea.connecter_garmin = lambda: object()
gsea._post_garmin_api = lambda garmin, endpoint, payload: (envois.append((endpoint, payload)), {"workoutId": 4242})[1]
res = gsea.envoyer_et_planifier_workout({"discipline": "Vélo", "jour": "Samedi", "volume": "4h00 • 106.7 km",
                                       "date_iso": REF, "etapes_garmin": []})
with get_connection() as conn:
    attendu = gsea.prefixe_seances_garmin(get_profil_entrainement_actif(conn))
verifier(attendu == "LD" + str(EXEMPLE["date_course"].year)[2:] and res["nom_workout"].startswith(attendu),
         "envoi simulé : nom préfixé par l'objectif du profil actif", res["nom_workout"])
verifier(envois and envois[0][0] == "/workout-service/workout", "envoi simulé : séance créée puis planifiée",
         [e[0] for e in envois])

banc.terminer()
