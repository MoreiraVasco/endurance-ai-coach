"""
Parcours Garmin après la refonte : _sync_garmin_sync réel (client Garmin simulé), Z2 automatique, enregistrement
des séances sans origine (source_donnees NULL), restauration et enrichissement. Aucun appel réseau.
"""
import os
import sqlite3
import sys

import banc

DOSSIER = banc.preparer("garmin_inchange", GEMINI_API_KEY="cle-factice", GARMIN_EMAIL="factice@example.invalid",
                        GARMIN_PASSWORD="factice")
BASE = str(DOSSIER / "essai.db")
os.makedirs(DOSSIER / "garmin_jetons", exist_ok=True)

import donnees_exemple  # noqa: E402

donnees_exemple.creer_base()

from core.database import get_connection, init_db  # noqa: E402

init_db()
import routers.workouts as w  # noqa: E402



verifier = banc.verifier

class ClientGarminFactice:
    def get_activities_by_date(self, debut, fin):
        return [
            {"activityId": 99000000001, "startTimeLocal": "2026-12-09 07:00:00", "activityType": {"typeKey": "running"}},
            {"activityId": 99000000002, "startTimeLocal": "2026-12-10 18:00:00", "activityType": {"typeKey": "cycling"}},
        ]

    def get_activity(self, act_id):
        return {"activityName": "Séance", "startTimeLocal": "2026-12-09 07:00:00", "activityType": {"typeKey": "running"}}


collectees = []


def collecte_factice(client, act_id, act, profil=None):
    collectees.append((act_id, profil["plafond_z2_bpm"]))
    return {
        "date_act": str(act.get("startTimeLocal"))[:10], "sport": act["activityType"]["typeKey"], "nom_seance": "Garmin",
        "distance_km": 10.0, "duree_min": 50.0, "bpm_moy": 140, "bpm_max": 160, "temps_z2_min": 40.0,
        "temps_z3_plus_min": 10.0, "decouplage_pct": 2.0, "puissance_moy": 0, "np_watts": 0, "variability_index": 0.0,
        "cadence_moy": 170, "te_aerobie": 3.0, "te_anaerobie": 1.0, "training_load": 80.0, "tss": 0.0,
        "denivele_pos": 50, "swolf": 0, "dynamiques": {}, "laps": [], "zones_fc": [], "courbe": [],
    }


w.connecter_garmin = lambda: ClientGarminFactice()
w.synchroniser_etat_physiologique = lambda client, dates: {"jours": 7, "hrv": 7, "fc_repos": 7, "sommeil": 7, "readiness": 7, "erreurs": {}}
w.collecter_telemetrie_activite = collecte_factice

# Z2 automatique actif avec un plafond volontairement faux : la synchro doit le recalculer avant la collecte
with get_connection() as conn:
    attendu = w.calculer_z2_automatique(conn)["plafond_z2_bpm"]
    conn.execute("UPDATE profil_athlete SET z2_auto = 1, plafond_z2_bpm = ? WHERE id = 1", (attendu - 7,))
    for i in ("99000000001", "99000000002"):
        conn.execute("DELETE FROM activites WHERE activity_id = ?", (i,))
        conn.execute("DELETE FROM activites_ignorees WHERE activity_id = ?", (i,))

bilan = w._sync_garmin_sync()
verifier(bilan["nouvelles_seances"] == 2 and bilan["recuperation"]["hrv"] == 7, f"synchro Garmin : {bilan}")
verifier(all(p == attendu for _, p in collectees), f"plafond Z2 recalculé avant la collecte : {collectees} (attendu {attendu})")
c = sqlite3.connect(BASE)
plafond = c.execute("SELECT plafond_z2_bpm FROM profil_athlete WHERE id = 1").fetchone()[0]
verifier(plafond == attendu, f"plafond enregistré : {plafond}")
lignes = c.execute("SELECT activity_id, sport, source_donnees FROM activites WHERE activity_id IN ('99000000001', '99000000002') ORDER BY 1").fetchall()
verifier(lignes == [("99000000001", "running", None), ("99000000002", "cycling", None)], f"séances Garmin sans origine : {lignes}")

# Deuxième synchro : rien de nouveau ; z2_auto désactivé : plafond manuel respecté
c.execute("UPDATE profil_athlete SET z2_auto = 0, plafond_z2_bpm = 144 WHERE id = 1")
c.commit()
collectees.clear()
bilan = w._sync_garmin_sync()
plafond = c.execute("SELECT plafond_z2_bpm FROM profil_athlete WHERE id = 1").fetchone()[0]
verifier(bilan["nouvelles_seances"] == 0 and not collectees and plafond == 144, f"2e synchro, plafond manuel gardé : {bilan['nouvelles_seances']} {plafond}")

# Enrichissement Garmin : réécrit la séance, l'origine reste NULL
n = w._enrichir_activites_sync()
src = c.execute("SELECT source_donnees FROM activites WHERE activity_id = '99000000001'").fetchone()[0]
verifier(n >= 2 and src is None, f"enrichissement Garmin : {n} séance(s), origine {src}")

# Une séance COROS enrichie garde son origine si une réécriture ne la précise pas (COALESCE)
from core.repo_activites import sauvegarder_activite  # noqa: E402
with get_connection() as conn:
    d = collecte_factice(None, "x", {"startTimeLocal": "2026-12-01 07:00:00", "activityType": {"typeKey": "running"}}, {"plafond_z2_bpm": 150})
    sauvegarder_activite(conn, "coros_100_1", {**d, "source_donnees": "coros_fit"})
    sauvegarder_activite(conn, "coros_100_1", d)
src = c.execute("SELECT source_donnees FROM activites WHERE activity_id = 'coros_100_1'").fetchone()[0]
verifier(src == "coros_fit", f"origine conservée par une réécriture sans origine : {src}")
c.close()

banc.terminer()
