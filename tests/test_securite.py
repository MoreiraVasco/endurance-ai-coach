"""
Protection de l'application contre les autres sites ouverts dans le navigateur (core/securite.py, middleware de
app.py) : nom d'hôte (DNS rebinding), origine des modifications, lecture de l'API depuis un autre site, en-têtes de
sécurité. Vrai serveur uvicorn sur 127.0.0.1 et vraies requêtes HTTP ; base d'exemple ; aucun appel réseau extérieur.
"""
import http.client
import json

import banc

DOSSIER = banc.preparer("securite")
import faux_gemini as g  # noqa: E402

g.installer()
banc.bloquer_garmin()
import donnees_exemple  # noqa: E402

EXEMPLE = donnees_exemple.creer_base()

from starlette.requests import Request  # noqa: E402

import app as module_app  # noqa: E402
from core import securite  # noqa: E402
from core.database import get_connection  # noqa: E402
from core.repo_profils import creer_profil_entrainement  # noqa: E402
from routers.connexions import exiger_meme_origine  # noqa: E402

verifier, egal = banc.verifier, banc.egal

PORT = banc.port_libre()
HOTE = f"127.0.0.1:{PORT}"
ICI = f"http://{HOTE}"
AUTRE_SITE = "https://site-piege.example"
TAILSCALE = "machine.tailnet-exemple.ts.net"  # nom fictif : jamais l'adresse réelle d'un utilisateur


def requete(methode: str, chemin: str, host: str | None = HOTE, corps=None, **en_tetes):
    """Requête HTTP brute (en-têtes Host / Origin / Sec-Fetch-Site choisis) ; renvoie (statut, en-têtes, JSON ou texte)."""
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    try:
        c.putrequest(methode, chemin, skip_host=True, skip_accept_encoding=True)
        if host is not None:
            c.putheader("Host", host)
        donnees = json.dumps(corps).encode() if corps is not None else b""
        if corps is not None:
            c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", str(len(donnees)))
        for nom, valeur in en_tetes.items():
            c.putheader(nom.replace("_", "-"), valeur)
        c.endheaders(donnees)
        r = c.getresponse()
        brut = r.read().decode("utf-8", "replace")
        try:
            contenu = json.loads(brut)
        except ValueError:
            contenu = brut
        return r.status, {k.lower(): v for k, v in r.getheaders()}, contenu
    finally:
        c.close()


def profil_existe(pid: int) -> bool:
    with get_connection() as conn:
        return conn.execute("SELECT 1 FROM profils_entrainement WHERE id = ?", (pid,)).fetchone() is not None


# ---------------------------------------------------------------------------------------------------------------
banc.titre("U - Règles (core/securite.py)")
egal("nom d'hôte sans le port", [securite.nom_hote(h) for h in ("127.0.0.1:7255", "LOCALHOST", "[::1]:80", "", None)],
     ["127.0.0.1", "localhost", "::1", None, None])
for host, attendu in [("127.0.0.1:7255", True), ("localhost:8000", True), ("[::1]:7255", True), (TAILSCALE, True),
                      ("site-piege.example", False), ("127.0.0.1.site-piege.example", False),
                      ("ts.net.site-piege.example", False), ("192.168.1.60:7255", False), ("", False), (None, False)]:
    egal(f"hôte « {host} » {'accepté' if attendu else 'refusé'}", securite.hote_autorise(host), attendu)
verifier(securite.hote_autorise("monserveur.lan:7255", ["monserveur.lan"]), "nom ajouté par ENDURANCE_HOTES_AUTORISES")
verifier(securite.hote_autorise("nimporte.quoi", ["*"]), "« * » désactive le contrôle du nom d'hôte")
cas_origine = [
    ("GET", {"origin": AUTRE_SITE, "host": HOTE}, None),
    ("POST", {"origin": ICI, "host": HOTE}, None),
    ("POST", {"host": HOTE}, None),
    ("POST", {"origin": AUTRE_SITE, "host": HOTE}, securite.MESSAGE_ORIGINE),
    ("DELETE", {"origin": "null", "host": HOTE}, securite.MESSAGE_ORIGINE),
    ("PUT", {"origin": "http://127.0.0.1:9999", "host": HOTE}, securite.MESSAGE_ORIGINE),
    ("PATCH", {"sec-fetch-site": "cross-site", "host": HOTE}, securite.MESSAGE_ORIGINE),
    ("POST", {"sec-fetch-site": "same-origin", "host": HOTE}, None),
]
for methode, en_tetes, attendu in cas_origine:
    egal(f"{methode} {en_tetes} : {'refusée' if attendu else 'acceptée'}", securite.refus_origine(methode, en_tetes),
         attendu)


def requete_starlette(methode: str, en_tetes: dict) -> Request:
    return Request({"type": "http", "method": methode, "path": "/", "headers":
                    [(k.lower().encode(), v.encode()) for k, v in en_tetes.items()]})


try:
    exiger_meme_origine(requete_starlette("POST", {"origin": AUTRE_SITE, "host": HOTE}))
    verifier(False, "seconde barrière des connexions : autre site refusé")
except Exception as exc:  # noqa: BLE001
    egal("seconde barrière des connexions : autre site refusé", getattr(exc, "status_code", None), 403)
exiger_meme_origine(requete_starlette("POST", {"origin": ICI, "host": HOTE}))
verifier(True, "seconde barrière des connexions : page de l'application acceptée")

# ---------------------------------------------------------------------------------------------------------------
banc.titre("H - Nom d'hôte (vrai serveur)")
banc.demarrer_serveur_appli(PORT)
statut, entetes, _ = requete("GET", "/")
egal("page d'accueil par 127.0.0.1", statut, 200)
for host in (f"localhost:{PORT}", f"[::1]:{PORT}", TAILSCALE):
    egal(f"page d'accueil par « {host} »", requete("GET", "/", host=host)[0], 200)
statut, entetes, contenu = requete("GET", "/api/dashboard", host="site-piege.example")
verifier(statut == 400 and contenu == {"detail": securite.MESSAGE_HOTE},
         "DNS rebinding : nom d'un autre site pointé vers 127.0.0.1, lecture refusée", (statut, contenu))
statut, _, _ = requete("POST", f"/api/profils/{EXEMPLE['profil_id']}/activer", host="site-piege.example",
                       Origin="http://site-piege.example")
egal("DNS rebinding : modification refusée même si l'origine et l'hôte concordent", statut, 400)
egal("requête sans en-tête Host refusée", requete("GET", "/", host=None)[0], 400)

# ---------------------------------------------------------------------------------------------------------------
banc.titre("O - Origine des modifications")
with get_connection() as conn:
    jetable = creer_profil_entrainement(conn, {"nom_profil": "Profil jetable", "volume_hebdo_cible_h": 8}, activer=False)["id"]
verifier(profil_existe(jetable), "profil jetable créé (inactif)")
statut, _, contenu = requete("DELETE", f"/api/profils/{jetable}", Origin=AUTRE_SITE)
verifier(statut == 403 and contenu == {"detail": securite.MESSAGE_ORIGINE} and profil_existe(jetable),
         "un autre site ne peut pas supprimer un profil", (statut, contenu))
egal("origine « null » (iframe isolée, fichier local) refusée",
     requete("DELETE", f"/api/profils/{jetable}", Origin="null")[0], 403)
egal("autre application sur le même PC (127.0.0.1, autre port) refusée",
     requete("DELETE", f"/api/profils/{jetable}", Origin="http://127.0.0.1:9999")[0], 403)
egal("formulaire d'un autre site sans Origin mais marqué cross-site refusé",
     requete("DELETE", f"/api/profils/{jetable}", Sec_Fetch_Site="cross-site")[0], 403)
verifier(profil_existe(jetable), "le profil jetable est toujours là")
statut, _, _ = requete("DELETE", f"/api/profils/{jetable}", Origin=ICI, Sec_Fetch_Site="same-origin")
verifier(statut == 200 and not profil_existe(jetable), "la page de l'application, elle, le supprime", statut)
egal("programme sans navigateur (curl, lanceur) : accepté",
     requete("POST", f"/api/profils/{EXEMPLE['profil_id']}/activer")[0], 200)
egal("par Tailscale, page servie sous la même adresse : acceptée",
     requete("POST", f"/api/profils/{EXEMPLE['profil_id']}/activer", host=TAILSCALE, Origin=f"https://{TAILSCALE}")[0],
     200)

banc.titre("A - Toutes les routes de modification sont couvertes")
# Liste lue dans le schéma OpenAPI : FastAPI imbrique les routeurs inclus, app.routes ne les détaille plus.
routes = []
for chemin, operations in module_app.app.openapi()["paths"].items():
    for methode in sorted(m.upper() for m in operations if m.upper() not in securite.METHODES_SANS_EFFET):
        concret = "/".join("1" if m.startswith("{") else m for m in chemin.split("/"))
        routes.append((methode, concret))
verifier(len(routes) >= 30, "routes de modification trouvées", len(routes))
refusees = [(m, c, requete(m, c, Origin=AUTRE_SITE)[0]) for m, c in routes]
egal("chaque route de modification refuse un autre site (403)", [r for r in refusees if r[2] != 403], [])
verifier(not g.REQUETES, "aucun appel Gemini déclenché par ces tentatives", len(g.REQUETES))

# ---------------------------------------------------------------------------------------------------------------
banc.titre("L - Lecture de l'API et navigation")
egal("lecture de l'API par la page de l'application",
     requete("GET", "/api/dashboard", Sec_Fetch_Site="same-origin")[0], 200)
egal("adresse de l'API tapée dans la barre d'adresse", requete("GET", "/api/dashboard", Sec_Fetch_Site="none")[0], 200)
egal("lecture de l'API depuis un autre site refusée",
     requete("GET", "/api/dashboard", Sec_Fetch_Site="cross-site")[0], 403)
egal("export Excel déclenché par un autre site refusé",
     requete("GET", "/api/export-planning-excel", Sec_Fetch_Site="cross-site")[0], 403)
egal("lien vers l'application depuis un autre site : la page s'ouvre",
     requete("GET", "/", Sec_Fetch_Site="cross-site", Sec_Fetch_Mode="navigate")[0], 200)

banc.titre("E - En-têtes de sécurité")
for chemin, attendu in (("/", 200), ("/static/js/main.js", 200), ("/api/dashboard", 200)):
    statut, entetes, _ = requete("GET", chemin)
    egal(f"{chemin} : statut et en-têtes", (statut, {k.lower(): entetes.get(k.lower()) for k in securite.EN_TETES_SECURITE}),
         (attendu, {k.lower(): v for k, v in securite.EN_TETES_SECURITE.items()}))
_, entetes, _ = requete("GET", "/", host="site-piege.example")
egal("réponse de refus : mêmes en-têtes", entetes.get("x-frame-options"), "DENY")
egal("cache de l'interface toujours désactivé", requete("GET", "/")[1].get("cache-control"), "no-cache")

banc.terminer()
