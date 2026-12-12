"""
Encodeur FIT minimal pour fabriquer les fichiers d'activité des essais (faux serveur COROS), sans dépendance :
seuls les messages et champs utilisés par les essais sont connus. Format FIT : en-tête de 14 octets, messages de
définition et de données (petit-boutiste), CRC-16 final.

    encoder([(0, {"type": 4, ...}), (20, {"timestamp": ..., "heart_rate": 140}), ...]) -> bytes
"""
from __future__ import annotations

import struct

# Types de base FIT : (code, format struct, taille)
_ENUM, _U8, _U16, _U32 = (0x00, "B", 1), (0x02, "B", 1), (0x84, "H", 2), (0x86, "I", 4)

# Numéro de message -> champ -> (numéro de champ, type de base, échelle, décalage) ; d'après le profil FIT officiel
CHAMPS = {
    0: {  # file_id
        "type": (0, _ENUM, 1, 0), "manufacturer": (1, _U16, 1, 0), "product": (2, _U16, 1, 0),
        "time_created": (4, _U32, 1, 0),
    },
    20: {  # record
        "timestamp": (253, _U32, 1, 0), "heart_rate": (3, _U8, 1, 0), "distance": (5, _U32, 100, 0),
        "enhanced_speed": (73, _U32, 1000, 0), "enhanced_altitude": (78, _U32, 5, 500), "cadence": (4, _U8, 1, 0),
        "power": (7, _U16, 1, 0),
    },
    19: {  # lap
        "timestamp": (253, _U32, 1, 0), "start_time": (2, _U32, 1, 0), "total_elapsed_time": (7, _U32, 1000, 0),
        "total_timer_time": (8, _U32, 1000, 0), "total_distance": (9, _U32, 100, 0), "avg_heart_rate": (15, _U8, 1, 0),
        "max_heart_rate": (16, _U8, 1, 0), "intensity": (23, _ENUM, 1, 0), "sport": (25, _ENUM, 1, 0),
        "sub_sport": (39, _ENUM, 1, 0), "avg_power": (19, _U16, 1, 0),
    },
    101: {  # length
        "timestamp": (253, _U32, 1, 0), "start_time": (2, _U32, 1, 0), "total_elapsed_time": (3, _U32, 1000, 0),
        "total_timer_time": (4, _U32, 1000, 0), "total_strokes": (5, _U16, 1, 0), "avg_speed": (6, _U16, 1000, 0),
        "swim_stroke": (7, _ENUM, 1, 0), "length_type": (12, _ENUM, 1, 0),
    },
    18: {  # session
        "timestamp": (253, _U32, 1, 0), "start_time": (2, _U32, 1, 0), "sport": (5, _ENUM, 1, 0),
        "sub_sport": (6, _ENUM, 1, 0), "total_elapsed_time": (7, _U32, 1000, 0), "total_timer_time": (8, _U32, 1000, 0),
        "total_distance": (9, _U32, 100, 0), "avg_heart_rate": (16, _U8, 1, 0), "max_heart_rate": (17, _U8, 1, 0),
        "total_ascent": (22, _U16, 1, 0), "num_laps": (26, _U16, 1, 0), "total_calories": (11, _U16, 1, 0),
        "avg_power": (20, _U16, 1, 0), "normalized_power": (34, _U16, 1, 0),
        "training_stress_score": (35, _U16, 10, 0), "pool_length": (44, _U16, 100, 0),
        "num_active_lengths": (47, _U16, 1, 0), "avg_stroke_count": (41, _U32, 10, 0),
    },
    34: {  # activity
        "timestamp": (253, _U32, 1, 0), "total_timer_time": (0, _U32, 1000, 0), "num_sessions": (1, _U16, 1, 0),
        "local_timestamp": (5, _U32, 1, 0),
    },
}

_TABLE_CRC = [0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
              0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400]


def crc16(donnees: bytes, crc: int = 0) -> int:
    for octet in donnees:
        tmp = _TABLE_CRC[crc & 0xF]
        crc = ((crc >> 4) & 0x0FFF) ^ tmp ^ _TABLE_CRC[octet & 0xF]
        tmp = _TABLE_CRC[crc & 0xF]
        crc = ((crc >> 4) & 0x0FFF) ^ tmp ^ _TABLE_CRC[(octet >> 4) & 0xF]
    return crc


def encoder(messages: list[tuple[int, dict]]) -> bytes:
    """Fichier FIT complet à partir de (numéro de message, {nom de champ: valeur en unités du profil})."""
    corps = bytearray()
    definition_courante = None
    for numero, valeurs in messages:
        table = CHAMPS[numero]
        champs = [(nom, table[nom]) for nom in valeurs if valeurs[nom] is not None]
        cle_def = (numero, tuple(nom for nom, _ in champs))
        if cle_def != definition_courante:
            corps += struct.pack("<BBBHB", 0x40, 0, 0, numero, len(champs))  # définition, message local 0
            for _, (num_champ, (code, _fmt, taille), _e, _d) in champs:
                corps += struct.pack("<BBB", num_champ, taille, code)
            definition_courante = cle_def
        corps.append(0x00)  # données, message local 0
        for nom, (_n, (_c, fmt, _t), echelle, decalage) in champs:
            corps += struct.pack("<" + fmt, int(round((valeurs[nom] + decalage) * echelle)))
    entete = struct.pack("<BBHI4s", 14, 0x20, 2132, len(corps), b".FIT")
    entete += struct.pack("<H", crc16(entete))
    fichier = entete + bytes(corps)
    return fichier + struct.pack("<H", crc16(fichier))
