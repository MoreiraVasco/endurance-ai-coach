"""
Essai de bout en bout de la montre COROS (et du choix Garmin / COROS), sans aucun appel réseau extérieur :
base d'exemple fabriquée, jetons dans le dossier d'essai, faux serveur COROS local, Garmin et Gemini bloqués,
toute connexion hors de 127.0.0.1 refusée.
"""
import json
import os
import sqlite3
import sys
import threading
import time

import banc
from faux_coros import FauxCoros, creer_serveur

# Faux COROS d'abord : son adresse est un réglage lu par config.py
etat = FauxCoros()
serveur_coros = creer_serveur(etat)
threading.Thread(target=serveur_coros.serve_forever, daemon=True).start()

DOSSIER = banc.preparer("coros_bout_en_bout", COROS_MCP_GATEWAY=etat.base, GEMINI_API_KEY="cle-factice",
                        GARMIN_EMAIL="factice@example.invalid", GARMIN_PASSWORD="factice")
ESSAI = str(DOSSIER)
BASE = str(DOSSIER / "essai.db")
DOSSIER_JETONS = str(DOSSIER / "coros_jetons")
os.makedirs(DOSSIER / "garmin_jetons", exist_ok=True)

import donnees_exemple  # noqa: E402

donnees_exemple.creer_base()

from google import genai  # noqa: E402,PLC0415
import services.garmin_service as gs  # noqa: E402


class _Bloque:
    def __init__(self, *a, **k):
        raise RuntimeError("APPEL GARMIN/GEMINI BLOQUÉ PAR L'ESSAI")


gs.Garmin = _Bloque
genai.Client = _Bloque

import requests  # noqa: E402
import uvicorn  # noqa: E402

import app  # noqa: E402
import config  # noqa: E402
import routers.montre as routeur_montre  # noqa: E402
import routers.workouts as routeur_seances  # noqa: E402
import services.coros_activites as ca  # noqa: E402
import services.coros_service as cs  # noqa: E402

assert config.DB_PATH == BASE and config.COROS_TOKEN_DIR == DOSSIER_JETONS and config.COROS_MCP_GATEWAY == etat.base
routeur_montre.CHEMIN_DIAGNOSTIC_COROS = os.path.join(ESSAI, "diagnostic_coros.json")

PORT = banc.port_libre()
serveur_app = banc.demarrer_serveur_appli(PORT)
API = f"http://127.0.0.1:{PORT}"



verifier = banc.verifier

def appel(methode, chemin, **kw):
    r = requests.request(methode, API + chemin, timeout=120, **kw)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


def ligne(act_id):
    import sqlite3
    c = sqlite3.connect(BASE)
    c.row_factory = sqlite3.Row
    r = c.execute("SELECT * FROM activites WHERE activity_id = ?", (act_id,)).fetchone()
    c.close()
    return dict(r) if r else None


def requete(sql, *p):
    import sqlite3
    c = sqlite3.connect(BASE)
    r = c.execute(sql, p).fetchall()
    c.close()
    return r


ID = lambda label, code: f"coros_{code}_{label}"  # noqa: E731

# ================================================================== 0. lecteurs des réponses COROS
print("== 0. Lecture des réponses COROS (exemples de la documentation officielle)")
doc_detail = {"content": [{"type": "text", "text": "Sport(9807) Activity Details\n\nWorkout Time: 2:12:38\nDistance: 12.03 km\nAverage Pace: 11:01 /km\nAverage Heart Rate: 76 bpm\nCalories: 372 kcal"}]}
d = ca.analyser_detail(doc_detail)
verifier(d["bpm_moy"] == 76 and d["distance_km"] == 12.03 and abs(d["duree_min"] - 132.63) < 0.01, f"détail : {d}")
doc_liste = {"content": [{"type": "text", "text": "Sport Records — 2026-09-19 to 2026-10-18 (1 records)\n\n1. Sport(9807) — 2026-10-03\n   Duration: 2:12:38 | Distance: 12.03 km\n   Average Pace: 11:01 /km"}]}
try:
    ca.analyser_activites(doc_liste)
    verifier(False, "liste sans identifiants : FormatCorosInattendu attendu")
except cs.FormatCorosInattendu:
    verifier(True, "liste sans identifiants -> FormatCorosInattendu (diagnostic proposé)")
json_liste = {"structuredContent": {"records": [{"labelId": "123456", "sportType": 200, "happenDay": 20261203,
                                                  "totalTime": 3600, "distance": 30000, "name": "Vélo"}]}}
a = ca.analyser_activites(json_liste)
verifier(a == [{"label_id": "123456", "sport_type": 200, "date": "2026-12-03", "duree_min": 60.0,
                "distance_km": 30.0, "nom": "Vélo"}], f"liste JSON : {a}")
doc_sommeil = {"content": [{"type": "text", "text": "Sleep Overview\n\n2026-10-15\nSleep Score: 91\nDaily Sleep: 7h 57min (incl. naps)\nMain Sleep Window: 2026-10-15 00:28 - 2026-10-15 08:30\nNaps Total: 0 min"}]}
verifier(ca.valeurs_par_jour(doc_sommeil, "sommeil") == {"2026-10-15": 91}, "sommeil : score 91 au 2026-10-15")
verifier(ca.analyser_recuperation({"content": [{"type": "text", "text": "Current Recovery: 82%\nRecovery Level: Good"}]}) == 82,
         "récupération : 82 %")
verifier(cs._adresse_autorisee("https://mcpeu.coros.com/x") and not cs._adresse_autorisee("http://127.0.0.1.evil.com/x")
         and not cs._adresse_autorisee("javascript:alert(1)") and cs._adresse_autorisee("http://127.0.0.1:9/x"),
         "adresses autorisées : https, ou http local uniquement")

# ================================================================== 1. état initial et choix de la marque
print("== 1. Choix de la marque")
code, m = appel("GET", "/api/montre")
verifier(code == 200 and m["marque"] == "garmin" and m["coros"]["connecte"] is False, f"marque par défaut garmin : {code}")
verifier(m["garmin"]["identifiants_env"] is True and m["garmin"]["connecte"] is False and m["garmin"]["code_en_attente"] is False,
         f"état Garmin : {m['garmin']}")
code, dash = appel("GET", "/api/dashboard")
verifier(code == 200 and dash.get("montre") == {"marque": "garmin"}, f"tableau de bord : montre {dash.get('montre')}")
code, r = appel("PUT", "/api/montre", json={"marque": "suunto"})
verifier(code == 400, f"marque inconnue refusée : {code} {r}")
code, m = appel("PUT", "/api/montre", json={"marque": "coros"})
verifier(code == 200 and m["marque"] == "coros", "marque COROS enregistrée")
code, r = appel("POST", "/api/sync-montre")
verifier(code == 400 and "Aucun compte COROS" in str(r), f"synchro sans compte : {code} {r}")

# ================================================================== 2. connexion COROS (session CLI + PKCE)
print("== 2. Connexion COROS")
code, c = appel("POST", "/api/montre/coros/connexion")
verifier(code == 200 and c["login_url"].startswith(etat.base + "/login") and c["intervalle_s"] == 2, f"session ouverte : {c}")
code, m = appel("GET", "/api/montre")
verifier(m["coros"]["connexion_en_attente"] is True and m["coros"]["login_url"] == c["login_url"], "connexion en attente visible")
code, v1 = appel("POST", "/api/montre/coros/connexion/verifier")
verifier(v1.get("statut") == "en_attente", f"1er contrôle : {v1}")
code, v2 = appel("POST", "/api/montre/coros/connexion/verifier")
verifier(v2.get("statut") == "connecte", f"2e contrôle : {v2}")
jetons = json.load(open(os.path.join(DOSSIER_JETONS, "connexion.json"), encoding="utf-8"))
verifier(jetons["access_token"] in etat.acces and jetons["refresh_token"] in etat.renouvellement, "jetons valides enregistrés")
verifier(not os.path.exists(os.path.join(DOSSIER_JETONS, "connexion_en_cours.json")), "session de connexion effacée")
code, m = appel("GET", "/api/montre")
brut = json.dumps(m)
verifier(m["coros"]["connecte"] and m["coros"]["region"] == "127.0.0.1" and not m["coros"]["connexion_en_attente"],
         f"état connecté : {m['coros']}")
verifier(jetons["access_token"] not in brut and jetons["refresh_token"] not in brut, "aucun jeton dans la réponse de l'API")

# ================================================================== 3. synchro avec limite de fichiers FIT
print("== 3. Synchro COROS (limite locale ramenée à 4 fichiers)")
cs.QUOTA_FIT_24H = 4
t = time.time()
code, s = appel("POST", "/api/sync-montre")
print(f"     ({time.time() - t:.1f} s) {json.dumps({k: v for k, v in s.items() if k != 'recuperation'}, ensure_ascii=False) if isinstance(s, dict) else s}")
verifier(code == 200 and s["marque"] == "coros" and s["nouvelles_seances"] == 8, f"8 séances importées : {code}")
verifier(s["seances_en_resume"] == 5 and s["quota_fit_atteint"] is True and s["quota_fit_restant"] == 0,
         "5 en résumé, limite atteinte")
recup = s["recuperation"]
verifier(recup["hrv"] == 7 and recup["fc_repos"] == 7 and recup["sommeil"] == 7 and recup["readiness"] == 1 and not recup["erreurs"],
         f"récupération : {recup}")
attendu = {"470000000101": "coros_fit", "470000000102": "coros_fit", "470000000103": "coros_fit",
           "470000000108": "coros_resume", "470000000104": "coros_resume", "470000000105": "coros_resume",
           "470000000106": "coros_resume", "470000000107": "coros_resume"}
codes = {a[0]: a[1] for a in etat.activites}
sources = {lab: (ligne(ID(lab, codes[lab])) or {}).get("source_donnees") for lab in attendu}
verifier(sources == attendu, f"origines : {sources}")
run = ligne(ID("470000000101", 100))
courbe = json.loads(run["courbe_json"])
verifier(run["sport"] == "running" and run["nom_seance"] == "Footing Z2" and abs(run["distance_km"] - 10.0) < 0.05
         and abs(run["duree_min"] - 50.0) < 0.1 and len(courbe) > 100 and len(json.loads(run["laps_json"])) == 2
         and run["cadence_moy"] > 170, f"course FIT : {run['sport']} {run['nom_seance']} {run['distance_km']} km "
         f"{run['duree_min']} min, {len(courbe)} points, cadence {run['cadence_moy']}")
from datetime import date, timedelta  # noqa: E402
verifier(run["date_act"][:10] == (date.today() - timedelta(days=1)).isoformat(), f"date locale : {run['date_act']}")
velo = ligne(ID("470000000102", 200))
verifier(velo["sport"] == "road_biking" and velo["np_watts"] and velo["tss"] == 85.0 and velo["training_load"] == 85.0,
         f"vélo : {velo['sport']} NP {velo['np_watts']} TSS {velo['tss']} charge {velo['training_load']}")
nat = ligne(ID("470000000103", 300))
verifier(nat["sport"] == "lap_swimming" and nat["swolf"] and abs(nat["distance_km"] - 2.0) < 0.01,
         f"natation : {nat['sport']} SWOLF {nat['swolf']} {nat['distance_km']} km")
renfo = ligne(ID("470000000104", 402))
verifier(renfo["sport"] == "strength_training" and renfo["bpm_moy"] == 110 and renfo["training_load"] == 64.0
         and abs(renfo["duree_min"] - 45.0) < 0.01, f"renfo en résumé : {renfo['sport']} {renfo['bpm_moy']} bpm charge {renfo['training_load']}")
sans_nom = ligne(ID("470000000105", 100))
verifier(sans_nom["nom_seance"] == "Course à pied", f"séance sans nom : « {sans_nom['nom_seance']} »")
physio = requete("SELECT hrv_nuit, fc_repos, score_sommeil, training_readiness, body_battery FROM etat_physiologique WHERE date_jour = ?",
                 date.today().isoformat())
verifier(physio == [(60, 48, 85, 82, None)] or (physio and physio[0][:4] == (60, 48, 85, 82)), f"état physiologique du jour : {physio}")
verifier(not etat.violations, f"aucun jeton envoyé à l'hôte des fichiers : {etat.violations}")

print("== 4. Deuxième synchro (rien de nouveau)")
code, s2 = appel("POST", "/api/sync-montre")
verifier(code == 200 and s2["nouvelles_seances"] == 0, f"aucune nouvelle séance : {s2.get('nouvelles_seances')}")

# ================================================================== 5. enrichissement
print("== 5. Enrichir")
cs.QUOTA_FIT_24H = 50
code, e = appel("POST", "/api/enrichir-activites")
verifier(code == 200 and e["marque"] == "coros" and e["seances_enrichies"] == 3 and e["a_enrichir"] == 1 and not e["quota_fit_atteint"],
         f"3 complétées, 1 en cours restante : {e}")
sources = {lab: ligne(ID(lab, codes[lab]))["source_donnees"] for lab in ("470000000104", "470000000105", "470000000106", "470000000107", "470000000108")}
verifier(sources == {"470000000104": "coros_fit", "470000000105": "coros_fit", "470000000106": "coros_sans_fit",
                     "470000000107": "coros_fit", "470000000108": "coros_resume"}, f"origines après Enrichir : {sources}")
verifier(ligne(ID("470000000104", 402))["nom_seance"] == "Renfo gainage", "nom conservé à l'enrichissement")
etat.en_cours_termine = True
code, e2 = appel("POST", "/api/enrichir-activites")
verifier(code == 200 and e2["seances_enrichies"] == 1 and e2["a_enrichir"] == 0, f"séance terminée complétée : {e2}")
appels_avant = len(etat.appels)
code, e3 = appel("POST", "/api/enrichir-activites")
fit_redemandes = [x for x in etat.appels[appels_avant:] if "Fit" in x[0]]
verifier(code == 200 and e3["seances_enrichies"] == 0 and not fit_redemandes, f"fichier corrompu non redemandé : {fit_redemandes}")

# ================================================================== 6. jetons : renouvellement simultané et 401
print("== 6. Jetons")
jetons = json.load(open(os.path.join(DOSSIER_JETONS, "connexion.json"), encoding="utf-8"))
jetons["expires_at"] = time.time() - 10
json.dump(jetons, open(os.path.join(DOSSIER_JETONS, "connexion.json"), "w", encoding="utf-8"))
avant = etat.nb_renouvellements
resultats = []
fils = [threading.Thread(target=lambda: resultats.append(appel("POST", "/api/sync-montre"))) for _ in range(2)]
fils.append(threading.Thread(target=lambda: resultats.append(appel("POST", "/api/enrichir-activites"))))
for f in fils:
    f.start()
for f in fils:
    f.join()
verifier(all(c == 200 for c, _ in resultats), f"3 appels simultanés réussis : {[c for c, _ in resultats]} {[r for c, r in resultats if c != 200]}")
verifier(etat.nb_renouvellements - avant == 1, f"un seul renouvellement : {etat.nb_renouvellements - avant}")
verifier(os.path.exists(os.path.join(DOSSIER_JETONS, "connexion.json")), "compte toujours connecté")
avant = etat.nb_renouvellements
etat.refus_401_restants = 1
code, s3 = appel("POST", "/api/sync-montre")
verifier(code == 200 and etat.nb_renouvellements - avant == 1, f"401 -> renouvellement puis succès : {code}")

# ================================================================== 7. corbeille et restauration
print("== 7. Corbeille")
code, r = appel("DELETE", "/api/activite/" + ID("470000000101", 100))
verifier(code == 200 and ligne(ID("470000000101", 100)) is None, "séance supprimée")
code, dash = appel("GET", "/api/dashboard")
verifier(any(i["activity_id"] == ID("470000000101", 100) for i in dash["ignorees"]), "séance dans la corbeille")
code, s4 = appel("POST", "/api/sync-montre")
verifier(code == 200 and s4["nouvelles_seances"] == 0 and ligne(ID("470000000101", 100)) is None, "la synchro ne la réimporte pas")
code, r = appel("POST", f"/api/activite/{ID('470000000101', 100)}/restaurer")
rest = ligne(ID("470000000101", 100))
verifier(code == 200 and rest and rest["source_donnees"] == "coros_fit" and rest["nom_seance"] == "Footing Z2",
         f"restaurée avec son nom et son fichier FIT : {code} {r} {rest and (rest['source_donnees'], rest['nom_seance'])}")

# ================================================================== 8. limite signalée par COROS lui-même
print("== 8. Limite atteinte côté COROS (erreur d'outil puis texte)")
from faux_coros import ACTIVITES  # noqa: E402
etat.activites.insert(0, ("470000000109", 100, 0, "11:00", "Footing midi", 1800, 6000, 136, 0, 1, 0, "fit"))
etat.activites.insert(0, ("470000000110", 200, 0, "12:30", "Vélo midi", 1800, 15000, 128, 170, 2, 7, "fit"))
codes = {a[0]: a[1] for a in etat.activites}
etat.limite_fichiers = etat.fichiers_servis
etat.quota_en_erreur = True
code, s5 = appel("POST", "/api/sync-montre")
verifier(code == 200 and s5["nouvelles_seances"] == 2 and s5["seances_en_resume"] == 2 and s5["quota_fit_atteint"],
         f"erreur de quota COROS -> résumés, synchro non interrompue : {code} {s5 if code != 200 else ''}")
etat.quota_en_erreur = False
code, e4 = appel("POST", "/api/enrichir-activites")
verifier(code == 200 and e4["seances_enrichies"] == 0 and e4["quota_fit_atteint"] and e4["a_enrichir"] == 2,
         f"texte de quota -> arrêt propre : {e4}")
etat.limite_fichiers = 10_000
code, e5 = appel("POST", "/api/enrichir-activites")
verifier(code == 200 and e5["seances_enrichies"] == 2, f"limite levée -> complétées : {e5}")

# ================================================================== 9. panne de COROS : arrêt net
print("== 9. Panne de COROS")
etat.activites.insert(0, ("470000000111", 100, 0, "17:00", "Footing soir", 1800, 6000, 136, 0, 1, 0, "fit"))
etat.refus_401_restants = 0
serveur_mcp_orig = etat.outil
etat.outil = lambda nom, args: (_ for _ in ()).throw(RuntimeError("panne"))  # le gestionnaire HTTP renverra 500
try:
    code, r = appel("POST", "/api/sync-montre")
finally:
    etat.outil = serveur_mcp_orig
verifier(code in (500, 502), f"panne -> erreur claire : {code} {r}")
code, s6 = appel("POST", "/api/sync-montre")
verifier(code == 200 and s6["nouvelles_seances"] == 1, f"reprise après la panne : {code} {s6.get('nouvelles_seances') if isinstance(s6, dict) else s6}")

# ================================================================== 10. diagnostic
print("== 10. Diagnostic")
code, dg = appel("POST", "/api/montre/coros/diagnostic")
chemin = os.path.join(ESSAI, "diagnostic_coros.json")
contenu = open(chemin, encoding="utf-8").read() if os.path.exists(chemin) else ""
jetons = json.load(open(os.path.join(DOSSIER_JETONS, "connexion.json"), encoding="utf-8"))
verifier(code == 200 and dg["nb_outils"] == len(etat.outils()) and dg["activites_reconnues"] >= 1, f"diagnostic : {dg}")
verifier(contenu and jetons["access_token"] not in contenu and jetons["refresh_token"] not in contenu
         and "poll" not in contenu.lower(), "diagnostic sans jeton")

# ================================================================== 11. Garmin inchangé (aiguillage)
print("== 11. Aiguillage Garmin")
appels_garmin = []
routeur_seances._sync_garmin_sync = lambda: appels_garmin.append("sync") or {"nouvelles_seances": 0, "seances_validees": 0, "recuperation": {}}
routeur_seances._enrichir_activites_sync = lambda: appels_garmin.append("enrichir") or 7
routeur_seances._restaurer_activite_sync = lambda i: appels_garmin.append(("restaurer", i))
code, m = appel("PUT", "/api/montre", json={"marque": "garmin"})
code, g1 = appel("POST", "/api/sync-montre")
code2, g2 = appel("POST", "/api/enrichir-activites")
code3, g3 = appel("POST", "/api/activite/123456789/restaurer")
verifier(code == 200 and g1["marque"] == "garmin" and code2 == 200 and g2 == {"status": "ok", "marque": "garmin", "seances_enrichies": 7}
         and code3 == 200, f"routes Garmin : {g1} {g2} {code3}")
verifier(appels_garmin == ["sync", "enrichir", ("restaurer", "123456789")], f"fonctions Garmin appelées : {appels_garmin}")
verifier(appel("POST", "/api/sync-garmin")[0] == 404, "ancienne route /api/sync-garmin retirée (remplacée par /api/sync-montre)")

# ================================================================== 12. tableau de bord et détail
print("== 12. Tableau de bord et détail")
code, dash = appel("GET", "/api/dashboard")
verifier(code == 200 and dash["montre"]["marque"] == "garmin" and all(len(a) == 17 for a in dash["activites"]),
         "activités du tableau de bord : 17 colonnes")
code, det = appel("GET", "/api/activite/" + ID("470000000102", 200))
verifier(code == 200 and det["source_donnees"] == "coros_fit" and det["courbe"] and det["zones_fc"], "détail d'une séance COROS")
code, det = appel("GET", "/api/activite/" + ID("470000000106", 100))
verifier(code == 200 and det["source_donnees"] == "coros_sans_fit", "détail d'une séance sans fichier")

# ================================================================== 13. déconnexion
print("== 13. Déconnexion")
code, m = appel("POST", "/api/montre/coros/deconnexion")
verifier(code == 200 and m["coros"]["connecte"] is False and etat.nb_revocations == 1, f"déconnecté, jeton révoqué : {m['coros']}")
verifier(not os.path.exists(os.path.join(DOSSIER_JETONS, "connexion.json")), "jetons effacés")
appel("PUT", "/api/montre", json={"marque": "coros"})
code, r = appel("POST", "/api/sync-montre")
verifier(code == 400 and "Aucun compte COROS" in str(r), "synchro refusée après déconnexion")

serveur_app.should_exit = True
serveur_coros.shutdown()
banc.terminer()
