"""Réglage « montée du volume » : migration, API et dépôt, sur la base d'exemple (aucun appel réseau)."""
import os
import sqlite3
import sys

import banc

DOSSIER = banc.preparer("profil_montee")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import config  # noqa: E402
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

from fastapi.testclient import TestClient  # noqa: E402

import app as appli  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repositories import modifier_profil_entrainement  # noqa: E402



def verifier(nom, condition, detail=""):
    banc.verifier(condition, nom, detail)

def base_version_precedente(table: str, colonne: str, ligne: dict | None = None):
    """
    Base jetable dont la table n'a pas encore la colonne (créée par une version précédente), migrée par init_db ;
    renvoie (colonnes avant, colonnes après, connexion ouverte sur la base migrée).
    """
    import re  # noqa: PLC0415

    import core.database as bdd  # noqa: PLC0415

    with sqlite3.connect(config.DB_PATH) as c:
        sql = c.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()[0]
    sql_ancien = re.sub(r",\s*" + colonne + r"\b[^,)]*", "", sql)
    chemin = DOSSIER / f"ancienne_{table}.db"
    with sqlite3.connect(chemin) as c:
        c.execute(sql_ancien)
        if ligne:
            c.execute(f"INSERT INTO {table} ({', '.join(ligne)}) VALUES ({', '.join('?' * len(ligne))})", list(ligne.values()))
        avant = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
    vraie, bdd.DB_PATH = bdd.DB_PATH, str(chemin)
    try:
        bdd.init_db()
    finally:
        bdd.DB_PATH = vraie
    c = sqlite3.connect(chemin)
    apres = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
    return avant, apres, c




avant, _, c = base_version_precedente("profils_entrainement", "montee_volume",
                                     {"est_actif": 1, "nom_profil": "Profil d'une version précédente"})
verifier("base d'origine sans la colonne", "montee_volume" not in avant)
cols = {r[1]: (r[2], r[3], r[4]) for r in c.execute("PRAGMA table_info(profils_entrainement)")}
valeurs = c.execute("SELECT id, montee_volume FROM profils_entrainement").fetchall()
c.close()
verifier("migration : colonne TEXT NOT NULL DEFAULT 'reguliere'", cols.get("montee_volume") == ("TEXT", 1, "'reguliere'"),
         str(cols.get("montee_volume")))
verifier("profils existants en montée régulière", valeurs and all(v == "reguliere" for _, v in valeurs), str(valeurs))

with TestClient(appli.app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
    d = client.get("/api/profils").json()
    actif = d["profil_actif"]
    verifier("lecture : montee_volume = reguliere", actif["montee_volume"] == "reguliere" and
             all(p["montee_volume"] == "reguliere" for p in d["profils"]))
    pid = actif["id"]
    corps = {k: actif[k] for k in (
        "nom_profil", "nom_competition", "date_competition", "format_epreuve", "objectif_principal", "objectif_chrono",
        "nb_natation", "nb_velo", "nb_course", "nb_renfo", "quotas_ia_auto", "quotas_ia_auto_natation",
        "quotas_ia_auto_velo", "quotas_ia_auto_course", "quotas_ia_auto_renfo", "volume_hebdo_cible_h",
        "duree_max_sortie_longue_velo", "distance_max_sortie_longue_cap", "sortie_longue_ia_auto",
        "sortie_longue_ia_auto_velo", "sortie_longue_ia_auto_course", "jours_fixes", "jours_repos", "regles_agencement",
        "materiel_disponible", "consignes_specifiques", "objectifs_intermediaires") if k in actif}
    r = client.put(f"/api/profils/{pid}", json={**corps, "montee_volume": "rapide", "activer": True})
    verifier("modification : rapide enregistré", r.status_code == 200 and r.json()["profil"]["montee_volume"] == "rapide",
             f"{r.status_code} {r.text[:200]}")
    r = client.put(f"/api/profils/{pid}", json={**corps, "activer": True})
    verifier("modification sans le champ (ancien client) : réglage conservé",
             r.status_code == 200 and r.json()["profil"]["montee_volume"] == "rapide", r.text[:200])
    r = client.put(f"/api/profils/{pid}", json={**corps, "montee_volume": "turbo", "activer": True})
    verifier("valeur invalide refusée (422)", r.status_code == 422, f"{r.status_code}")
    r = client.put(f"/api/profils/{pid}", json={**corps, "montee_volume": "reguliere", "activer": True})
    verifier("retour à régulière", r.status_code == 200 and r.json()["profil"]["montee_volume"] == "reguliere")
    r = client.post("/api/profils", json={**corps, "nom_profil": "Test montée défaut", "activer": False})
    verifier("création sans le champ : régulière", r.status_code == 200 and r.json()["profil"]["montee_volume"] == "reguliere",
             r.text[:200])
    r = client.post("/api/profils", json={**corps, "nom_profil": "Test montée rapide", "montee_volume": "rapide",
                                          "activer": False})
    verifier("création en rapide", r.status_code == 200 and r.json()["profil"]["montee_volume"] == "rapide", r.text[:200])
    verifier("le profil actif n'a pas changé", client.get("/api/profils").json()["profil_actif"]["id"] == pid)

with get_connection() as conn:
    try:
        modifier_profil_entrainement(conn, pid, {**corps, "montee_volume": "turbo"})
        verifier("dépôt : valeur invalide refusée", False)
    except ValueError as e:
        verifier("dépôt : valeur invalide refusée", "reguliere" in str(e), str(e))
    conn.execute("UPDATE profils_entrainement SET montee_volume = 'bizarre' WHERE id = ?", (pid,))
from core.repositories import get_profil_entrainement_par_id  # noqa: E402
with get_connection() as conn:
    verifier("valeur inconnue en base lue comme régulière",
             get_profil_entrainement_par_id(conn, pid)["montee_volume"] == "reguliere")
banc.terminer()
