"""
Contrôle des arguments envoyés à createScheduledWorkout / updateScheduledWorkout, d'après le schéma et les règles
relevés sur le vrai serveur COROS (tools/list du 2026-09-24, pièce jointe du ticket coroslab/COROS-MCP#7, $defs
remontés à la racine), plus la limite de 1 000 caractères de description relevée par OpenCoach.
"""
import json
import os
import re
from datetime import date, datetime, timedelta

SCHEMAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "donnees", "coros_schemas_seances.json")
INTENSITE = ("sectionIntensity", "intensityPercentStart", "intensityPercentEnd", "intensityValueStart", "intensityValueEnd")
FORMATS = (("sectionIntensity",), ("intensityPercentStart", "intensityPercentEnd"), ("intensityValueStart", "intensityValueEnd"))
_outils_cache = {}


def outils() -> dict:
    if not _outils_cache:
        d = json.load(open(SCHEMAS, encoding="utf-8"))
        _outils_cache.update({t["name"]: t for t in d["tools"]})
    return _outils_cache


def _schema(valeur, schema, racine, chemin, erreurs):
    if "$ref" in schema:
        schema = racine["$defs"][schema["$ref"].split("/")[-1]]
    t = schema.get("type")
    attendu = {"object": dict, "array": list, "string": str, "boolean": bool}
    if t == "integer":
        if not isinstance(valeur, int) or isinstance(valeur, bool):
            erreurs.append(f"{chemin} : entier attendu, reçu {valeur!r}")
            return
    elif t in attendu and (not isinstance(valeur, attendu[t]) or (t != "boolean" and isinstance(valeur, bool))):
        erreurs.append(f"{chemin} : {t} attendu, reçu {valeur!r}")
        return
    if t == "object":
        for requis in schema.get("required") or []:
            if requis not in valeur:
                erreurs.append(f"{chemin}.{requis} manquant")
        proprietes = schema.get("properties") or {}
        for cle, v in valeur.items():
            if cle in proprietes:
                _schema(v, proprietes[cle], racine, f"{chemin}.{cle}", erreurs)
            else:
                erreurs.append(f"{chemin}.{cle} : champ inconnu de COROS")
    if t == "array":
        for i, v in enumerate(valeur):
            _schema(v, schema.get("items") or {}, racine, f"{chemin}[{i}]", erreurs)


def _regles(arguments, aujourd_hui):
    erreurs = []
    brut = str(arguments.get("date") or "")
    if not re.fullmatch(r"\d{8}", brut):
        erreurs.append(f"date {brut!r} : yyyyMMdd attendu")
    else:
        try:
            jour = datetime.strptime(brut, "%Y%m%d").date()
            if not aujourd_hui <= jour <= aujourd_hui + timedelta(days=90):
                erreurs.append(f"date {brut} hors de la fenêtre aujourd'hui..J+90")
        except ValueError:
            erreurs.append(f"date {brut} invalide")
    c = arguments.get("course") or {}
    sport = c.get("sportType")
    if sport not in (1, 2, 5):
        return erreurs + [f"sportType {sport!r} non accepté (1, 2 ou 5)"]
    nom, desc = c.get("courseName") or "", c.get("courseDescription") or ""
    if not nom.strip() or len(nom) > 100:
        erreurs.append(f"courseName vide ou > 100 caractères ({len(nom)})")
    if not desc.strip() or len(desc) > 1000:
        erreurs.append(f"courseDescription vide ou > 1000 caractères ({len(desc)})")
    for interdit in ("dayNo", "intensityType"):
        if interdit in c:
            erreurs.append(f"course.{interdit} interdit")
    if c.get("strengthBodypart") is not None:
        erreurs.append("course.strengthBodypart doit rester vide")
    cibles = {1: {1, 2, 4}, 2: {1, 2, 4}, 5: {1, 3, 4}}[sport]
    intensites = {1: {1, 2, 4}, 2: {1, 4}, 5: {1, 2, 3, 4}}[sport]

    def plaine(s, chemin, dans_serie):
        if "intervalGroup" in s or "sets" in s or "repeats" in s:
            erreurs.append(f"{chemin} : groupe d'intervalles " + ("imbriqué" if dans_serie else "incomplet"))
        if s.get("sectionType") not in ((2, 3) if dans_serie else (1, 2, 3, 4)):
            erreurs.append(f"{chemin} : sectionType {s.get('sectionType')!r} interdit ici")
        tt, tv = s.get("targetType"), s.get("targetValue")
        if tt not in cibles:
            erreurs.append(f"{chemin} : targetType {tt!r} interdit pour le sport {sport}")
        elif tt in (1, 2, 3) and not (isinstance(tv, int) and tv > 0):
            erreurs.append(f"{chemin} : targetValue {tv!r} doit être un entier positif")
        elif tt == 4 and tv not in (None, 0):
            erreurs.append(f"{chemin} : targetValue interdit en mode libre")
        it = s.get("intensityType")
        if it is None:
            if any(k in s for k in INTENSITE):
                erreurs.append(f"{chemin} : intensité sans intensityType")
            return
        if it not in intensites:
            erreurs.append(f"{chemin} : intensityType {it} interdit pour le sport {sport}")
        utilises = [f for f in FORMATS if any(k in s for k in f)]
        if len(utilises) != 1 or not all(k in s for k in utilises[0]):
            erreurs.append(f"{chemin} : exactement un format d'intensité complet attendu")
            return
        if utilises[0] == FORMATS[2]:
            a, b = s["intensityValueStart"], s["intensityValueEnd"]
            bornes = {1: (30, 240), 2: (120, 1499), 4: (10, 2000)}.get(it)
            if bornes is None or not (bornes[0] <= min(a, b) and max(a, b) <= bornes[1]):
                erreurs.append(f"{chemin} : plage {a}-{b} hors bornes pour intensityType {it}")
        elif utilises[0] == FORMATS[0]:
            if it == 4 and sport != 2:
                erreurs.append(f"{chemin} : puissance en course : valeurs absolues uniquement")
        elif it == 4:
            erreurs.append(f"{chemin} : pourcentages interdits pour la puissance")

    sections = c.get("sections") or []
    if not sections:
        erreurs.append("sections vides")
    for i, s in enumerate(sections):
        if s.get("intervalGroup"):
            for cle in INTENSITE + ("intensityType", "targetType", "targetValue", "sectionType"):
                if cle in s:
                    erreurs.append(f"sections[{i}] : un groupe ne porte pas {cle}")
            r = s.get("repeats")
            if not (isinstance(r, int) and not isinstance(r, bool) and 1 <= r <= 20):
                erreurs.append(f"sections[{i}] : repeats {r!r} hors de 1..20")
            if not s.get("sets"):
                erreurs.append(f"sections[{i}] : groupe sans sections")
            for j, m in enumerate(s.get("sets") or []):
                plaine(m, f"sections[{i}].sets[{j}]", True)
        else:
            plaine(s, f"sections[{i}]", False)
    return erreurs


def controler(nom_outil, arguments, aujourd_hui=None):
    """Liste des écarts au schéma et aux règles COROS (vide si la séance serait acceptée)."""
    schema = outils()[nom_outil]["inputSchema"]
    erreurs = []
    _schema(arguments, schema, schema, "arguments", erreurs)
    if not erreurs:
        erreurs += _regles(arguments, aujourd_hui or date.today())
    return erreurs
