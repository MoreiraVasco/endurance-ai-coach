"""
Premier lancement et guide de démarrage (/api/accueil) : une base neuve affiche le guide et coche ses étapes au fil
des réglages ; une base créée par une version précédente (athlète déjà installé) ne l'affiche pas. Aucun réseau.
"""
import sqlite3

import banc

DOSSIER = banc.preparer("accueil")
banc.bloquer_garmin()
banc.bloquer_gemini()

import core.database as base_de_donnees  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as module_app  # noqa: E402

verifier, egal = banc.verifier, banc.egal
ORIGINE = {"Origin": "http://127.0.0.1"}

banc.titre("1. Installation neuve : base vierge")
with TestClient(module_app.app, base_url="http://127.0.0.1") as client:
    accueil = client.get("/api/accueil").json()
    egal("guide affiché, aucune étape faite", accueil,
         {"afficher": True, "etapes": {"gemini": False, "montre": False, "objectif": False, "seuils": False}})
    verifier(client.get("/api/dashboard").status_code == 200, "tableau de bord lisible sur une base vierge")
    profils = client.get("/api/profils").json()
    liste = profils.get("profils", profils) if isinstance(profils, dict) else profils
    verifier(any(p.get("est_actif") for p in liste), "un profil d'entraînement actif par défaut", profils)
    verifier(client.get("/api/profil").status_code == 200, "seuils de départ lisibles")

    refus = client.post("/api/accueil/terminer", headers={"Origin": "http://autre-site.example"})
    egal("une autre page web ne peut pas terminer le guide", refus.status_code, 403)

    r = client.put("/api/profil", json={
        "poids_kg": 68, "ftp_velo_w": 210, "allure_seuil_cap": "5:20", "css_natation": "1:55",
        "plafond_z2_bpm": 146, "z2_auto": False,
    }, headers=ORIGINE)
    egal("enregistrement des seuils", r.status_code, 200)
    etapes = client.get("/api/accueil").json()["etapes"]
    verifier(etapes["seuils"] and not etapes["gemini"] and not etapes["montre"], "étape « seuils » cochée", etapes)

    fin = client.post("/api/accueil/terminer", headers=ORIGINE).json()
    egal("guide terminé : il ne s'ouvre plus tout seul", fin["afficher"], False)
    egal("toujours terminé au chargement suivant", client.get("/api/accueil").json()["afficher"], False)

banc.titre("2. Base d'une version précédente (sans la colonne du guide) : pas de guide")
ancienne = DOSSIER / "ancienne.db"
con = sqlite3.connect(ancienne)
con.execute("CREATE TABLE profil_athlete (id INTEGER PRIMARY KEY CHECK (id = 1), poids_kg REAL DEFAULT 75.0, "
            "ftp_velo_w INTEGER DEFAULT 240, allure_seuil_cap_sec INTEGER DEFAULT 285, css_natation_sec INTEGER "
            "DEFAULT 105, plafond_z2_bpm INTEGER DEFAULT 149, date_maj TEXT)")
con.execute("INSERT INTO profil_athlete (id, poids_kg, date_maj) VALUES (1, 70, '2026-01-01 10:00')")
con.commit()
con.close()
base_de_donnees.DB_PATH = str(ancienne)
with TestClient(module_app.app, base_url="http://127.0.0.1") as client:  # le démarrage migre la base
    accueil = client.get("/api/accueil").json()
    egal("guide non affiché pour un athlète déjà installé", accueil["afficher"], False)
    verifier(accueil["etapes"]["seuils"], "seuils déjà enregistrés reconnus", accueil)
con = sqlite3.connect(ancienne)
egal("poids conservé par la migration", con.execute("SELECT poids_kg FROM profil_athlete").fetchone()[0], 70.0)
con.close()

banc.terminer()
