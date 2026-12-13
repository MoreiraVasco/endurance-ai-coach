"""
Secrets saisis depuis le site (clés des IA du coach, e-mail du compte Garmin), enregistrés sur ce PC dans CONNEXIONS_DIR
(dossier ignoré par Git).

Sous Windows, chaque valeur est chiffrée avec le compte Windows de l'utilisateur (DPAPI) : copié sur un autre PC ou
lu depuis un autre compte, le fichier est inutilisable. Ailleurs, le fichier n'est lisible que par son propriétaire
(droits 600), comme un fichier .env. Une valeur devenue illisible (profil Windows changé, fichier abîmé) est traitée
comme absente : il suffit de la saisir à nouveau.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

import config

FICHIER = "secrets.json"
_verrou = threading.Lock()


# --------------------------------------------------------------------------- chiffrement Windows (DPAPI)
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.POINTER(_Blob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_Blob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_Blob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p
    _SANS_FENETRE = 0x01  # CRYPTPROTECT_UI_FORBIDDEN : jamais de boîte de dialogue Windows

    def _dpapi(proteger: bool, donnees: bytes) -> bytes:
        tampon = ctypes.create_string_buffer(donnees, len(donnees))
        entree = _Blob(len(donnees), ctypes.cast(tampon, ctypes.POINTER(ctypes.c_char)))
        sortie = _Blob()
        if proteger:
            ok = _crypt32.CryptProtectData(ctypes.byref(entree), "endurance_coach", None, None, None, _SANS_FENETRE,
                                           ctypes.byref(sortie))
        else:
            ok = _crypt32.CryptUnprotectData(ctypes.byref(entree), None, None, None, None, _SANS_FENETRE,
                                             ctypes.byref(sortie))
        if not ok:
            raise OSError(ctypes.get_last_error(), "Chiffrement Windows (DPAPI) impossible")
        try:
            return ctypes.string_at(sortie.pbData, sortie.cbData)
        finally:
            _kernel32.LocalFree(ctypes.cast(sortie.pbData, ctypes.c_void_p))
else:
    _dpapi = None


def _chiffrer(texte: str) -> tuple[str, str]:
    if _dpapi is not None:
        try:
            return "dpapi", base64.b64encode(_dpapi(True, texte.encode("utf-8"))).decode("ascii")
        except OSError as exc:
            print(f"[Secrets] Chiffrement Windows indisponible ({exc}) : valeur protégée par les droits du fichier.", flush=True)
    return "aucune", texte


def _dechiffrer(protection: str | None, valeur: str | None) -> str | None:
    if not isinstance(valeur, str) or not valeur:
        return None
    if protection == "dpapi":
        if _dpapi is None:
            return None
        return _dpapi(False, base64.b64decode(valeur)).decode("utf-8")
    return valeur if protection == "aucune" else None


# --------------------------------------------------------------------------- fichier local
def _chemin() -> Path:
    return Path(config.CONNEXIONS_DIR) / FICHIER


def _lire_tout() -> dict:
    try:
        contenu = json.loads(_chemin().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return contenu if isinstance(contenu, dict) else {}


def _ecrire_tout(contenu: dict) -> None:
    dossier = _chemin().parent
    dossier.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(dossier, 0o700)
    except OSError:
        pass
    temporaire = dossier / (FICHIER + ".tmp")
    temporaire.write_text(json.dumps(contenu, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(temporaire, 0o600)
    except OSError:
        pass
    os.replace(temporaire, _chemin())


def lire(nom: str) -> str | None:
    """Valeur en clair d'un secret, None s'il est absent ou illisible sur ce compte."""
    entree = _lire_tout().get(nom)
    if not isinstance(entree, dict):
        return None
    try:
        return _dechiffrer(entree.get("protection"), entree.get("valeur"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def date_enregistrement(nom: str) -> str | None:
    entree = _lire_tout().get(nom)
    return entree.get("enregistre_le") if isinstance(entree, dict) else None


def enregistrer(nom: str, valeur: str) -> None:
    with _verrou:
        contenu = _lire_tout()
        protection, donnee = _chiffrer(valeur)
        contenu[nom] = {
            "protection": protection,
            "valeur": donnee,
            "enregistre_le": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        _ecrire_tout(contenu)


def effacer(nom: str) -> None:
    with _verrou:
        contenu = _lire_tout()
        if contenu.pop(nom, None) is not None:
            _ecrire_tout(contenu)
