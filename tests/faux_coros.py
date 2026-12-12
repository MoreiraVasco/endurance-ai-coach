"""
Faux serveur COROS pour les essais hors ligne : passerelle (découverte), inscription OAuth, session de connexion CLI,
autorisation PKCE, jetons (renouvellement avec rotation), serveur MCP (JSON ou SSE) et fichiers FIT signés.
Les fichiers FIT sont fabriqués par tests/fit_minimal.py.
"""
import base64
import hashlib
import json
import math
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

from fit_minimal import encoder as _encoder_fit


class Encoder:
    """Même usage que l'encodeur du SDK FIT de Garmin (on_mesg puis close), sans dépendance."""

    def __init__(self):
        self._messages = []

    def on_mesg(self, numero, valeurs):
        self._messages.append((numero, valeurs))

    def close(self):
        return _encoder_fit(self._messages)

EPOQUE_FIT_UNIX = 631065600
ADRESSE_RETOUR = "http://127.0.0.1:43123/callback"


def fabriquer_fit(debut_local: datetime, sport: int, sous_sport: int, duree_s: int, distance_m: float,
                  bpm: int, puissance: int = 0) -> bytes:
    """Fichier FIT d'activité d'une montre COROS factice (heure locale de Paris en hiver : UTC+1)."""
    natation = sport == 5
    t0 = int((debut_local - timedelta(hours=1)).replace(tzinfo=timezone.utc).timestamp()) - EPOQUE_FIT_UNIX
    enc = Encoder()
    enc.on_mesg(0, {"type": 4, "manufacturer": 294, "product": 841, "time_created": t0})
    vitesse = distance_m / duree_s if duree_s else 0.0
    fc_max = 0
    pas = 5 if natation else 1
    for i in range(0, duree_s, pas):
        fc = int(bpm + 6 * i / duree_s + 3 * math.sin(i / 60))
        fc_max = max(fc_max, fc)
        rec = {"timestamp": t0 + i, "heart_rate": fc}
        if not natation and distance_m:
            rec.update({
                "distance": round(vitesse * i, 2),
                "enhanced_speed": round(vitesse, 3),
                "enhanced_altitude": round(120 + 8 * math.sin(i / 300), 1),
                "cadence": 86 if sport == 2 else 88,
            })
        if puissance:
            rec["power"] = int(puissance + 25 * math.sin(i / 45))
        enc.on_mesg(20, rec)
    moitie = duree_s // 2
    for k in range(2):
        tour = {
            "timestamp": t0 + (k + 1) * moitie, "start_time": t0 + k * moitie,
            "total_elapsed_time": moitie, "total_timer_time": moitie, "total_distance": distance_m / 2,
            "avg_heart_rate": bpm + 1 + 3 * k, "max_heart_rate": fc_max, "intensity": 0,
            "sport": sport, "sub_sport": sous_sport,
        }
        if puissance:
            tour["avg_power"] = puissance
        enc.on_mesg(19, tour)
    nb_longueurs = 0
    if natation:
        nb_longueurs = int(distance_m // 25)
        duree_longueur = duree_s / nb_longueurs
        for k in range(nb_longueurs):
            enc.on_mesg(101, {
                "timestamp": t0 + int((k + 1) * duree_longueur), "start_time": t0 + int(k * duree_longueur),
                "total_elapsed_time": duree_longueur, "total_timer_time": duree_longueur,
                "total_strokes": 14, "avg_speed": 25 / duree_longueur, "swim_stroke": 0, "length_type": 1,
            })
    session = {
        "timestamp": t0 + duree_s, "start_time": t0, "sport": sport, "sub_sport": sous_sport,
        "total_elapsed_time": duree_s, "total_timer_time": duree_s, "total_distance": distance_m,
        "avg_heart_rate": bpm + 3, "max_heart_rate": fc_max, "total_ascent": 0 if natation else 45,
        "num_laps": 2, "total_calories": 600,
    }
    if puissance:
        session.update({"avg_power": puissance, "normalized_power": puissance + 8, "training_stress_score": 85.0})
    if natation:
        session.update({"pool_length": 25.0, "num_active_lengths": nb_longueurs, "avg_stroke_count": 14.0})
    enc.on_mesg(18, session)
    enc.on_mesg(34, {"timestamp": t0 + duree_s, "total_timer_time": duree_s, "num_sessions": 1,
                     "local_timestamp": t0 + duree_s + 3600})
    return enc.close()


# label, code sport COROS, jours avant aujourd'hui, heure, nom, durée s, distance m, FC, puissance, sport FIT,
# sous-sport FIT, cas (fit : lien signé, joint : fichier joint seulement, corrompu, en_cours)
ACTIVITES = [
    ("470000000108", 100, 0, "06:30", "Footing en cours", 1200, 3500, 135, 0, 1, 0, "en_cours"),
    ("470000000101", 100, 1, "07:10", "Footing Z2", 3000, 10000, 138, 0, 1, 0, "fit"),
    ("470000000102", 200, 2, "09:00", "Sortie vélo", 5400, 45000, 132, 190, 2, 7, "fit"),
    ("470000000103", 300, 3, "12:15", "Natation 2 km", 2400, 2000, 128, 0, 5, 17, "fit"),
    ("470000000104", 402, 4, "18:30", "Renfo gainage", 2700, 0, 110, 0, 10, 20, "joint"),
    ("470000000105", 100, 6, "07:00", None, 3600, 12000, 142, 0, 1, 0, "fit"),
    ("470000000106", 100, 12, "07:00", "Fractionné", 3300, 11000, 150, 0, 1, 0, "corrompu"),
    ("470000000107", 102, 25, "08:00", "Trail du dimanche", 7200, 18000, 140, 0, 1, 3, "fit"),
]


def _hms(secondes: int) -> str:
    return f"{secondes // 3600}:{secondes % 3600 // 60:02d}:{secondes % 60:02d}"


class FauxCoros:
    def __init__(self) -> None:
        self.verrou = threading.Lock()
        self.base = ""
        self.clients: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.codes: dict[str, dict] = {}
        self.acces: dict[str, float] = {}       # jeton d'accès -> expiration (epoch)
        self.renouvellement: set[str] = set()   # jetons de renouvellement valides
        self.duree_acces_s = 3600
        self.nb_inscriptions = 0
        self.nb_renouvellements = 0
        self.nb_revocations = 0
        self.nb_claims_en_attente = 1           # « pending » avant l'autorisation
        self.appels: list[tuple[str, dict]] = []
        self.telechargements: list[str] = []
        self.violations: list[str] = []         # ex. jeton envoyé à l'hôte des fichiers
        self.limite_fichiers = 1000             # limite côté serveur (fichiers par 24 h)
        self.fichiers_servis = 0
        self.quota_en_erreur = False            # limite signalée par isError (sinon par un texte)
        self.sse = True                         # alterne JSON / SSE
        self._compteur_sse = 0
        self.refus_401_restants = 0             # force des 401 sur /mcp (test du renouvellement)
        self.en_cours_termine = False           # l'activité « en cours » est-elle terminée ?
        self.activites = list(ACTIVITES)
        self.fit_cache: dict[str, bytes] = {}
        # calendrier des séances planifiées (envoi des séances du plan)
        self.calendrier: dict[str, dict] = {}    # idInPlan -> {date, course, realisee}
        self.prochain_id = 100
        self.format_reponses = "json"          # « json » ou « texte » (réponses rédigées pour une IA)
        self.perdre_reponse_creation = False     # crée la séance puis répond 502
        self.refus_creation = ""               # message de refus (isError) de la prochaine création
        self.ecarts_schema: list[str] = []       # écarts des séances reçues au schéma COROS

    # -------------------------------------------------------------- données
    def _date(self, jours: int, heure: str) -> datetime:
        j = date.today() - timedelta(days=jours)
        h, m = (int(x) for x in heure.split(":"))
        return datetime(j.year, j.month, j.day, h, m)

    def fit(self, label: str) -> bytes:
        if label not in self.fit_cache:
            a = next(x for x in self.activites if x[0] == label)
            self.fit_cache[label] = fabriquer_fit(self._date(a[2], a[3]), a[9], a[10], a[5], a[6], a[7], a[8])
        return self.fit_cache[label]

    def liste(self, debut: str, fin: str, limite: int) -> str:
        d = datetime.strptime(debut, "%Y%m%d").date()
        f = datetime.strptime(fin, "%Y%m%d").date()
        trouvees = [a for a in self.activites if d <= self._date(a[2], a[3]).date() <= f][:limite]
        lignes = [f"Sport Records — {d.isoformat()} to {f.isoformat()} ({len(trouvees)} records)", ""]
        for n, a in enumerate(trouvees, 1):
            quand = self._date(a[2], a[3])
            titre = a[4] or f"Sport({a[1]})"
            lignes.append(f"{n}. {titre} — {quand.strftime('%Y-%m-%d %H:%M')}")
            lignes.append(f"   Label ID: {a[0]} | Sport Type: {a[1]}")
            lignes.append(f"   Duration: {_hms(a[5])} | Distance: {a[6] / 1000:.2f} km")
            if a[6]:
                allure = a[5] / (a[6] / 1000)
                lignes.append(f"   Average Pace: {int(allure // 60)}:{int(allure % 60):02d} /km")
        return "\n".join(lignes)

    def detail(self, label: str) -> str:
        a = next((x for x in self.activites if x[0] == label), None)
        if not a:
            return ""
        texte = [f"Sport({a[1]}) Activity Details", ""]
        if a[11] == "en_cours" and not self.en_cours_termine:
            texte.append("Status: in progress. Metrics reflect data uploaded so far and will change when the activity ends.")
        texte += [f"Workout Time: {_hms(a[5])}", f"Distance: {a[6] / 1000:.2f} km",
                  f"Average Heart Rate: {a[7]} bpm", f"Max Heart Rate: {a[7] + 20} bpm", "Training Load: 64",
                  "Calories: 520 kcal"]
        if a[8]:
            texte.append(f"Average Power: {a[8]} W")
        return "\n".join(texte)

    # -------------------------------------------------------------- outils MCP
    def outil(self, nom: str, args: dict) -> dict:
        texte = lambda t: {"content": [{"type": "text", "text": t}], "isError": False}  # noqa: E731
        erreur = lambda t: {"content": [{"type": "text", "text": t}], "isError": True}  # noqa: E731
        self.appels.append((nom, args))
        if nom == "querySportRecords":
            return texte(self.liste(args["startDate"], args["endDate"], int(args.get("limit") or 20)))
        if nom == "getActivityDetail":
            return texte(self.detail(str(args["labelId"])))
        if nom in ("queryActivityFitFileDownloadUrls", "downloadActivityFitFiles"):
            label = str(args.get("labelId"))
            a = next((x for x in self.activites if x[0] == label), None)
            if not a:
                return erreur("Activity not found.")
            if a[11] == "en_cours" and not self.en_cours_termine:
                return texte("This activity is still in progress; the FIT file is available after it ends.")
            with self.verrou:
                if self.fichiers_servis >= self.limite_fichiers:
                    message = "Download quota exceeded: 50 files per 24 hours."
                    return erreur(message) if self.quota_en_erreur else texte(message)
                self.fichiers_servis += 1
            if nom == "queryActivityFitFileDownloadUrls":
                if a[11] == "joint":
                    return texte("No download link is available for this activity in this client.")
                lien = f"{self.base}/fichiers/{label}.fit?Expires=9999999999&Signature={secrets.token_hex(8)}"
                return texte(f"FIT File Download Links (1 file)\n\n1. {label}.fit\n   URL: {lien}\n   Expires in: 60 minutes")
            blob = base64.b64encode(self.fit(label)).decode()
            return {"content": [{"type": "text", "text": "1 FIT file attached."},
                                {"type": "resource", "resource": {"uri": f"coros://fit/{label}.fit",
                                                                  "mimeType": "application/octet-stream", "blob": blob}}],
                    "isError": False}
        aujourd_hui = date.today()
        if nom == "querySleepHrv":
            jours = min(7, int(args.get("days") or 7))
            lignes = ["Sleep HRV", ""]
            for k in range(jours):
                j = aujourd_hui - timedelta(days=k)
                lignes += [j.isoformat(), f"Average HRV: {60 + k} ms", "Normal Range: 52-71 ms", "Evaluation: Normal", ""]
            return texte("\n".join(lignes))
        if nom == "queryRestingHeartRate":
            jours = int(args.get("days") or 7)
            lignes = ["Resting Heart Rate", ""]
            for k in range(jours):
                lignes.append(f"{(aujourd_hui - timedelta(days=k)).isoformat()}: {48 + k % 3} bpm")
            return texte("\n".join(lignes))
        if nom == "querySleepOverview":
            jours = int(args.get("days") or 7)
            lignes = ["Sleep Overview", ""]
            for k in range(jours):
                j = aujourd_hui - timedelta(days=k)
                veille = j - timedelta(days=1)
                lignes += [j.isoformat(), f"Sleep Score: {85 - k}", "Daily Sleep: 7h 57min (incl. naps)",
                           f"Main Sleep Window: {veille.isoformat()} 23:28 - {j.isoformat()} 07:30", "Naps Total: 0 min", ""]
            return texte("\n".join(lignes))
        if nom == "queryRecoveryStatus":
            return texte("Recovery Status\n\nCurrent Recovery: 82%\nRecovery Level: Good\nTime to Full Recovery: 6 h")
        if nom == "queryDevices":
            return texte("Devices\n\n1. COROS PACE 3 — firmware V3.0")
        if nom in ("createScheduledWorkout", "updateScheduledWorkout"):
            from validateur_course import controler
            ecarts = controler(nom, args)
            if ecarts:
                self.ecarts_schema.extend(ecarts)
                return erreur("Invalid course: " + "; ".join(ecarts[:3]))
            if nom == "createScheduledWorkout" and self.refus_creation:
                message, self.refus_creation = self.refus_creation, ""
                return erreur(message)
            if nom == "updateScheduledWorkout":
                existante = self.calendrier.get(str(args["idInPlan"]))
                if not existante or existante["date"] != args["date"]:
                    return erreur("Scheduled workout not found on that date.")
                if existante["realisee"]:
                    return erreur("This workout is completed and cannot be edited.")
                del self.calendrier[str(args["idInPlan"])]
            ident = str(self.prochain_id)   # COROS peut changer l'identifiant à chaque mise à jour
            self.prochain_id += 1
            self.calendrier[ident] = {"date": args["date"], "course": args["course"], "realisee": False}
            autres = [{"idInPlan": i, "courseName": s["course"]["courseName"]} for i, s in self.calendrier.items()
                      if s["date"] == args["date"] and i != ident]
            if self.format_reponses == "texte":
                return texte(f"Workout saved on {args['date']}.\nidInPlan: {ident}\nOther workouts that day: {len(autres)}")
            return texte(json.dumps({"saved": True, "otherWorkouts": autres,
                                     "workout": {"idInPlan": ident, "courseName": args["course"]["courseName"],
                                                 "date": args["date"]}}))
        if nom == "queryScheduledWorkoutDetails":
            s = self.calendrier.get(str(args.get("idInPlan")))
            if not s or s["date"] != args.get("date"):
                return erreur("Scheduled workout not found.")
            if self.format_reponses == "texte":
                return texte(f"Scheduled workout: {s['course']['courseName']}\n"
                             f"Editable: {'No (completed)' if s['realisee'] else 'Yes'}")
            return texte(json.dumps({"date": s["date"], "idInPlan": str(args["idInPlan"]),
                                     "editable": not s["realisee"], "course": s["course"]}))
        if nom == "queryTrainingSchedule":
            debut = args.get("startDate") or date.today().strftime("%Y%m%d")
            fin = args.get("endDate") or debut
            jours: dict[str, list] = {}
            for i, s in self.calendrier.items():
                if debut <= s["date"] <= fin:
                    jours.setdefault(s["date"], []).append({"idInPlan": i, "course": {"courseName": s["course"]["courseName"]}})
            return texte(json.dumps({"schedule": [{"date": d, "workouts": w} for d, w in sorted(jours.items())]}))
        if nom == "queryActivityLapData":
            return texte(json.dumps({"lapGroups": [{"laps": [{"lapIndex": 1, "distance": 100000, "avgHr": 143}]}]}))
        return erreur(f"Unknown tool {nom}")

    def outils(self) -> list[dict]:
        noms = ["querySportRecords", "getActivityDetail", "queryActivityLapData", "queryActivityFitFileDownloadUrls",
                "downloadActivityFitFiles", "querySleepHrv", "queryRestingHeartRate", "querySleepOverview",
                "queryRecoveryStatus", "queryDevices", "createScheduledWorkout", "queryScheduledWorkoutDetails",
                "updateScheduledWorkout", "queryTrainingSchedule"]
        return [{"name": n, "description": f"Outil factice {n}", "inputSchema": {"type": "object", "properties": {}}}
                for n in noms]


def creer_serveur(etat: FauxCoros) -> ThreadingHTTPServer:
    class Gestion(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # silencieux
            pass

        def _envoyer(self, code: int, corps: bytes = b"", type_contenu: str = "application/json", entetes=None):
            self.send_response(code)
            self.send_header("Content-Type", type_contenu)
            self.send_header("Content-Length", str(len(corps)))
            for cle, valeur in (entetes or {}).items():
                self.send_header(cle, valeur)
            self.end_headers()
            if corps:
                self.wfile.write(corps)

        def _json(self, code: int, objet) -> None:
            self._envoyer(code, json.dumps(objet).encode())

        def _corps(self) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == "/.well-known/openid-configuration":
                return self._json(200, {"issuer": etat.base, "token_endpoint": f"{etat.base}/oauth2/token"})
            if url.path == "/oauth2/authorize":
                ok = (q.get("client_id") in etat.clients and q.get("redirect_uri") == ADRESSE_RETOUR
                      and q.get("code_challenge_method") == "S256" and q.get("resource") == f"{etat.base}/mcp"
                      and q.get("response_type") == "code" and q.get("login_ticket") == "ticket-ok"
                      and q.get("scope") == "openid offline_access mcp.tools")
                if not ok:
                    return self._json(400, {"error": "invalid_request"})
                code = secrets.token_urlsafe(12)
                etat.codes[code] = {"client_id": q["client_id"], "challenge": q["code_challenge"]}
                retour = ADRESSE_RETOUR + "?" + urlencode({"code": code, "state": q.get("state", "")})
                return self._envoyer(302, b"", entetes={"Location": retour})
            if url.path.startswith("/fichiers/"):
                if self.headers.get("Authorization"):
                    etat.violations.append("jeton envoyé à l'hôte des fichiers FIT")
                label = url.path.rsplit("/", 1)[-1].removesuffix(".fit")
                etat.telechargements.append(label)
                a = next((x for x in etat.activites if x[0] == label), None)
                if a and a[11] == "corrompu":
                    return self._envoyer(200, b"ceci n'est pas un fichier FIT" * 10, "application/octet-stream")
                return self._envoyer(200, etat.fit(label), "application/octet-stream")
            return self._json(404, {"error": "not_found"})

        def do_POST(self):
            url = urlparse(self.path)
            brut = self._corps()
            if url.path == "/connect/register":
                d = json.loads(brut or b"{}")
                if (d.get("redirect_uris") != [ADRESSE_RETOUR] or d.get("token_endpoint_auth_method") != "none"
                        or "refresh_token" not in (d.get("grant_types") or [])):
                    return self._json(400, {"error": "invalid_client_metadata"})
                etat.nb_inscriptions += 1
                client_id = f"client-{etat.nb_inscriptions}"
                etat.clients[client_id] = d
                return self._json(201, {"client_id": client_id})
            if url.path == "/api/v1/cli/login-sessions":
                d = json.loads(brut or b"{}")
                if d.get("clientId") not in etat.clients:
                    return self._json(400, {"error": "unknown_client"})
                sid = f"sess-{len(etat.sessions) + 1}"
                etat.sessions[sid] = {"poll": secrets.token_hex(8), "claims": 0, "fini": False}
                expire = (datetime.now(timezone.utc) + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
                return self._json(200, {"sessionId": sid, "pollToken": etat.sessions[sid]["poll"],
                                        "loginUrl": f"{etat.base}/login?session={sid}", "expiresAt": expire,
                                        "intervalSeconds": 2})
            if url.path.startswith("/api/v1/cli/login-sessions/") and url.path.endswith("/claim"):
                sid = url.path.split("/")[-2]
                s = etat.sessions.get(sid)
                if not s or self.headers.get("X-Poll-Token") != s["poll"]:
                    return self._json(403, {"error": "forbidden"})
                if s["fini"]:
                    return self._json(200, {"status": "claimed"})
                s["claims"] += 1
                if s["claims"] <= etat.nb_claims_en_attente:
                    return self._json(200, {"status": "pending"})
                s["fini"] = True
                return self._json(200, {"status": "authorized", "loginTicket": "ticket-ok"})
            if url.path == "/oauth2/token":
                f = {k: v[0] for k, v in parse_qs(brut.decode()).items()}
                if f.get("grant_type") == "authorization_code":
                    c = etat.codes.pop(f.get("code", ""), None)
                    defi = base64.urlsafe_b64encode(hashlib.sha256(f.get("code_verifier", "").encode()).digest()).decode().rstrip("=")
                    if not c or c["client_id"] != f.get("client_id") or c["challenge"] != defi or f.get("redirect_uri") != ADRESSE_RETOUR:
                        return self._json(400, {"error": "invalid_grant"})
                elif f.get("grant_type") == "refresh_token":
                    time.sleep(0.3)  # élargit la fenêtre d'une éventuelle course entre deux renouvellements
                    with etat.verrou:
                        if f.get("refresh_token") not in etat.renouvellement:
                            return self._json(400, {"error": "invalid_grant", "error_description": "refresh token reused"})
                        etat.renouvellement.discard(f["refresh_token"])
                        etat.nb_renouvellements += 1
                else:
                    return self._json(400, {"error": "unsupported_grant_type"})
                acces, renouv = secrets.token_hex(12), secrets.token_hex(12)
                with etat.verrou:
                    etat.acces[acces] = time.time() + etat.duree_acces_s
                    etat.renouvellement.add(renouv)
                return self._json(200, {"access_token": acces, "refresh_token": renouv, "token_type": "Bearer",
                                        "expires_in": etat.duree_acces_s, "scope": "openid offline_access mcp.tools"})
            if url.path == "/oauth2/revoke":
                etat.nb_revocations += 1
                return self._json(200, {})
            if url.path == "/mcp":
                jeton = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
                if etat.refus_401_restants > 0:
                    etat.refus_401_restants -= 1
                    return self._envoyer(401, b"", entetes={"WWW-Authenticate": 'Bearer resource_metadata="x"'})
                if etat.acces.get(jeton, 0) < time.time():
                    return self._envoyer(401, b"", entetes={"WWW-Authenticate": 'Bearer resource_metadata="x"'})
                requete = json.loads(brut or b"{}")
                methode = requete.get("method")
                if methode == "initialize":
                    resultat = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                "serverInfo": {"name": "faux-coros", "version": "0"}}
                elif methode == "tools/list":
                    resultat = {"tools": etat.outils()}
                elif methode == "tools/call":
                    p = requete.get("params") or {}
                    resultat = etat.outil(p.get("name"), p.get("arguments") or {})
                    if (p.get("name") == "createScheduledWorkout" and etat.perdre_reponse_creation
                            and not resultat.get("isError")):
                        etat.perdre_reponse_creation = False   # séance créée, réponse perdue
                        return self._envoyer(502, b"Bad Gateway", "text/plain")
                else:
                    return self._json(200, {"jsonrpc": "2.0", "id": requete.get("id"),
                                            "error": {"code": -32601, "message": "Method not found"}})
                reponse = {"jsonrpc": "2.0", "id": requete.get("id"), "result": resultat}
                etat._compteur_sse += 1
                if etat.sse and etat._compteur_sse % 2 == 0:
                    corps = f"event: message\ndata: {json.dumps(reponse)}\n\n".encode()
                    return self._envoyer(200, corps, "text/event-stream")
                return self._json(200, reponse)
            return self._json(404, {"error": "not_found"})

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestion)
    etat.base = f"http://127.0.0.1:{serveur.server_address[1]}"
    return serveur
