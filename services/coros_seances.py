"""
Envoi des séances du plan vers le calendrier COROS, par le serveur MCP officiel (outil createScheduledWorkout).

COROS ne crée que des séances de course à pied, de vélo et de trail, datées d'aujourd'hui à J+90 (fuseau du compte
COROS). Une séance COROS (« course ») porte :
- un nom (100 caractères au plus) et une description lue telle quelle par l'athlète dans l'app COROS (1 000 caractères
  au plus, limite relevée par les intégrations existantes) ;
- un sport : 1 course, 2 vélo, 5 trail ;
- des sections : échauffement, effort, récupération ou retour au calme, chacune avec une cible en distance (m), en
  durée (s) ou libre (fin au bouton tour), et une intensité facultative en valeurs absolues (FC en bpm, allure en s/km,
  puissance en W). Les répétitions forment des groupes d'intervalles non imbriqués de 20 répétitions au plus : une
  série plus longue est découpée en groupes successifs.
Référence : description et schéma de createScheduledWorkout relevés sur le serveur COROS (tools/list).

Une application ne peut ni supprimer ni déplacer une séance du calendrier COROS : une séance déjà envoyée est mise à
jour (queryScheduledWorkoutDetails puis updateScheduledWorkout), jamais créée une seconde fois. Le registre
COROS_TOKEN_DIR/seances_envoyees.json retient, pour chaque séance du plan (date, discipline, rang dans la journée),
l'identifiant COROS et l'empreinte du contenu envoyé. Si COROS n'a pas confirmé une création (réponse perdue),
l'envoi suivant cherche d'abord la séance au calendrier, par son nom, avant d'en créer une.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from core.database import get_connection
from core.repo_profils import get_profil_entrainement_actif
from core.utils import canoniser_discipline, sans_accents
from services.coros_service import (
    ClientCoros,
    CorosNonConnecte,
    ErreurCoros,
    ErreurOutilCoros,
    _ecrire_json,
    _lire_json,
    _maintenant_iso,
    texte_resultat,
)
from services.coros_activites import _cle, _dictionnaires
from services.garmin_service import calculer_date_seance
from services.garmin_seances import (
    _convertir_allure_en_ms,
    _deplier_fractionne_si_resume,
    _parser_nombre_securise,
    prefixe_seances_garmin,
)

OUTIL_CREER = "createScheduledWorkout"
OUTIL_DETAIL = "queryScheduledWorkoutDetails"
OUTIL_MODIFIER = "updateScheduledWorkout"
OUTIL_CALENDRIER = "queryTrainingSchedule"
FICHIER_REGISTRE = "seances_envoyees.json"

SPORT_COURSE, SPORT_VELO, SPORT_TRAIL = 1, 2, 5
ECHAUFFEMENT, EFFORT, RECUPERATION, RETOUR_CALME = 1, 2, 3, 4
CIBLE_DISTANCE, CIBLE_DUREE, CIBLE_LIBRE = 1, 2, 4
INTENSITE_FC, INTENSITE_ALLURE, INTENSITE_PUISSANCE = 1, 2, 4
# Bornes COROS des intensités absolues : FC en bpm, allure en s/km, puissance en W
BORNES_INTENSITE = {INTENSITE_FC: (30, 240), INTENSITE_ALLURE: (120, 1499), INTENSITE_PUISSANCE: (10, 2000)}
JOURS_MAX = 90
REPETITIONS_MAX = 20
NOM_MAX = 100
DESCRIPTION_MAX = 1000
CONSERVATION_REGISTRE_J = 30

_verrou_envoi = threading.Lock()


class SeanceNonEnvoyable(ValueError):
    """Séance que COROS ne peut pas recevoir (sport, date ou état) : rien n'est envoyé."""


@dataclass
class SeancePreparee:
    jour: date
    date_coros: str          # yyyyMMdd
    course: dict
    cle: str                 # clé du registre : date, discipline, rang dans la journée
    empreinte: str           # du contenu envoyé, pour ne pas renvoyer une séance inchangée
    remarque: str | None


# --------------------------------------------------------------------------- séance envoyable ?

def sport_coros(discipline: Any) -> int | None:
    """Sport COROS d'une discipline du plan (course 1, vélo 2, trail 5) ; None si COROS ne sait pas la créer."""
    famille = canoniser_discipline(str(discipline or ""))
    if famille == "velo":
        return SPORT_VELO
    if famille == "course":
        return SPORT_TRAIL if "trail" in sans_accents(discipline) else SPORT_COURSE
    return None


def _date_seance(seance: dict) -> date:
    brut = str(seance.get("date_iso") or "")[:10] or calculer_date_seance(str(seance.get("jour") or "Lundi"))
    try:
        return date.fromisoformat(brut)
    except ValueError as exc:
        raise SeanceNonEnvoyable(f"Date de séance illisible : « {brut} ».") from exc


def motif_non_envoyable(seance: dict, aujourd_hui: date | None = None) -> str | None:
    """Raison courte, affichée sur la carte de la séance, pour laquelle COROS ne peut pas la recevoir ; None sinon."""
    if sport_coros(seance.get("discipline")) is None:
        return "COROS : course et vélo uniquement"
    try:
        jour = _date_seance(seance)
    except SeanceNonEnvoyable:
        return "Date illisible"
    aujourd_hui = aujourd_hui or date.today()
    if jour < aujourd_hui:
        return "Date passée"
    if jour > aujourd_hui + timedelta(days=JOURS_MAX):
        return "Au-delà de 90 jours"
    return None


def _verifier_envoyable(seance: dict, aujourd_hui: date) -> tuple[int, date]:
    discipline = str(seance.get("discipline") or "")
    sport = sport_coros(discipline)
    if sport is None:
        famille = canoniser_discipline(discipline)
        if famille == "natation":
            raise SeanceNonEnvoyable(
                "COROS ne permet pas aux applications de créer des séances de natation : seules la course à pied, "
                "le vélo et le trail peuvent être envoyés."
            )
        if famille == "brick":
            raise SeanceNonEnvoyable(
                "COROS ne permet pas de créer un enchaînement : seules les séances de course à pied, de vélo ou "
                "de trail peuvent être envoyées."
            )
        raise SeanceNonEnvoyable(
            f"COROS n'accepte que des séances de course à pied, de vélo ou de trail (séance « {discipline or '?'} »)."
        )
    jour = _date_seance(seance)
    if jour < aujourd_hui:
        raise SeanceNonEnvoyable(
            f"La séance du {jour:%d/%m} est passée : COROS n'accepte que les séances d'aujourd'hui aux 90 prochains jours."
        )
    if jour > aujourd_hui + timedelta(days=JOURS_MAX):
        raise SeanceNonEnvoyable(
            f"La séance du {jour:%d/%m/%Y} est trop lointaine : COROS n'accepte que les 90 prochains jours."
        )
    return sport, jour


# --------------------------------------------------------------------------- traduction en séance COROS

def _type_section(type_etape: Any) -> int:
    t = sans_accents(type_etape)
    if "echauff" in t or "warm" in t:
        return ECHAUFFEMENT
    if "calme" in t or "cool" in t:
        return RETOUR_CALME
    if any(k in t for k in ("recup", "recov", "repos", "rest")):
        return RECUPERATION
    return EFFORT


def _cible(etape: dict) -> dict:
    """Distance prioritaire sur la durée (comme pour Garmin) ; sans l'une ni l'autre, fin au bouton tour."""
    distance = _parser_nombre_securise(etape.get("distance_m"))
    duree = _parser_nombre_securise(etape.get("duree_sec"))
    if distance is not None and distance >= 1:
        return {"targetType": CIBLE_DISTANCE, "targetValue": int(round(distance))}
    if duree is not None and duree >= 1:
        return {"targetType": CIBLE_DUREE, "targetValue": int(round(duree))}
    return {"targetType": CIBLE_LIBRE}


def _allure_s_km(valeur: Any) -> float | None:
    vitesse = _convertir_allure_en_ms(valeur)
    return 1000.0 / vitesse if vitesse else None


def _intensite(etape: dict, sport: int) -> dict:
    """Plage d'intensité COROS d'une étape (valeurs absolues), ou {} si l'étape n'en a pas ou si COROS ne la pilote pas."""
    if _type_section(etape.get("type_etape")) == RECUPERATION:
        return {}  # comme pour Garmin : pas de cible pendant les récupérations
    nature = sans_accents(etape.get("cible_type"))
    bas, haut = etape.get("cible_min"), etape.get("cible_max")
    bas = haut if bas in (None, "") else bas
    haut = bas if haut in (None, "") else haut
    if bas in (None, ""):
        return {}
    if "allure" in nature or "pace" in nature:
        if sport == SPORT_VELO:
            return {}  # COROS ne pilote pas l'allure à vélo
        type_intensite, lire = INTENSITE_ALLURE, _allure_s_km
    elif any(k in nature for k in ("fc", "cardi", "heart", "bpm")):
        type_intensite, lire = INTENSITE_FC, _parser_nombre_securise
    elif any(k in nature for k in ("puiss", "power", "watt")):
        type_intensite, lire = INTENSITE_PUISSANCE, _parser_nombre_securise
    else:
        return {}  # cadence ou aucune cible : COROS ne les pilote pas
    valeurs = [lire(bas), lire(haut)]
    if any(v is None for v in valeurs):
        return {}
    debut, fin = sorted(int(round(v)) for v in valeurs)
    mini, maxi = BORNES_INTENSITE[type_intensite]
    if debut < mini or fin > maxi:
        return {}
    return {"intensityType": type_intensite, "intensityValueStart": debut, "intensityValueEnd": fin}


def _section(etape: dict, sport: int, dans_serie: bool = False) -> dict:
    type_section = _type_section(etape.get("type_etape"))
    if dans_serie and type_section != EFFORT:
        type_section = RECUPERATION  # dans une série, COROS n'accepte qu'effort ou récupération
    return {"sectionType": type_section, **_cible(etape), **_intensite(etape, sport)}


def _sections(etapes: list, sport: int) -> list[dict]:
    sections: list[dict] = []
    for etape in etapes:
        if not isinstance(etape, dict):
            continue
        sous_etapes = [s for s in (etape.get("etapes") or etape.get("sous_etapes") or []) if isinstance(s, dict)]
        repetitions = int(_parser_nombre_securise(etape.get("repetitions") or etape.get("nb_repetitions")) or 0)
        if not sous_etapes and repetitions > 1:
            bloc = sans_accents(etape.get("type_etape")) in ("repetition", "repeat", "bloc_repetition")
            sous_etapes = [{**etape, "type_etape": "corps" if bloc else etape.get("type_etape")}]
        if sous_etapes and repetitions > 1:
            membres = [_section(s, sport, dans_serie=True) for s in sous_etapes]
            reste = repetitions
            while reste > 0:  # COROS : 20 répétitions au plus par groupe
                nombre = min(REPETITIONS_MAX, reste)
                sections.append({"intervalGroup": True, "repeats": nombre, "sets": [dict(m) for m in membres]})
                reste -= nombre
        elif sous_etapes:  # bloc d'une seule répétition : ses étapes à la suite
            sections.extend(_section(s, sport) for s in sous_etapes)
        else:
            sections.append(_section(etape, sport))
    return sections


def _section_par_defaut(seance: dict, sport: int) -> dict:
    """Séance sans étapes : un seul bloc d'effort sur la durée (ou à défaut la distance) prévue."""
    duree_min = _parser_nombre_securise(seance.get("duree_min"))
    distance_km = _parser_nombre_securise(seance.get("distance_km"))
    etape = {"type_etape": "corps", "duree_sec": duree_min * 60 if duree_min else None,
             "distance_m": None if duree_min else (distance_km * 1000 if distance_km else None)}
    return _section(etape, sport)


def _utilise_duree(sections: list[dict]) -> bool:
    return any(m.get("targetType") == CIBLE_DUREE for s in sections for m in (s.get("sets") or [s]))


def _tronquer(texte: str, limite: int) -> str:
    if len(texte) <= limite:
        return texte
    coupe = texte[: limite - 1]
    espace = coupe.rfind(" ")
    if espace > limite * 0.8:
        coupe = coupe[:espace]
    return coupe.rstrip(" ,;:-") + "…"


def _nom(seance: dict, prefixe: str) -> str:
    discipline = " ".join(str(seance.get("discipline") or "Séance").split())
    volume = " ".join(str(seance.get("volume") or "").split())
    return _tronquer(f"{prefixe} - {discipline}" + (f" ({volume})" if volume else ""), NOM_MAX)


def _precisions_etapes(etapes: list) -> list[str]:
    """Consignes propres à chaque étape : les sections COROS n'ont pas de texte, elles vont dans la description."""
    vues: list[str] = []
    for etape in etapes:
        if not isinstance(etape, dict):
            continue
        for e in [etape] + [s for s in (etape.get("etapes") or etape.get("sous_etapes") or []) if isinstance(s, dict)]:
            texte = " ".join(str(e.get("description") or e.get("consigne") or "").split())[:120]
            if texte and texte not in vues:
                vues.append(texte)
    return vues


def _description(seance: dict, etapes: list, remarque: str | None) -> str:
    morceaux = [remarque] if remarque else []
    consignes = " ".join(str(seance.get("consignes") or "").split())
    if consignes:
        morceaux.append(consignes)
    reperes = [" ".join(str(seance.get(c) or "").split()) for c in ("intensite", "cible_cardio_allure")]
    if any(reperes):
        morceaux.append("Repères : " + " | ".join(r for r in reperes if r))
    precisions = _precisions_etapes(etapes)
    if precisions:
        morceaux.append("Étapes : " + " ; ".join(precisions))
    return _tronquer("\n".join(morceaux) or "Séance préparée par Endurance AI Coach.", DESCRIPTION_MAX)


def _prefixe_nom() -> str:
    try:
        with get_connection() as conn:
            return prefixe_seances_garmin(get_profil_entrainement_actif(conn))
    except Exception as exc:
        print(f"[COROS] Profil actif illisible pour nommer la séance ({exc}) : préfixe « Coach IA ».", flush=True)
        return "Coach IA"


def _empreinte(date_coros: str, course: dict) -> str:
    brut = json.dumps({"date": date_coros, "course": course}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()[:20]


def preparer_seance(
    seance: dict,
    disciplines_avant: list[str] | None = None,
    prefixe: str | None = None,
    aujourd_hui: date | None = None,
) -> SeancePreparee:
    """
    Traduit une séance du plan en séance COROS, sans appel réseau ; lève SeanceNonEnvoyable si COROS ne peut pas
    la recevoir. `disciplines_avant` : disciplines des séances placées avant elle le même jour (rang dans la journée).
    """
    sport, jour = _verifier_envoyable(seance, aujourd_hui or date.today())
    etapes = _deplier_fractionne_si_resume(
        list(seance.get("etapes_garmin") or []), str(seance.get("consignes") or ""), False
    )
    sections = _sections(etapes, sport) or [_section_par_defaut(seance, sport)]
    remarque = None
    if sport == SPORT_TRAIL and _utilise_duree(sections):
        sport = SPORT_COURSE
        remarque = ("Envoyée en course à pied, car COROS n'accepte pas d'étapes en durée pour le trail : "
                    "lance-la en mode Trail Run sur la montre.")
    course = {
        "courseName": _nom(seance, prefixe if prefixe is not None else _prefixe_nom()),
        "courseDescription": _description(seance, etapes, remarque),
        "sportType": sport,
        "sections": sections,
    }
    date_coros = jour.strftime("%Y%m%d")
    famille = canoniser_discipline(str(seance.get("discipline") or ""))
    rang = sum(1 for d in disciplines_avant or [] if canoniser_discipline(str(d or "")) == famille)
    return SeancePreparee(
        jour=jour,
        date_coros=date_coros,
        course=course,
        cle=f"{jour.isoformat()}|{famille}|{rang}",
        empreinte=_empreinte(date_coros, course),
        remarque=remarque,
    )


# --------------------------------------------------------------------------- lecture des réponses COROS

def _contenus(resultat: dict) -> list[Any]:
    """Données d'une réponse : structuredContent, puis chaque bloc texte lu en JSON (en entier, ou entre accolades)."""
    trouves: list[Any] = []
    structure = resultat.get("structuredContent")
    if isinstance(structure, (dict, list)) and structure:
        trouves.append(structure)
    for bloc in resultat.get("content") or []:
        if not isinstance(bloc, dict) or bloc.get("type") != "text":
            continue
        texte = str(bloc.get("text") or "")
        try:
            trouves.append(json.loads(texte))
            continue
        except ValueError:
            pass
        debut, fin = texte.find("{"), texte.rfind("}")
        if 0 <= debut < fin:
            try:
                trouves.append(json.loads(texte[debut: fin + 1]))
            except ValueError:
                pass
    return trouves


def _seances_lues(resultat: dict) -> list[tuple[str, str]]:
    """(identifiant au calendrier, nom) de chaque séance présente dans une réponse COROS."""
    paires: list[tuple[str, str]] = []
    for contenu in _contenus(resultat):
        for d in _dictionnaires(contenu):
            ident = _cle(d, "idInPlan")
            if ident is None or isinstance(ident, (dict, list, bool)):
                continue
            nom = _cle(d, "courseName", "workoutName", "name", "title")
            if nom is None and isinstance(d.get("course"), dict):
                nom = _cle(d["course"], "courseName", "name")
            paires.append((str(ident), " ".join(str(nom or "").split())))
    return paires


_RE_ID_DANS_PLAN = re.compile(r"idInPlan\W{0,4}([A-Za-z0-9_-]+)", re.I)
_RE_MODIFIABLE = re.compile(r"editable\W{0,4}(true|false|yes|no)\b", re.I)


def _id_dans_plan(resultat: dict, nom: str) -> str | None:
    """Identifiant de la séance envoyée : celle qui porte son nom si la réponse en liste plusieurs, sinon la première."""
    paires = _seances_lues(resultat)
    for ident, nom_lu in paires:
        if nom_lu == nom:
            return ident
    if paires:
        return paires[0][0]
    trouve = _RE_ID_DANS_PLAN.search(texte_resultat(resultat))
    return trouve.group(1) if trouve else None


def _autres_seances(resultat: dict, nom: str, ident: str | None) -> list[str]:
    noms: list[str] = []
    for ident_lu, nom_lu in _seances_lues(resultat):
        if ident_lu != ident and nom_lu and nom_lu != nom and nom_lu not in noms:
            noms.append(nom_lu)
    return noms[:5]


def _modifiable(resultat: dict) -> bool | None:
    for contenu in _contenus(resultat):
        for d in _dictionnaires(contenu):
            valeur = _cle(d, "editable", "isEditable")
            if isinstance(valeur, bool):
                return valeur
    trouve = _RE_MODIFIABLE.search(texte_resultat(resultat))
    return trouve.group(1).lower() in ("true", "yes") if trouve else None


def _message_outil(exc: ErreurOutilCoros) -> str:
    """Message de COROS sans le nom technique de l'outil."""
    return str(exc).split(" : ", 1)[-1]


# --------------------------------------------------------------------------- registre local et envoi

def _lire_registre() -> dict[str, dict]:
    seances = (_lire_json(FICHIER_REGISTRE) or {}).get("seances")
    return seances if isinstance(seances, dict) else {}


def _ecrire_registre(seances: dict[str, dict]) -> None:
    limite = (date.today() - timedelta(days=CONSERVATION_REGISTRE_J)).isoformat()
    _ecrire_json(FICHIER_REGISTRE, {
        "maj_le": _maintenant_iso(),
        "seances": {cle: e for cle, e in seances.items() if cle[:10] >= limite},
    })


def _seance_deja_envoyee(client: ClientCoros, date_coros: str, ident: str) -> bool | None:
    """
    État au calendrier COROS d'une séance déjà envoyée : None si COROS ne la trouve plus (supprimée dans l'app
    COROS), sinon si elle est modifiable (False une fois réalisée ; True aussi quand la réponse ne le dit pas).
    """
    try:
        resultat = client.outil(OUTIL_DETAIL, {"date": date_coros, "idInPlan": ident})
    except ErreurOutilCoros as exc:
        print(f"[COROS] Séance du {date_coros} absente du calendrier ({exc}) : elle sera recréée.", flush=True)
        return None
    return _modifiable(resultat) is not False


def _chercher_au_calendrier(client: ClientCoros, date_coros: str, nom: str) -> str | None:
    """Identifiant d'une séance du même nom au calendrier COROS ce jour-là (création restée sans confirmation)."""
    try:
        resultat = client.outil(OUTIL_CALENDRIER, {"startDate": date_coros, "endDate": date_coros})
    except CorosNonConnecte:
        raise
    except ErreurCoros as exc:
        print(f"[COROS] Lecture du calendrier du {date_coros} impossible ({exc}).", flush=True)
        return None
    return next((ident for ident, nom_lu in _seances_lues(resultat) if nom_lu == nom), None)


def _reponse(prep: SeancePreparee, action: str, autres: list[str] | None = None) -> dict:
    return {
        "status": "ok",
        "action": action,
        "date_planifiee": prep.jour.isoformat(),
        "nom_workout": prep.course["courseName"],
        "remarque": prep.remarque,
        "autres_seances": autres or [],
    }


def envoyer_seance(seance: dict, disciplines_avant: list[str] | None = None) -> dict:
    """
    Place une séance du plan dans le calendrier COROS : création, ou mise à jour si elle y est déjà (jamais de
    doublon). Renvoie l'action faite (« creee », « mise_a_jour » ou « inchangee »), la date et le nom de la séance.
    """
    prep = preparer_seance(seance, disciplines_avant)
    nom = prep.course["courseName"]
    with _verrou_envoi, ClientCoros() as client:
        registre = _lire_registre()
        entree = registre.get(prep.cle) or {}
        ident = None
        if entree.get("id_in_plan"):
            modifiable = _seance_deja_envoyee(client, prep.date_coros, str(entree["id_in_plan"]))
            if modifiable is False:
                raise SeanceNonEnvoyable(
                    f"La séance du {prep.jour:%d/%m} est déjà dans ton calendrier COROS mais n'y est plus modifiable "
                    "(déjà réalisée ?) : change-la dans l'app COROS."
                )
            if modifiable and entree.get("empreinte") == prep.empreinte:
                return _reponse(prep, "inchangee")
            if modifiable:
                ident = str(entree["id_in_plan"])
        elif entree:
            # Envoi précédent sans confirmation de COROS : la séance est peut-être déjà au calendrier
            ident = _chercher_au_calendrier(client, prep.date_coros, str(entree.get("nom") or nom))

        if ident:
            try:
                resultat = client.outil(OUTIL_MODIFIER, {"date": prep.date_coros, "idInPlan": ident, "course": prep.course})
            except ErreurOutilCoros as exc:
                raise ErreurCoros(f"COROS a refusé la mise à jour de la séance : {_message_outil(exc)}") from exc
            ident = _id_dans_plan(resultat, nom) or ident
            action, autres = "mise_a_jour", []
        else:
            # Intention notée avant l'appel : si la réponse se perd, l'envoi suivant cherchera la séance au calendrier
            registre[prep.cle] = {"date": prep.date_coros, "nom": nom, "id_in_plan": None, "empreinte": None,
                                  "etat": "en_cours", "envoyee_le": _maintenant_iso()}
            _ecrire_registre(registre)
            try:
                resultat = client.outil(OUTIL_CREER, {"date": prep.date_coros, "course": prep.course})
            except (ErreurOutilCoros, CorosNonConnecte) as exc:
                registre.pop(prep.cle, None)  # refus explicite : rien n'a été créé
                _ecrire_registre(registre)
                if isinstance(exc, ErreurOutilCoros):
                    raise ErreurCoros(f"COROS a refusé la séance : {_message_outil(exc)}") from exc
                raise
            except ErreurCoros as exc:
                raise ErreurCoros(
                    f"{exc} COROS n'a pas confirmé l'envoi : vérifie ton calendrier dans l'app COROS. Renvoyer la "
                    "séance la mettra à jour si elle y est déjà, sans la doubler."
                ) from exc
            ident = _id_dans_plan(resultat, nom)
            action, autres = "creee", _autres_seances(resultat, nom, ident)

        registre[prep.cle] = {
            "date": prep.date_coros,
            "nom": nom,
            "id_in_plan": ident,
            "empreinte": prep.empreinte if ident else None,
            "etat": "envoyee" if ident else "non_confirmee",
            "envoyee_le": _maintenant_iso(),
        }
        _ecrire_registre(registre)
    return _reponse(prep, action, autres)
