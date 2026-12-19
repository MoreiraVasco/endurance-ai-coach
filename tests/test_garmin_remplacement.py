"""
Séance Garmin réimportée sous un nouveau numéro (ex. fichier enrichi avec la puissance BODY BIKE, l'originale
supprimée de Garmin Connect) : la synchro retire l'ancienne version, reporte ses liens au planning sur la nouvelle,
et ne touche à rien d'autre. Client Garmin simulé, aucun appel réseau.
"""
import sqlite3
from datetime import date, timedelta

import banc

DOSSIER = banc.preparer("garmin_remplacement", GARMIN_EMAIL="factice@example.invalid", GARMIN_PASSWORD="factice")
BASE = str(DOSSIER / "essai.db")

import donnees_exemple  # noqa: E402

donnees_exemple.creer_base()

from core.database import get_connection, init_db  # noqa: E402

init_db()
import routers.workouts as w  # noqa: E402
from core.repo_activites import reconcilier_activites_remplacees, sauvegarder_activite  # noqa: E402

verifier, egal = banc.verifier, banc.egal


def jour(n: int) -> str:
    return (date.today() - timedelta(days=n)).isoformat()


def seance(date_act: str, sport: str, duree_min: float, puissance: int = 0) -> dict:
    return {
        "date_act": date_act, "sport": sport, "nom_seance": "Garmin", "distance_km": 0.0, "duree_min": duree_min,
        "bpm_moy": 126, "bpm_max": 161, "temps_z2_min": duree_min, "temps_z3_plus_min": 0.0, "decouplage_pct": 0.0,
        "puissance_moy": puissance, "np_watts": 0, "variability_index": 0.0, "cadence_moy": 0, "te_aerobie": 2.3,
        "te_anaerobie": 0.0, "training_load": 60.0, "tss": 0.0, "denivele_pos": 0, "swolf": 0, "dynamiques": {},
        "laps": [], "zones_fc": [], "courbe": [],
    }


# En base avant la synchro
EN_BASE = {
    "99000000101": seance(jour(2), "indoor_cycling", 70.02),        # originale, supprimée de Garmin
    "99000000102": seance(jour(2), "indoor_cycling", 70.02, 188),   # sa version enrichie, déjà importée
    "99000000201": seance(jour(1), "running", 40.0),                # deux vraies séances identiques,
    "99000000202": seance(jour(1), "running", 40.0),                # toutes deux encore sur Garmin
    "99000000301": seance(jour(3), "running", 50.0),                # supprimée de Garmin, sans remplaçante
    "99000000401": seance(jour(5), "indoor_cycling", 60.0),         # originale ; sa version arrive à la synchro
}
# Nouvelles sur Garmin Connect (collectées pendant la synchro)
NOUVELLES = {
    "99000000402": seance(jour(5), "indoor_cycling", 60.01, 175),   # version enrichie de 401 (écart < 3 s)
    "99000000302": seance(jour(3), "running", 45.0),                # autre durée : pas un remplacement de 301
}
LISTE_GARMIN = ["99000000102", "99000000201", "99000000202", "99000000402", "99000000302"]


class ClientGarminFactice:
    def get_activities_by_date(self, debut, fin):
        return [
            {"activityId": int(i), "startTimeLocal": f"{(EN_BASE | NOUVELLES)[i]['date_act']} 17:24:42",
             "activityType": {"typeKey": (EN_BASE | NOUVELLES)[i]["sport"]}}
            for i in LISTE_GARMIN
        ]


w.connecter_garmin = lambda: ClientGarminFactice()
w.synchroniser_etat_physiologique = lambda client, dates: {"jours": 0, "erreurs": {}}
w.collecter_telemetrie_activite = lambda client, act_id, act, profil=None: NOUVELLES[act_id]

with get_connection() as conn:
    for act_id, d in EN_BASE.items():
        sauvegarder_activite(conn, act_id, d)
    for nom, lie in (("P1", "99000000101"), ("P2", "99000000102")):
        conn.execute(
            """
            INSERT INTO planning_macro_seances (semaine_code, date_seance, jour, discipline, statut_excel,
                                                contenu, activity_id_lie)
            VALUES ('S-ESSAI', ?, 'Lundi', 'Vélo', 'Fait', ?, ?)
            """,
            (jour(2), nom, lie),
        )

banc.titre("Synchro Garmin : versions réimportées")
bilan = w._sync_garmin_sync()
egal("séances importées", bilan["nouvelles_seances"], 2)
egal("séances remplacées", bilan["seances_remplacees"], 2)

c = sqlite3.connect(BASE)
ids = {r[0] for r in c.execute("SELECT activity_id FROM activites WHERE activity_id LIKE '99000000%'")}
egal("séances restantes", ids, {"99000000102", "99000000201", "99000000202", "99000000301",
                                "99000000302", "99000000402"})
ignorees = {r[0] for r in c.execute("SELECT activity_id FROM activites_ignorees")}
verifier(not ignorees & {"99000000101", "99000000401"}, "les originales ne vont pas dans la corbeille", ignorees)
p1 = c.execute("SELECT statut_excel, activity_id_lie FROM planning_macro_seances WHERE contenu = 'P1'").fetchone()
egal("séance du planning reportée sur la version enrichie", p1, ("Fait", "99000000102"))
p2 = c.execute("SELECT statut_excel, activity_id_lie FROM planning_macro_seances WHERE contenu = 'P2'").fetchone()
egal("séance validée à tort par la copie : repasse à faire", p2, ("À faire", None))
puissance = c.execute("SELECT puissance_moy FROM activites WHERE activity_id = '99000000402'").fetchone()[0]
egal("version enrichie importée avec sa puissance", puissance, 175)

banc.titre("Deuxième synchro : plus rien à remplacer")
bilan = w._sync_garmin_sync()
egal("2e synchro : rien de nouveau", (bilan["nouvelles_seances"], bilan["seances_remplacees"]), (0, 0))

banc.titre("Garde-fous")
with get_connection() as conn:
    egal("liste Garmin vide : rien n'est retiré", reconcilier_activites_remplacees(conn, set(), jour(30)), [])
    for act_id in ("manual_essai", "coros_123_1"):
        sauvegarder_activite(conn, act_id, seance(jour(6), "indoor_cycling", 30.0))
    sauvegarder_activite(conn, "99000000501", seance(jour(6), "indoor_cycling", 30.0))
    resultat = reconcilier_activites_remplacees(conn, {"99000000501"}, jour(30))
egal("séances manuelles et COROS jamais remplacées", resultat, [])
restantes = {r[0] for r in c.execute("SELECT activity_id FROM activites WHERE activity_id IN "
                                     "('manual_essai', 'coros_123_1', '99000000501')")}
egal("séances manuelles et COROS conservées", restantes, {"manual_essai", "coros_123_1", "99000000501"})
c.close()

banc.terminer()
