"""
Base d'exemple fabriquée pour les essais : aucun chiffre ne vient d'une vraie base.

Un athlète fictif prépare un triathlon longue distance. Il a 5 semaines d'historique complètes juste avant la semaine en cours
(dates calculées depuis aujourd'hui), chacune sur le même modèle : renfo 60 min le lundi, course (30 % des séances
courtes), vélo d'intérieur (40 %) et natation (30 %) en semaine, sortie longue vélo le samedi et course longue le dimanche.

| Semaine      | Vélo long | Course longue | Séances courtes | Endurance totale | Remarque                    |
|--------------|-----------|---------------|-----------------|------------------|-----------------------------|
| S-5          | 180       | 70            | 230             | 480              |                             |
| S-4          | 200       | 80            | 240             | 520              | la plus chargée             |
| S-3          | 190       | 75            | 235             | 500              |                             |
| S-2          | 120       | 60            | 200             | 380              | allégée (< 85 % de 520)     |
| S-1          | 205       | 82            | 215             | 502              | dernière semaine de charge  |

Repère de départ attendu du coach macro : semaine S-1, 502 min d'endurance, 60 min de renfo, vélo long 205 min,
course longue 82 min. L'athlète sort d'une seule semaine de charge : S01 est une semaine de charge.

Profil actif : triathlon longue distance le dimanche de la 22e semaine du plan (S22), volume cible 16 h renfo compris, sorties longues
plafonnées à 300 min (vélo) et 30 km (course), et un 10 km de niveau 2 (« bien performer ») le dimanche de S09.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

# (vélo long, course longue, séances courtes) de la plus ancienne (S-5) à la plus récente (S-1)
SEMAINES = [(180, 70, 230), (200, 80, 240), (190, 75, 235), (120, 60, 200), (205, 82, 215)]
REPERE_ATTENDU = {"endurance_min": 502, "renfo_min": 60, "velo_long_min": 205, "course_longue_min": 82}
NB_SEMAINES_PLAN = 22
VOLUME_CIBLE_H = 16.0


def lundi_courant(aujourd_hui: date | None = None) -> date:
    """Lundi de la semaine calendaire en cours."""
    j = aujourd_hui or date.today()
    return j - timedelta(days=j.weekday())


def lundi_s01(aujourd_hui: date | None = None) -> date:
    """S01 du plan : semaine en cours du lundi au vendredi, semaine suivante le week-end (règle de l'application)."""
    from core.utils import lundi_semaine_cible  # noqa: PLC0415

    return lundi_semaine_cible(aujourd_hui or date.today())


def date_course(aujourd_hui: date | None = None) -> date:
    """Dimanche de la 22e semaine du plan."""
    return lundi_s01(aujourd_hui) + timedelta(weeks=NB_SEMAINES_PLAN - 1, days=6)


def date_objectif_intermediaire(aujourd_hui: date | None = None) -> date:
    """Dimanche de S09 : jour du 10 km de niveau 2."""
    return lundi_s01(aujourd_hui) + timedelta(weeks=8, days=6)


def seances_semaine(lundi: date, velo_long: float, course_longue: float, autres: float) -> list[tuple]:
    """(jour, type de sport Garmin, minutes, km) d'une semaine du modèle."""
    modele = [
        (0, "strength_training", 60, 0), (1, "running", autres * 0.3, 8), (2, "indoor_cycling", autres * 0.4, 0),
        (3, "lap_swimming", autres * 0.3, 2), (5, "cycling", velo_long, velo_long / 60 * 28),
        (6, "running", course_longue, 14),
    ]
    return [((lundi + timedelta(days=j)).isoformat(), sport, mn, km) for j, sport, mn, km in modele]


def inserer_activite(conn, act_id: str, jour: str, sport: str, minutes: float, km: float, bpm: int = 135) -> None:
    conn.execute(
        "INSERT INTO activites (activity_id, date_act, sport, nom_seance, distance_km, duree_min, bpm_moy, bpm_max, "
        "temps_z2_min, temps_z3_plus_min, decouplage_pct, te_aerobie, training_load, source_donnees, details_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (act_id, f"{jour} 07:30:00", sport, f"Essai {sport}", round(km, 2), round(minutes, 1), bpm, bpm + 25,
         round(minutes * 0.85, 1), round(minutes * 0.15, 1), 3.5, 3.0, round(minutes * 1.2), "garmin", json.dumps({})),
    )


def programme_semaine(lundi: date) -> dict:
    """Rapport du coach hebdomadaire d'exemple : 4 séances datées de la semaine qui commence le lundi donné."""
    seances = [
        ("Mardi", 1, "Natation", 50, 2.0, "2 000 m"), ("Mercredi", 2, "Course à pied", 50, 9.0, "9 km"),
        ("Samedi", 5, "Vélo", 180, 80.0, "3h"), ("Dimanche", 6, "Course à pied", 80, 14.0, "14 km"),
    ]
    return {
        "bilan_semaine": "Semaine d'exemple.", "points_forts": [], "alertes_fatigue": [], "ajustements_cles": [],
        "programme_semaine_suivante": [
            {"jour": jour, "date_iso": (lundi + timedelta(days=j)).isoformat(), "discipline": disc, "duree_min": mn,
             "distance_km": km, "volume": vol, "intensite": "Z2", "cible_cardio_allure": "", "consignes": "Endurance",
             "nutrition": "", "justification_ecart_excel": "", "etapes_garmin": []}
            for jour, j, disc, mn, km, vol in seances
        ],
    }


def creer_base(aujourd_hui: date | None = None, avec_profil: bool = True, avec_historique: bool = True,
               avec_rapport: bool = False) -> dict:
    """
    Crée les tables puis, au choix, le profil (triathlon longue distance, course dans 22 semaines), l'historique d'exemple et un
    programme du coach hebdomadaire pour S01. Renvoie {"profil_id", "lundi_s01", "date_course", "semaines"}.
    """
    from core.database import get_connection, init_db  # noqa: PLC0415
    from core.repo_activites import sauvegarder_etat_physiologique
    from core.repo_profils import creer_profil_entrainement, sauvegarder_profil_athlete

    init_db()
    aujourd_hui = aujourd_hui or date.today()
    resultat = {"profil_id": None, "lundi_s01": lundi_s01(aujourd_hui), "date_course": date_course(aujourd_hui),
                "semaines": []}
    with get_connection() as conn:
        if avec_profil:
            sauvegarder_profil_athlete(conn, {
                "poids_kg": 72, "ftp_velo_w": 250, "allure_seuil_cap": "4:40", "css_natation": "1:45",
                "plafond_z2_bpm": 148, "z2_auto": False,
            })
            profil = creer_profil_entrainement(conn, {
                "nom_profil": "Essai longue distance", "nom_competition": "Triathlon d'essai",
                "date_competition": resultat["date_course"].isoformat(),
                "format_epreuve": "Triathlon longue distance (3,8 / 180 / 42,2 km)", "objectif_principal": "Finir",
                "nb_natation": 2, "nb_velo": 3, "nb_course": 3, "nb_renfo": 1,
                "volume_hebdo_cible_h": VOLUME_CIBLE_H, "duree_max_sortie_longue_velo": 300,
                "distance_max_sortie_longue_cap": 30,
                "objectifs_intermediaires": [{
                    "nom": "10 km d'essai", "date": date_objectif_intermediaire(aujourd_hui).isoformat(),
                    "sport": "course", "distance": "10 km", "niveau": 2, "objectif": "sous 45 min",
                }],
            })
            resultat["profil_id"] = profil["id"]
        if avec_historique:
            lundi = lundi_courant(aujourd_hui)
            for k, (velo_long, course_longue, autres) in enumerate(SEMAINES):
                debut = lundi - timedelta(weeks=len(SEMAINES) - k)
                resultat["semaines"].append(debut)
                for n, (jour, sport, mn, km) in enumerate(seances_semaine(debut, velo_long, course_longue, autres)):
                    inserer_activite(conn, f"essai_{debut:%Y%m%d}_{n}", jour, sport, mn, km)
            for j in range(1, 31):
                jour = (aujourd_hui - timedelta(days=j)).isoformat()
                sauvegarder_etat_physiologique(conn, jour, 55 + j % 5, 47 + j % 3, 78 + j % 10, 70, None)
        if avec_rapport:
            from core.repositories import sauvegarder_rapport_coach  # noqa: PLC0415

            sauvegarder_rapport_coach(conn, json.dumps(programme_semaine(resultat["lundi_s01"]), ensure_ascii=False))
        conn.commit()
    return resultat
