"""
Protection de l'application contre les autres sites ouverts dans le même navigateur.

L'application n'a pas de mot de passe : elle n'écoute que sur 127.0.0.1, et le PC ou le téléphone l'ouvrent par
Tailscale (« tailscale serve », réservé aux appareils du compte). Un site piégé visité sur l'un de ces appareils
pourrait pourtant faire envoyer des requêtes par le navigateur (supprimer des séances, modifier le profil, consommer
le quota de l'IA). Trois protections, appliquées à toutes les requêtes par le middleware de app.py :

1. Nom d'hôte : seulement 127.0.0.1, localhost, ::1, une adresse Tailscale (*.ts.net) ou un nom ajouté dans
   ENDURANCE_HOTES_AUTORISES. Bloque le « DNS rebinding » (un site qui fait pointer son propre nom vers 127.0.0.1 :
   son origine et son hôte sont alors identiques et passeraient le contrôle d'origine seul).
2. Origine : une modification (POST, PUT, PATCH, DELETE) doit venir d'une page de l'application. Les programmes
   (curl, lanceur Windows, scripts) n'envoient ni Origin ni Sec-Fetch-Site : ils restent acceptés.
3. Lecture de l'API depuis un autre site refusée (Sec-Fetch-Site), et en-têtes qui interdisent d'afficher
   l'application cachée dans un autre site (clickjacking).
"""
from __future__ import annotations

from collections.abc import Mapping
from urllib.parse import urlsplit

HOTES_LOCAUX = frozenset({"127.0.0.1", "localhost", "::1"})
SUFFIXES_AUTORISES = (".ts.net",)
METHODES_SANS_EFFET = frozenset({"GET", "HEAD", "OPTIONS"})

MESSAGE_HOTE = "Requête refusée : adresse de l'application non reconnue."
MESSAGE_ORIGINE = "Requête refusée : elle ne vient pas de l'application."

EN_TETES_SECURITE = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def nom_hote(valeur: str | None) -> str | None:
    """Nom d'hôte sans le port, en minuscules (« 127.0.0.1:7255 » -> « 127.0.0.1 », « [::1]:80 » -> « ::1 »)."""
    if not valeur:
        return None
    try:
        hote = urlsplit("//" + valeur.strip()).hostname
    except ValueError:
        return None
    return hote.rstrip(".") if hote else None


def hote_autorise(entete_host: str | None, supplementaires: list[str] | tuple[str, ...] = ()) -> bool:
    """L'en-tête Host désigne-t-il l'application ? « * » dans les noms supplémentaires désactive ce contrôle."""
    if "*" in supplementaires:
        return True
    hote = nom_hote(entete_host)
    if not hote:
        return False
    return hote in HOTES_LOCAUX or hote.endswith(SUFFIXES_AUTORISES) or hote in supplementaires


def refus_origine(methode: str, en_tetes: Mapping[str, str]) -> str | None:
    """Message de refus si une modification vient d'un autre site, sinon None."""
    if methode.upper() in METHODES_SANS_EFFET:
        return None
    origine = en_tetes.get("origin")
    if origine is not None:
        if origine.strip().lower() == "null":
            return MESSAGE_ORIGINE
        try:
            netloc = urlsplit(origine.strip()).netloc.lower()
        except ValueError:
            return MESSAGE_ORIGINE
        if netloc != (en_tetes.get("host") or "").strip().lower():
            return MESSAGE_ORIGINE
        return None
    # Sans Origin : un navigateur récent indique tout de même d'où vient la requête.
    if (en_tetes.get("sec-fetch-site") or "").lower() in ("cross-site", "same-site"):
        return MESSAGE_ORIGINE
    return None


def refus_requete(methode: str, chemin: str, en_tetes: Mapping[str, str],
                  hotes_supplementaires: list[str] | tuple[str, ...] = ()) -> tuple[int, str] | None:
    """(code HTTP, message) si la requête doit être refusée, sinon None."""
    if not hote_autorise(en_tetes.get("host"), hotes_supplementaires):
        return 400, MESSAGE_HOTE
    message = refus_origine(methode, en_tetes)
    if message:
        return 403, message
    # L'API ne sert que les pages de l'application : un autre site ne peut ni la lire ni la déclencher.
    if chemin.startswith("/api/") and (en_tetes.get("sec-fetch-site") or "").lower() in ("cross-site", "same-site"):
        return 403, MESSAGE_ORIGINE
    return None
