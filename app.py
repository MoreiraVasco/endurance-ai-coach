import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from config import HOTES_AUTORISES, NOM_APPLICATION, STATIC_DIR, VERSION
from core import securite
from core.database import adopter_nom_actuel_base, init_db
from routers import accueil, coach, connexions, macro_plan, mise_a_jour, montre, profile, progression, workouts


@asynccontextmanager
async def lifespan(app: FastAPI):
    # get_connection() crée au besoin le dossier de la base (chemin absolu défini dans config.py)
    adopter_nom_actuel_base()
    init_db()
    yield


app = FastAPI(title=NOM_APPLICATION, version=VERSION, lifespan=lifespan)


@app.middleware("http")
async def desactiver_cache_interface(request: Request, call_next):
    """
    L'interface (HTML + modules JS) est revalidée à chaque chargement : une mise à jour est prise
    en compte sans suffixe « ?v= » sur les imports (ce suffixe créait deux instances d'un même module).
    """
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.middleware("http")
async def securiser_requetes(request: Request, call_next):
    """
    Déclaré en dernier, donc exécuté en premier : refuse un nom d'hôte inconnu (DNS rebinding) et toute requête
    envoyée par un autre site ouvert dans le navigateur, puis ajoute les en-têtes de sécurité (voir core/securite.py).
    """
    refus = securite.refus_requete(request.method, request.url.path, request.headers, HOTES_AUTORISES)
    if refus:
        response = JSONResponse({"detail": refus[1]}, status_code=refus[0])
    else:
        response = await call_next(request)
    for nom, valeur in securite.EN_TETES_SECURITE.items():
        response.headers.setdefault(nom, valeur)
    return response


os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.include_router(profile.router)
app.include_router(workouts.router)
app.include_router(coach.router)
app.include_router(macro_plan.router)
app.include_router(montre.router)
app.include_router(connexions.router)
app.include_router(accueil.router)
app.include_router(mise_a_jour.router)
app.include_router(progression.router)


@app.get("/")
def lire_interface():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))