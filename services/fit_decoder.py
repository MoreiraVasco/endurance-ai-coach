"""
Lecture des fichiers FIT, le format standard des montres de sport (Garmin, COROS, Wahoo, Suunto...).

Décodeur volontairement réduit et sans dépendance : il ne garde que les messages utiles à l'application
(identité du fichier, sport, séance, tours, points enregistrés, longueurs de natation, activité, temps par zone)
et passe proprement tout le reste, champs « développeur » compris. Numéros, échelles et décalages des champs :
profil officiel du FIT SDK de Garmin (version 21).

Les horodatages sont rendus tels quels : secondes depuis l'époque FIT (31/12/1989 00:00 UTC), voir fit_vers_datetime.
"""
from __future__ import annotations

import math
import struct
from datetime import datetime, timedelta, timezone
from typing import Any

EPOQUE_FIT = datetime(1989, 12, 31, tzinfo=timezone.utc)


class FitInvalide(ValueError):
    """Contenu qui n'est pas un fichier FIT lisible (en-tête absent, fichier tronqué...)."""


# Types de base FIT, repérés par leurs 5 bits de poids faible : (format struct, taille, valeur « invalide »).
_TYPES_BASE: dict[int, tuple[str, int, int | None]] = {
    0: ("B", 1, 0xFF),                   # enum
    1: ("b", 1, 0x7F),                   # sint8
    2: ("B", 1, 0xFF),                   # uint8
    3: ("h", 2, 0x7FFF),                 # sint16
    4: ("H", 2, 0xFFFF),                 # uint16
    5: ("i", 4, 0x7FFFFFFF),             # sint32
    6: ("I", 4, 0xFFFFFFFF),             # uint32
    7: ("s", 1, None),                   # string (UTF-8 terminée par un zéro)
    8: ("f", 4, None),                   # float32 (invalide = NaN)
    9: ("d", 8, None),                   # float64 (invalide = NaN)
    10: ("B", 1, 0x00),                  # uint8z
    11: ("H", 2, 0x0000),                # uint16z
    12: ("I", 4, 0x00000000),            # uint32z
    13: ("B", 1, 0xFF),                  # byte
    14: ("q", 8, 0x7FFFFFFFFFFFFFFF),    # sint64
    15: ("Q", 8, 0xFFFFFFFFFFFFFFFF),    # uint64
    16: ("Q", 8, 0x0000000000000000),    # uint64z
}

# Champs lus, par numéro de message : numéro de champ -> (nom, échelle, décalage). Valeur = brute / échelle - décalage.
_CHAMPS: dict[int, dict[int, tuple[str, float, float]]] = {
    0: {  # file_id
        0: ("type", 1, 0), 1: ("manufacturer", 1, 0), 2: ("product", 1, 0), 4: ("time_created", 1, 0),
        8: ("product_name", 1, 0),
    },
    12: {0: ("sport", 1, 0), 1: ("sub_sport", 1, 0), 3: ("name", 1, 0)},  # sport
    18: {  # session
        253: ("timestamp", 1, 0), 2: ("start_time", 1, 0), 5: ("sport", 1, 0), 6: ("sub_sport", 1, 0),
        7: ("total_elapsed_time", 1000, 0), 8: ("total_timer_time", 1000, 0), 9: ("total_distance", 100, 0),
        11: ("total_calories", 1, 0), 14: ("avg_speed", 1000, 0), 124: ("enhanced_avg_speed", 1000, 0),
        16: ("avg_heart_rate", 1, 0), 17: ("max_heart_rate", 1, 0), 18: ("avg_cadence", 1, 0),
        92: ("avg_fractional_cadence", 128, 0), 20: ("avg_power", 1, 0), 21: ("max_power", 1, 0),
        22: ("total_ascent", 1, 0), 24: ("total_training_effect", 10, 0), 26: ("num_laps", 1, 0),
        34: ("normalized_power", 1, 0), 35: ("training_stress_score", 10, 0), 36: ("intensity_factor", 1000, 0),
        41: ("avg_stroke_count", 10, 0), 44: ("pool_length", 100, 0), 47: ("num_active_lengths", 1, 0),
        89: ("avg_vertical_oscillation", 10, 0), 91: ("avg_stance_time", 10, 0), 110: ("sport_profile_name", 1, 0),
        134: ("avg_step_length", 10, 0), 137: ("total_anaerobic_training_effect", 10, 0),
        147: ("avg_respiration_rate", 1, 0), 169: ("enhanced_avg_respiration_rate", 100, 0),
    },
    19: {  # lap
        253: ("timestamp", 1, 0), 2: ("start_time", 1, 0), 7: ("total_elapsed_time", 1000, 0),
        8: ("total_timer_time", 1000, 0), 9: ("total_distance", 100, 0), 13: ("avg_speed", 1000, 0),
        110: ("enhanced_avg_speed", 1000, 0), 15: ("avg_heart_rate", 1, 0), 16: ("max_heart_rate", 1, 0),
        17: ("avg_cadence", 1, 0), 80: ("avg_fractional_cadence", 128, 0), 19: ("avg_power", 1, 0),
        21: ("total_ascent", 1, 0), 23: ("intensity", 1, 0), 25: ("sport", 1, 0), 39: ("sub_sport", 1, 0),
        32: ("num_lengths", 1, 0), 40: ("num_active_lengths", 1, 0), 79: ("avg_stance_time", 10, 0),
    },
    20: {  # record (points enregistrés, en général chaque seconde)
        253: ("timestamp", 1, 0), 2: ("altitude", 5, 500), 78: ("enhanced_altitude", 5, 500),
        3: ("heart_rate", 1, 0), 4: ("cadence", 1, 0), 5: ("distance", 100, 0), 6: ("speed", 1000, 0),
        73: ("enhanced_speed", 1000, 0), 7: ("power", 1, 0), 39: ("vertical_oscillation", 10, 0),
        41: ("stance_time", 10, 0),
    },
    34: {  # activity
        253: ("timestamp", 1, 0), 0: ("total_timer_time", 1000, 0), 1: ("num_sessions", 1, 0),
        5: ("local_timestamp", 1, 0),
    },
    101: {  # length (longueurs de bassin)
        253: ("timestamp", 1, 0), 2: ("start_time", 1, 0), 3: ("total_elapsed_time", 1000, 0),
        4: ("total_timer_time", 1000, 0), 5: ("total_strokes", 1, 0), 6: ("avg_speed", 1000, 0),
        7: ("swim_stroke", 1, 0), 12: ("length_type", 1, 0),
    },
    216: {  # time_in_zone
        253: ("timestamp", 1, 0), 0: ("reference_mesg", 1, 0), 1: ("reference_index", 1, 0),
        2: ("time_in_hr_zone", 1000, 0), 6: ("hr_zone_high_boundary", 1, 0), 11: ("max_heart_rate", 1, 0),
    },
}
_LISTES = {12: "sports", 18: "sessions", 19: "laps", 20: "records", 101: "lengths", 216: "time_in_zone"}
CHAMP_HORODATAGE = 253


def fit_vers_datetime(secondes: float | int | None) -> datetime | None:
    """Horodatage FIT (secondes depuis le 31/12/1989 UTC) -> datetime UTC, None si absent."""
    if secondes is None:
        return None
    return EPOQUE_FIT + timedelta(seconds=float(secondes))


def _valeur_brute(brut: bytes, type_base: int, endian: str) -> Any:
    """Valeur d'un champ (liste si tableau), None pour la valeur « invalide » du type."""
    spec = _TYPES_BASE.get(type_base)
    if spec is None:
        return None
    fmt, taille_base, invalide = spec
    if fmt == "s":
        texte = brut.split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()
        return texte or None
    n = len(brut) // taille_base
    if n == 0:
        return None
    valeurs = struct.unpack(endian + fmt * n, brut[: n * taille_base])
    propres: list[Any] = []
    for v in valeurs:
        if fmt in ("f", "d"):
            propres.append(None if (math.isnan(v) or math.isinf(v)) else v)
        else:
            propres.append(None if v == invalide else v)
    if n == 1:
        return propres[0]
    return propres if any(v is not None for v in propres) else None


def _mettre_a_l_echelle(valeur: Any, echelle: float, decalage: float) -> Any:
    if valeur is None or isinstance(valeur, str) or (echelle == 1 and decalage == 0):
        return valeur
    if isinstance(valeur, list):
        return [None if v is None else v / echelle - decalage for v in valeur]
    return valeur / echelle - decalage


def _decoder_enregistrements(data: bytes, pos: int, fin: int, resultat: dict[str, Any]) -> None:
    """Décode les enregistrements d'un fichier FIT (entre l'en-tête et le CRC final)."""
    definitions: dict[int, tuple[int, str, list[tuple[int, int, int]], int]] = {}
    dernier_horodatage: int | None = None

    while pos < fin:
        entete = data[pos]
        pos += 1
        horodatage_compresse: int | None = None

        if entete & 0x80:
            # En-tête à horodatage compressé : 5 bits de décalage sur le dernier horodatage complet
            local = (entete >> 5) & 0x03
            decalage = entete & 0x1F
            if dernier_horodatage is not None:
                horodatage_compresse = (dernier_horodatage & ~0x1F) + decalage
                if decalage < (dernier_horodatage & 0x1F):
                    horodatage_compresse += 0x20
                dernier_horodatage = horodatage_compresse
        elif entete & 0x40:
            # Message de définition : décrit les champs des messages de données de ce type local
            local = entete & 0x0F
            avec_developpeur = bool(entete & 0x20)
            architecture = data[pos + 1]
            endian = ">" if architecture == 1 else "<"
            numero_global = struct.unpack_from(endian + "H", data, pos + 2)[0]
            nb_champs = data[pos + 4]
            pos += 5
            champs = []
            for _ in range(nb_champs):
                champs.append((data[pos], data[pos + 1], data[pos + 2] & 0x1F))
                pos += 3
            taille_developpeur = 0
            if avec_developpeur:
                nb_dev = data[pos]
                pos += 1
                for _ in range(nb_dev):
                    taille_developpeur += data[pos + 1]
                    pos += 3
            definitions[local] = (numero_global, endian, champs, taille_developpeur)
            continue
        else:
            local = entete & 0x0F

        definition = definitions.get(local)
        if definition is None:
            raise FitInvalide(f"Message de type local {local} sans définition : fichier FIT corrompu.")
        numero_global, endian, champs, taille_developpeur = definition
        specs = _CHAMPS.get(numero_global)
        message: dict[str, Any] = {}
        for num, taille, type_base in champs:
            brut = data[pos: pos + taille]
            if len(brut) < taille:
                raise FitInvalide("Fichier FIT tronqué : un message est incomplet.")
            pos += taille
            if num == CHAMP_HORODATAGE:
                ts = _valeur_brute(brut, type_base, endian)
                if isinstance(ts, int):
                    dernier_horodatage = ts
            if specs and num in specs:
                nom, echelle, decalage = specs[num]
                message[nom] = _mettre_a_l_echelle(_valeur_brute(brut, type_base, endian), echelle, decalage)
        pos += taille_developpeur
        if pos > fin:
            raise FitInvalide("Fichier FIT tronqué : un message dépasse la fin des données.")
        if specs is None:
            continue
        if horodatage_compresse is not None and message.get("timestamp") is None:
            message["timestamp"] = horodatage_compresse

        if numero_global == 0:
            if not resultat["file_id"]:
                resultat["file_id"] = message
        elif numero_global == 34:
            resultat["activity"] = message
        else:
            resultat[_LISTES[numero_global]].append(message)


def decoder_fit(data: bytes) -> dict[str, Any]:
    """
    Décode un fichier FIT (éventuellement plusieurs fichiers FIT chaînés) et renvoie :
    {"file_id": {...}, "activity": {...}, "sports": [...], "sessions": [...], "laps": [...], "records": [...],
     "lengths": [...], "time_in_zone": [...]}. Lève FitInvalide si le contenu n'est pas un FIT lisible.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise FitInvalide("Contenu FIT attendu sous forme d'octets.")
    data = bytes(data)
    resultat: dict[str, Any] = {"file_id": {}, "activity": {}, **{nom: [] for nom in _LISTES.values()}}
    pos = 0
    nb_fichiers = 0
    while len(data) - pos >= 12:
        taille_entete = data[pos]
        if taille_entete < 12 or data[pos + 8: pos + 12] != b".FIT":
            if nb_fichiers:
                break
            raise FitInvalide("En-tête FIT introuvable : ce contenu n'est pas un fichier FIT.")
        taille_donnees = struct.unpack_from("<I", data, pos + 4)[0]
        debut = pos + taille_entete
        fin = debut + taille_donnees
        if fin > len(data):
            raise FitInvalide("Fichier FIT tronqué : il manque une partie des données (téléchargement incomplet ?).")
        try:
            _decoder_enregistrements(data, debut, fin, resultat)
        except (IndexError, struct.error) as exc:
            raise FitInvalide(f"Fichier FIT tronqué ou corrompu ({exc}).") from exc
        nb_fichiers += 1
        pos = fin + 2  # CRC du fichier
    if not nb_fichiers:
        raise FitInvalide("Contenu trop court pour être un fichier FIT.")
    return resultat
