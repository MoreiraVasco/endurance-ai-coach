"""
Formats d'épreuve neutres (sans nom de marque) et passage des données des premières versions :
- reconnaissance du triathlon longue distance / mi-distance d'après les distances ou des mots descriptifs ;
- anciens libellés standard remplacés dans la base (init_db) et à l'enregistrement d'un profil ;
- base « data/ironman.db » reprise telle quelle, puis renommée en « data/endurance.db » au démarrage du serveur
  seulement, jamais si un journal SQLite est à côté ni si la nouvelle base existe déjà.
Aucun réseau : base jetable dans le dossier d'essai.
"""
import gc
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import banc

# DB_PATH vide : le chemin par défaut (data/endurance.db du dossier d'essai) est celui de l'application
DOSSIER = banc.preparer("formats_epreuve", DB_PATH="")
banc.bloquer_garmin()
banc.bloquer_gemini()

import config  # noqa: E402
import core.database as base_de_donnees  # noqa: E402
from core import formats_epreuve as fe  # noqa: E402
from core.repo_profils import creer_profil_entrainement, get_profil_entrainement_actif  # noqa: E402

verifier, egal = banc.verifier, banc.egal
LD, MD = fe.FORMAT_TRI_LONGUE_DISTANCE, fe.FORMAT_TRI_MI_DISTANCE
ANCIEN_LD, ANCIEN_MD = list(fe.ANCIENS_LIBELLES)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("F1 - Reconnaissance du format")
for texte, longue, mi in [
    (LD, True, False),
    (MD, False, True),
    (ANCIEN_LD, True, False),
    (ANCIEN_MD, False, True),
    ("Triathlon 3.8/180/42.2", True, False),
    ("Full distance", True, False),
    ("XXL de Gérardmer", True, False),
    ("Triathlon 70.3", False, True),
    ("Half", False, True),
    ("Triathlon Olympique (1,5 / 40 / 10 km)", False, False),
    ("Marathon (42,2 km)", False, False),
    ("Semi-Marathon (21,1 km)", False, False),
    ("Trail 45 km", False, False),
    ("", False, False),
    (None, False, False),
]:
    egal(f"{texte!r} : longue distance / mi-distance", (fe.est_triathlon_longue_distance(texte),
                                                       fe.est_triathlon_mi_distance(texte)), (longue, mi))

banc.titre("F2 - Libellés : neutres, anciens migrés, personnalisés gardés")
verifier(not any("ironman" in f.lower() for f in (LD, MD, fe.FORMAT_PAR_DEFAUT)), "aucun nom de marque dans les libellés")
egal("ancien libellé longue distance", fe.libelle_format_actuel(ANCIEN_LD), LD)
egal("ancien libellé mi-distance", fe.libelle_format_actuel("  " + ANCIEN_MD + " "), MD)
for garde in (LD, MD, "Challenge (3,8 / 180 / 42,2 km)", "Marathon (42,2 km)", "Mon format"):
    egal(f"gardé tel quel : {garde!r}", fe.libelle_format_actuel(garde), garde)
egal("vide", fe.libelle_format_actuel(None), "")
index = (Path(config.STATIC_DIR) / "index.html").read_text(encoding="utf-8")
verifier(f'<option value="{LD}">' in index and f'<option value="{MD}">' in index,
         "le formulaire propose les deux libellés neutres")

# ---------------------------------------------------------------------------------------------------------------
banc.titre("F3 - Profils : défaut neutre, ancien libellé enregistré sous le nouveau")
egal("base par défaut dans le dossier de données", config.DB_PATH, str(DOSSIER / "data" / "endurance.db"))
base_de_donnees.init_db()
with base_de_donnees.get_connection() as conn:
    egal("profil créé par défaut : mi-distance", conn.execute(
        "SELECT format_epreuve FROM profils_entrainement ORDER BY id LIMIT 1").fetchone()[0], MD)
    commun = {"nom_profil": "Essai", "date_competition": "2027-06-20", "volume_hebdo_cible_h": 10}
    p = creer_profil_entrainement(conn, {**commun, "format_epreuve": ANCIEN_LD})
    egal("ancien libellé reçu du formulaire : enregistré sous le neutre", p["format_epreuve"], LD)
    p = creer_profil_entrainement(conn, {**commun, "format_epreuve": ""})
    egal("format vide : libellé par défaut", p["format_epreuve"], fe.FORMAT_PAR_DEFAUT)
    p = creer_profil_entrainement(conn, {**commun, "format_epreuve": "Embrun (3,8 / 188 / 42,2 km)"})
    egal("format personnalisé gardé", p["format_epreuve"], "Embrun (3,8 / 188 / 42,2 km)")
    # Profils enregistrés par une ancienne version : écrits directement, sans passer par l'application
    conn.execute("UPDATE profils_entrainement SET format_epreuve = ? WHERE id = 1", (ANCIEN_MD,))
    conn.execute("UPDATE profils_entrainement SET format_epreuve = ? WHERE id = ?", (ANCIEN_LD, p["id"]))
base_de_donnees.init_db()
with base_de_donnees.get_connection() as conn:
    formats = dict(conn.execute("SELECT id, format_epreuve FROM profils_entrainement").fetchall())
    egal("init_db : ancien libellé mi-distance migré", formats[1], MD)
    egal("init_db : ancien libellé longue distance migré", formats[p["id"]], LD)
    verifier(not any("ironman" in f.lower() for f in formats.values()), "plus aucun ancien libellé en base", formats)
    egal("profil actif lu avec le libellé neutre", get_profil_entrainement_actif(conn)["format_epreuve"], LD)
conn.close()

# ---------------------------------------------------------------------------------------------------------------
banc.titre("F4 - Choix de la base au chargement de config.py (sans rien renommer)")


def base_choisie(dossier_donnees: Path) -> str:
    """config.DB_PATH vu par un autre processus Python dont les données sont dans dossier_donnees."""
    env = {**os.environ, "ENDURANCE_DATA_DIR": str(dossier_donnees), "DB_PATH": ""}
    sortie = subprocess.run([sys.executable, "-c", "import config; print(config.DB_PATH)"], cwd=banc.PROJET, env=env,
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
    return sortie.stdout.strip().splitlines()[-1] if sortie.stdout.strip() else sortie.stderr


def creer_base(chemin: Path, valeur: str) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(chemin) as c:
        c.execute("CREATE TABLE IF NOT EXISTS t (v TEXT)")
        c.execute("INSERT INTO t VALUES (?)", (valeur,))
    c.close()


def lire_base(chemin: Path) -> list:
    c = sqlite3.connect(chemin)
    try:
        return [r[0] for r in c.execute("SELECT v FROM t")]
    finally:
        c.close()


cas = DOSSIER / "choix"
egal("aucune base : nouveau nom", base_choisie(cas), str(cas / "data" / "endurance.db"))
creer_base(cas / "data" / "ironman.db", "ancienne")
egal("seulement l'ancienne base : elle est reprise", base_choisie(cas), str(cas / "data" / "ironman.db"))
verifier((cas / "data" / "ironman.db").exists() and not (cas / "data" / "endurance.db").exists(),
         "charger config.py ne renomme rien (contrôle d'installation pendant que l'ancienne version tourne)")
creer_base(cas / "data" / "endurance.db", "nouvelle")
egal("les deux bases : la nouvelle", base_choisie(cas), str(cas / "data" / "endurance.db"))

# ---------------------------------------------------------------------------------------------------------------
banc.titre("F5 - Renommage au démarrage du serveur")
ANCIENNE, NOUVELLE = Path(config.ANCIENNE_BASE_PAR_DEFAUT), Path(config.BASE_PAR_DEFAUT)


def remettre_ancienne(valeur: str) -> None:
    """Dossier de données comme après une ancienne version : seulement data/ironman.db, utilisée par l'appli."""
    gc.collect()  # connexions SQLite fermées par le ramasse-miettes : Windows refuse d'effacer un fichier ouvert
    for f in NOUVELLE.parent.glob("*.db*"):
        f.unlink()
    creer_base(ANCIENNE, valeur)
    base_de_donnees.DB_PATH = config.DB_PATH = str(ANCIENNE)


remettre_ancienne("journal")
Path(str(ANCIENNE) + "-journal").write_bytes(b"")
base_de_donnees.adopter_nom_actuel_base()
verifier(ANCIENNE.exists() and not NOUVELLE.exists() and base_de_donnees.DB_PATH == str(ANCIENNE),
         "journal SQLite à côté : rien n'est renommé, l'ancienne base reste utilisée")

remettre_ancienne("deux bases")
creer_base(NOUVELLE, "deja la")
base_de_donnees.adopter_nom_actuel_base()
verifier(ANCIENNE.exists() and lire_base(NOUVELLE) == ["deja la"], "nouvelle base déjà là : rien n'est écrasé")

remettre_ancienne("propre")
base_de_donnees.DB_PATH = config.DB_PATH = str(DOSSIER / "autre.db")
base_de_donnees.adopter_nom_actuel_base()
verifier(ANCIENNE.exists() and not NOUVELLE.exists(), "base choisie dans le .env (DB_PATH) : rien n'est renommé")

remettre_ancienne("propre")
with base_de_donnees.get_connection() as conn:
    base_de_donnees.init_db()
    conn.execute("INSERT INTO profils_entrainement (est_actif, nom_profil, format_epreuve) VALUES (0, 'Ancien', ?)",
                 (ANCIEN_LD,))
conn.close()

import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

with TestClient(app.app, base_url="http://127.0.0.1") as client:
    verifier(NOUVELLE.exists() and not ANCIENNE.exists(), "démarrage du serveur : ancienne base renommée")
    egal("l'application utilise la base renommée", (base_de_donnees.DB_PATH, config.DB_PATH), (str(NOUVELLE),) * 2)
    egal("contenu gardé", lire_base(NOUVELLE), ["propre"])
    with base_de_donnees.get_connection() as conn:
        egal("libellé migré dans la base renommée", conn.execute(
            "SELECT format_epreuve FROM profils_entrainement WHERE nom_profil = 'Ancien'").fetchone()[0], LD)
    conn.close()
    egal("l'interface répond", client.get("/").status_code, 200)

banc.terminer()
