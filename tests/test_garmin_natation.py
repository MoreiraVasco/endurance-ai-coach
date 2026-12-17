"""
Natation en piscine venant de Garmin : les tours gardent leur distance au mètre près (une longueur de 25 m
n'est plus arrondie à 0,03 km, ce qui faussait l'allure), et les pauses, que Garmin ne type pas en piscine,
sont marquées REST. Client Garmin simulé, aucun appel réseau.
"""
import banc

DOSSIER = banc.preparer("garmin_natation", GARMIN_EMAIL="factice@example.invalid", GARMIN_PASSWORD="factice")

import donnees_exemple  # noqa: E402

donnees_exemple.creer_base()

from core.database import init_db  # noqa: E402

init_db()
from services.garmin_service import collecter_telemetrie_activite  # noqa: E402

verifier, egal = banc.verifier, banc.egal


def longueurs(n):
    return [{"distance": 25.0, "duration": 30.0} for _ in range(n)]


class ClientPiscine:
    """Forme des réponses Garmin pour une séance en bassin de 25 m (tours sans intensityType)."""

    def get_activity(self, act_id):
        return {
            "activityName": "Nat. piscine", "startTimeLocal": "2026-12-10 20:19:21",
            "activityTypeDTO": {"typeKey": "lap_swimming"},
            "summaryDTO": {"distance": 325.0, "duration": 400.0, "averageHR": 140, "maxHR": 155},
        }

    def get_activity_details(self, act_id):
        return {}

    def get_activity_hr_in_timezones(self, act_id):
        return []

    def get_activity_splits(self, act_id):
        return {"lapDTOs": [
            {"distance": 150.0, "duration": 186.4, "numberOfActiveLengths": 6, "lengthDTOs": longueurs(6)},
            {"distance": 0.0, "duration": 28.9, "numberOfActiveLengths": 0, "lengthDTOs": [{"distance": 0.0}]},
            {"distance": 25.0, "duration": 43.6, "numberOfActiveLengths": 1, "lengthDTOs": longueurs(1)},
            {"distance": 75.0, "duration": 120.0, "numberOfActiveLengths": 3, "lengthDTOs": longueurs(3)},
            {"distance": 0.0, "duration": 21.5},
            {"distance": 75.0, "duration": 0.0, "numberOfActiveLengths": 3},
        ]}


profil = {"plafond_z2_bpm": 151, "ftp_velo_w": 240}
s = collecter_telemetrie_activite(ClientPiscine(), "1", {}, profil=profil)
tours = s["laps"]

egal("distance totale (inchangée, au centième de km)", s["distance_km"], 0.33)
egal("distances des tours au mètre près", [t["distance_km"] for t in tours], [0.15, 0.0, 0.025, 0.075, 0.0, 0.075])
egal("25 m en 43,6 s : allure calculée sur 25 m, pas sur 30 m", tours[2]["allure"], "2:54/100m")
egal("75 m en 2 min : allure calculée sur 75 m, pas sur 80 m", tours[3]["allure"], "2:40/100m")
egal("150 m en 3 min 06", tours[0]["allure"], "2:04/100m")
egal("tour sans durée : pas d'allure", tours[5]["allure"], "-")
egal("pauses de piscine (aucune longueur nagée) marquées REST", [t["type"] for t in tours], ["ACTIVE", "REST", "ACTIVE", "ACTIVE", "REST", "ACTIVE"])


class ClientCourse(ClientPiscine):
    def get_activity(self, act_id):
        a = super().get_activity(act_id)
        a["activityTypeDTO"] = {"typeKey": "running"}
        a["summaryDTO"] = {"distance": 2000.0, "duration": 600.0}
        return a

    def get_activity_splits(self, act_id):
        return {"lapDTOs": [
            {"distance": 1000.0, "duration": 280.0, "intensityType": "INTERVAL"},
            {"distance": 0.0, "duration": 60.0},
        ]}


tours = collecter_telemetrie_activite(ClientCourse(), "2", {}, profil=profil)["laps"]
egal("course : types Garmin repris tels quels, pas de pause déduite hors piscine", [(t["type"], t["allure"]) for t in tours], [("INTERVAL", "4:40/km"), ("ACTIVE", "-")])

banc.terminer()
