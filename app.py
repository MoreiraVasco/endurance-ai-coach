import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from config import NOM_APPLICATION, STATIC_DIR, VERSION
from core.database import init_db
from routers import accueil, coach, connexions, macro_plan, montre, profile, workouts


@asynccontextmanager
async def lifespan(app: FastAPI):
    # get_connection() crée au besoin le dossier de la base (chemin absolu défini dans config.py)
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


os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.include_router(profile.router)
app.include_router(workouts.router)
app.include_router(coach.router)
app.include_router(macro_plan.router)
app.include_router(montre.router)
app.include_router(connexions.router)
app.include_router(accueil.router)


@app.get("/")
def lire_interface():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))