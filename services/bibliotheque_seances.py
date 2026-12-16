"""
Bibliothèque de séances du coach : types de séances par sport et par qualité travaillée, chacun avec plusieurs niveaux
de difficulté progressifs. L'IA choisit le thème de chaque bloc (services/strategie_blocs.py) parmi ces types ;
l'application écrit la séance elle-même (séries, récupérations, allures, watts, étapes de montre) avec les seuils de
l'athlète, pour que deux semaines d'un même bloc se suivent vraiment.

Une séance « dure » porte dans son libellé d'intensité un mot reconnu par les contrôles de charge (seuil, VMA, PMA, Z4,
Z5, sprint, sweet spot : services/garde_fous_charge.py) ; les autres (tempo, force, technique...) ne comptent pas.
"""
import re
from typing import Any

from core.database import sec_to_pace
from core.formats_epreuve import est_triathlon_longue_distance, est_triathlon_mi_distance
from core.utils import parse_int_tolerant, sans_accents
from services.objectifs_intermediaires import _chrono_objectif_min, _distance_objectif_km

SPORTS = {"course": "Course à pied", "velo": "Vélo", "natation": "Natation"}
QUALITES = {
    "vitesse": "Vitesse",
    "vma": "VMA",
    "pma": "PMA",
    "force": "Force",
    "technique": "Technique",
    "seuil": "Seuil",
    "endurance": "Endurance et tenue dans la durée",
    "allure": "Allure de course",
}
# Phases d'un bloc : base, dev (développement), spe (spécifique), pic, aff (affûtage et course)
PHASES_QUALITE = {
    "vitesse": {"base", "dev"},
    "force": {"base", "dev"},
    "technique": {"base", "dev", "spe"},
    "vma": {"base", "dev"},
    "pma": {"base", "dev"},
    "seuil": {"base", "dev", "spe"},
    "endurance": {"base", "dev", "spe", "pic"},
    "allure": {"dev", "spe", "pic", "aff"},
}
# Qualités qui se travaillent bien dans le même bloc : les deux types de séances d'un bloc restent dans la même famille
QUALITES_VOISINES = {
    "vitesse": {"force", "vma", "technique"},
    "force": {"vitesse", "vma", "seuil", "technique", "endurance"},
    "technique": {"vitesse", "force", "endurance"},
    "vma": {"vitesse", "force", "seuil"},
    "pma": {"force", "seuil"},
    "seuil": {"vma", "pma", "force", "endurance", "allure", "vitesse"},
    "endurance": {"seuil", "allure", "force", "technique"},
    "allure": {"seuil", "endurance"},
}

# Cibles d'intensité. Course : multiples de l'allure seuil (en s/km) ; vélo : parts de la FTP ; natation : écart à la
# CSS (en s/100 m). Dernier élément : effort ressenti sur 10, utile sans capteur de puissance.
_CIBLES: dict[str, dict[str, tuple[float, float, int]]] = {
    "course": {
        "vitesse": (0.80, 0.87, 9), "vma_courte": (0.86, 0.91, 9), "vma_longue": (0.90, 0.95, 9),
        "seuil": (0.98, 1.02, 8), "seuil_long": (1.00, 1.04, 7), "tempo": (1.06, 1.14, 6), "z2": (1.15, 1.28, 4),
    },
    "velo": {
        "pma_courte": (1.15, 1.25, 9), "pma_longue": (1.06, 1.15, 9), "seuil": (0.95, 1.02, 8), "sous": (0.88, 0.92, 7),
        "sur": (1.03, 1.08, 9), "sweet_spot": (0.88, 0.93, 7), "force": (0.76, 0.88, 7), "tempo": (0.76, 0.87, 6),
        "z2": (0.60, 0.75, 4),
    },
    "natation": {
        "vitesse": (-9, -4, 9), "css": (-1, 1, 8), "endurance": (6, 11, 5), "force": (3, 8, 6), "z2": (6, 12, 4),
    },
}
_CIBLES_LIBRES = {  # efforts sans allure ni puissance fiables : au ressenti
    "sprint_cote": "sprint relâché en côte, ressenti 9/10",
    "cote": "effort de 5 km en côte, ressenti 9/10",
    "max": "à fond mais régulier",
    "educatif": "éducatif propre, sans vitesse",
    "acceleration": "accélération progressive et relâchée",
    "velocite": "cadence 100-110 tr/min, Z2",
}


def _s(n: int, unite: str, valeur: float, cible: str, recup: int, series: int = 1, recup_serie: int = 0) -> dict:
    """`series` x (n x effort, `recup` secondes entre les répétitions), `recup_serie` secondes entre les séries."""
    return {"n": n, "efforts": [(unite, valeur, cible)], "recup": recup, "series": series, "recup_serie": recup_serie}


def _type(sport, qualite, nom, but, intensite, niveaux, dur=False, sortie_longue=False, entretien=False, conseil=""):
    return {"sport": sport, "qualite": qualite, "nom": nom, "but": but, "intensite": intensite, "niveaux": niveaux,
            "dur": dur, "sortie_longue": sortie_longue, "entretien": entretien, "conseil": conseil}


TYPES_SEANCES: dict[str, dict[str, Any]] = {
    # ------------------------------------------------------------------------------------------- course à pied
    "course_cotes_courtes": _type(
        "course", "force", "Côtes courtes", "puissance du pied et foulée, sans fatigue longue", "Sprints en côte (Z5)",
        [[_s(8, "s", 20, "sprint_cote", 100)], [_s(10, "s", 20, "sprint_cote", 100)],
         [_s(12, "s", 20, "sprint_cote", 100)], [_s(10, "s", 30, "sprint_cote", 120)]],
        dur=True, conseil="Côte de 6 à 8 %, récupération en descendant au pas ou en trottinant.",
    ),
    "course_cotes_longues": _type(
        "course", "force", "Côtes longues", "force et VMA ensemble, avec moins d'impacts que sur le plat",
        "VMA en côte (Z5)",
        [[_s(6, "s", 60, "cote", 120)], [_s(8, "s", 60, "cote", 120)], [_s(6, "s", 90, "cote", 150)],
         [_s(8, "s", 90, "cote", 150)]],
        dur=True, conseil="Côte de 4 à 6 %, récupération en descente trottinée.",
    ),
    "course_vitesse": _type(
        "course", "vitesse", "Vitesse en 200 m", "économie de course et aisance à allure rapide", "Vitesse, sprint long (Z5)",
        [[_s(8, "m", 200, "vitesse", 75)], [_s(10, "m", 200, "vitesse", 75)], [_s(12, "m", 200, "vitesse", 75)],
         [_s(8, "m", 200, "vitesse", 60, 2, 240)]],
        dur=True, conseil="Vite mais relâché : arrête la série si la foulée se dégrade.",
    ),
    "course_vma_courte": _type(
        "course", "vma", "VMA courte", "consommation maximale d'oxygène par fractions courtes", "VMA courte (Z5)",
        [[_s(8, "s", 30, "vma_courte", 30, 2, 180)], [_s(10, "s", 30, "vma_courte", 30, 2, 180)],
         [_s(8, "s", 45, "vma_courte", 30, 2, 180)], [_s(12, "m", 400, "vma_courte", 60)]],
        dur=True, conseil="Récupération en trottinant, jamais arrêté.",
    ),
    "course_vma_longue": _type(
        "course", "vma", "VMA longue", "tenir longtemps une allure proche de la VMA", "VMA longue (Z5)",
        [[_s(5, "s", 180, "vma_longue", 120)], [_s(6, "s", 180, "vma_longue", 120)], [_s(5, "m", 1000, "vma_longue", 150)],
         [_s(6, "m", 1000, "vma_longue", 150)]],
        dur=True, conseil="La dernière répétition doit être aussi rapide que la première.",
    ),
    "course_seuil_1000": _type(
        "course", "seuil", "Seuil en 1 000 m", "accumuler du temps au seuil avec de petites pauses", "Seuil (Z4)",
        [[_s(5, "m", 1000, "seuil", 60)], [_s(6, "m", 1000, "seuil", 60)], [_s(8, "m", 1000, "seuil", 60)],
         [_s(6, "m", 1500, "seuil", 75)]],
        dur=True, conseil="Respiration forte mais contrôlée : ce n'est pas de la VMA.",
    ),
    "course_seuil_long": _type(
        "course", "seuil", "Seuil en blocs longs", "repousser le moment où l'allure devient dure à tenir", "Seuil (Z4)",
        [[_s(3, "s", 480, "seuil", 120)], [_s(3, "s", 600, "seuil", 120)], [_s(2, "s", 900, "seuil_long", 180)],
         [_s(2, "s", 1200, "seuil_long", 180)]],
        dur=True, conseil="Pars dans le bas de la fourchette et finis dans le haut.",
    ),
    "course_tempo": _type(
        "course", "endurance", "Tempo", "soutenir une allure modérée sans s'épuiser", "Tempo (Z3)",
        [[_s(2, "s", 720, "tempo", 180)], [_s(2, "s", 900, "tempo", 180)], [_s(3, "s", 720, "tempo", 120)],
         [_s(2, "s", 1200, "tempo", 180)]],
        entretien=True, conseil="Tu dois encore pouvoir dire des phrases courtes.",
    ),
    "course_lignes_droites": _type(
        "course", "vitesse", "Footing + lignes droites", "garder une foulée vive sans fatigue",
        "Z2 + lignes droites",
        [[_s(6, "s", 20, "acceleration", 60)], [_s(8, "s", 20, "acceleration", 60)], [_s(10, "s", 20, "acceleration", 60)],
         [_s(8, "s", 30, "acceleration", 60)]],
        entretien=True, conseil="Les lignes droites se placent à la fin du footing.",
    ),
    "course_longue_progressive": _type(
        "course", "endurance", "Sortie longue progressive", "tenir l'allure quand la fatigue arrive",
        "Sortie longue Z2, fin en Z3",
        [[_s(1, "s", 900, "tempo", 0)], [_s(1, "s", 1200, "tempo", 0)], [_s(2, "s", 900, "tempo", 180)],
         [_s(1, "s", 2400, "tempo", 0)]],
        sortie_longue=True, conseil="Début vraiment facile, sinon la fin ne travaille pas ce qu'on cherche.",
    ),
    "course_longue_allure": _type(
        "course", "allure", "Sortie longue à allure course", "ancrer l'allure de la course sur des jambes fatiguées",
        "Sortie longue Z2 + allure course",
        [[_s(2, "s", 900, "allure", 300)], [_s(3, "s", 900, "allure", 300)], [_s(3, "s", 1200, "allure", 300)],
         [_s(3, "s", 1500, "allure", 300)]],
        sortie_longue=True, conseil="Teste aussi la nutrition prévue le jour de la course.",
    ),
    "course_allure": _type(
        "course", "allure", "Allure course", "rendre l'allure de la course automatique", "Allure course",
        [[_s(5, "s", 300, "allure", 90)], [_s(4, "s", 480, "allure", 120)], [_s(3, "s", 720, "allure", 120)],
         [_s(3, "s", 900, "allure", 120)]],
        dur=True, conseil="Cherche la régularité : pas plus vite que l'allure prévue.",
    ),
    "course_test": _type(
        "course", "test", "Test de 20 min en course", "mesurer l'allure au seuil", "Test au seuil (Z4)",
        [[_s(1, "s", 1200, "max", 0)]], dur=True,
        conseil="Allure seuil = allure moyenne du test + 5 %. Reporte-la dans « Seuils & Zones » (automatique si « Auto » est coché).",
    ),
    # ---------------------------------------------------------------------------------------------------- vélo
    "velo_pma_courte": _type(
        "velo", "pma", "PMA courte", "puissance maximale aérobie par fractions courtes", "PMA courte (Z5)",
        [[_s(8, "s", 30, "pma_courte", 30, 2, 300)], [_s(10, "s", 30, "pma_courte", 30, 2, 300)],
         [_s(10, "s", 40, "pma_courte", 20, 2, 300)], [_s(10, "s", 40, "pma_courte", 20, 3, 300)]],
        dur=True, conseil="Récupération en pédalant souple.",
    ),
    "velo_pma_longue": _type(
        "velo", "pma", "PMA longue", "tenir plusieurs minutes au-dessus du seuil", "PMA longue (Z5)",
        [[_s(5, "s", 180, "pma_longue", 180)], [_s(6, "s", 180, "pma_longue", 180)], [_s(5, "s", 240, "pma_longue", 240)],
         [_s(5, "s", 300, "pma_longue", 300)]],
        dur=True, conseil="Démarre dans le bas de la fourchette pour finir toutes les répétitions.",
    ),
    "velo_seuil": _type(
        "velo", "seuil", "Seuil vélo", "relever la puissance tenable une heure", "Seuil (Z4)",
        [[_s(3, "s", 480, "seuil", 240)], [_s(3, "s", 600, "seuil", 240)], [_s(3, "s", 720, "seuil", 300)],
         [_s(2, "s", 1200, "seuil", 480)]],
        dur=True, conseil="En position aéro si possible.",
    ),
    "velo_seuil_alterne": _type(
        "velo", "seuil", "Seuil alterné", "encaisser les relances et récupérer en roulant", "Seuil alterné (Z4)",
        [[{"n": k, "efforts": [("s", 120, "sous"), ("s", 60, "sur")], "recup": 0, "series": 3, "recup_serie": 300}]
         for k in (3, 4, 5, 6)],
        dur=True, conseil="Reste assis et garde la même cadence sur les minutes hautes.",
    ),
    "velo_sweet_spot": _type(
        "velo", "seuil", "Sweet spot", "beaucoup de travail utile pour une fatigue modérée", "Sweet spot",
        [[_s(3, "s", 720, "sweet_spot", 240)], [_s(3, "s", 900, "sweet_spot", 240)], [_s(2, "s", 1500, "sweet_spot", 300)],
         [_s(3, "s", 1200, "sweet_spot", 300)]],
        dur=True, conseil="Juste sous le seuil : l'effort est soutenu, jamais explosif.",
    ),
    "velo_force": _type(
        "velo", "force", "Force basse cadence", "force sur les pédales et gainage", "Force basse cadence (Z3)",
        [[_s(5, "s", 300, "force", 180)], [_s(6, "s", 300, "force", 180)], [_s(5, "s", 480, "force", 240)],
         [_s(4, "s", 600, "force", 240)]],
        entretien=True, conseil="50 à 60 tr/min, bassin stable. Arrête en cas de gêne au genou.",
    ),
    "velo_velocite": _type(
        "velo", "technique", "Vélocité", "coup de pédale rond et souple", "Z2 + vélocité",
        [[_s(6, "s", 120, "velocite", 120)], [_s(8, "s", 120, "velocite", 120)], [_s(6, "s", 180, "velocite", 120)],
         [_s(6, "s", 240, "velocite", 120)]],
        entretien=True, conseil="Sans rebondir sur la selle.",
    ),
    "velo_tempo": _type(
        "velo", "endurance", "Tempo vélo", "rouler soutenu sans entamer la récupération", "Tempo (Z3)",
        [[_s(2, "s", 1200, "tempo", 300)], [_s(3, "s", 900, "tempo", 240)], [_s(3, "s", 1200, "tempo", 300)],
         [_s(2, "s", 1800, "tempo", 300)]],
        entretien=True, conseil="Cadence naturelle, position aéro.",
    ),
    "velo_longue_tempo": _type(
        "velo", "endurance", "Sortie longue, fin soutenue", "garder de la puissance après plusieurs heures",
        "Sortie longue Z2, fin en Z3",
        [[_s(1, "s", 1800, "tempo", 0)], [_s(2, "s", 1200, "tempo", 300)], [_s(2, "s", 1500, "tempo", 300)],
         [_s(2, "s", 1800, "tempo", 300)]],
        sortie_longue=True, conseil="Mange dès la première heure pour avoir encore des jambes à la fin.",
    ),
    "velo_longue_allure": _type(
        "velo", "allure", "Sortie longue à allure course", "installer l'effort exact du jour de la course",
        "Sortie longue Z2 + allure course",
        [[_s(2, "s", 1800, "allure", 600)], [_s(3, "s", 1800, "allure", 600)], [_s(3, "s", 2400, "allure", 600)],
         [_s(3, "s", 3000, "allure", 600)]],
        sortie_longue=True, conseil="Matériel, position et nutrition de la course.",
    ),
    "velo_allure": _type(
        "velo", "allure", "Allure course vélo", "tenir la puissance de course en semaine", "Allure course",
        [[_s(3, "s", 720, "allure", 240)], [_s(3, "s", 900, "allure", 240)], [_s(3, "s", 1200, "allure", 300)],
         [_s(2, "s", 2100, "allure", 300)]],
        conseil="Position aéro tenue pendant tous les blocs.",
    ),
    "velo_test": _type(
        "velo", "test", "Test de 20 min à vélo", "mesurer la FTP", "Test au seuil (Z4)",
        [[_s(1, "s", 1200, "max", 0)]], dur=True,
        conseil="FTP = 95 % de la puissance moyenne du test (capteur ou home-trainer nécessaire). Reporte-la dans "
                "« Seuils & Zones » (automatique si « Auto » est coché).",
    ),
    # ------------------------------------------------------------------------------------------------ natation
    "natation_technique": _type(
        "natation", "technique", "Technique", "nager plus vite sans forcer davantage", "Technique (Z1-Z2)",
        [[_s(8, "m", 50, "educatif", 20), _s(4, "m", 100, "endurance", 20)],
         [_s(10, "m", 50, "educatif", 20), _s(4, "m", 150, "endurance", 20)],
         [_s(12, "m", 50, "educatif", 20), _s(4, "m", 200, "endurance", 20)],
         [_s(8, "m", 75, "educatif", 20), _s(5, "m", 200, "endurance", 20)]],
        entretien=True, conseil="Rattrapé, 6 temps, poings fermés, respiration 3 temps : deux éducatifs par séance, pas plus.",
    ),
    "natation_vitesse": _type(
        "natation", "vitesse", "Vitesse en 50 m", "fréquence de bras et appuis rapides", "Vitesse (Z5)",
        [[_s(10, "m", 50, "vitesse", 30)], [_s(14, "m", 50, "vitesse", 30)], [_s(18, "m", 50, "vitesse", 30)],
         [_s(12, "m", 75, "vitesse", 40)]],
        dur=True, conseil="Garde le corps aligné : la vitesse vient de l'appui, pas de l'agitation.",
    ),
    "natation_css_100": _type(
        "natation", "seuil", "Seuil CSS en 100 m", "tenir l'allure seuil avec peu de repos", "Seuil CSS (Z4)",
        [[_s(10, "m", 100, "css", 15)], [_s(12, "m", 100, "css", 15)], [_s(15, "m", 100, "css", 15)],
         [_s(20, "m", 100, "css", 15)]],
        dur=True, conseil="Toutes les répétitions à la même seconde près.",
    ),
    "natation_css_200": _type(
        "natation", "seuil", "Seuil CSS en 200-300 m", "allonger le temps passé au seuil", "Seuil CSS (Z4)",
        [[_s(5, "m", 200, "css", 25)], [_s(7, "m", 200, "css", 25)], [_s(5, "m", 300, "css", 30)], [_s(6, "m", 300, "css", 30)]],
        dur=True, conseil="Le deuxième 100 m doit être aussi rapide que le premier.",
    ),
    "natation_endurance": _type(
        "natation", "endurance", "Endurance continue", "nager longtemps avec la même technique", "Endurance (Z2)",
        [[_s(4, "m", 400, "endurance", 30)], [_s(3, "m", 600, "endurance", 30)], [_s(3, "m", 800, "endurance", 45)],
         [_s(2, "m", 1500, "endurance", 60)]],
        entretien=True, conseil="Compte tes coups de bras : le nombre ne doit pas monter en fin de série.",
    ),
    "natation_force": _type(
        "natation", "force", "Force pull-buoy et plaquettes", "appuis plus solides", "Force (Z3)",
        [[_s(6, "m", 200, "force", 30)], [_s(8, "m", 200, "force", 30)], [_s(5, "m", 300, "force", 30)],
         [_s(6, "m", 300, "force", 30)]],
        entretien=True, conseil="Sans plaquettes en cas de gêne à l'épaule.",
    ),
    "natation_allure": _type(
        "natation", "allure", "Allure course", "installer l'allure du jour de la course", "Allure course",
        [[_s(4, "m", 400, "allure", 30)], [_s(3, "m", 600, "allure", 30)], [_s(2, "m", 1000, "allure", 45)],
         [_s(3, "m", 1000, "allure", 45)]],
        conseil="Prends un repère visuel toutes les 10 respirations, comme en eau libre.",
    ),
    "natation_test": _type(
        "natation", "test", "Test CSS (400 m + 200 m)", "mesurer l'allure seuil en natation", "Test au seuil CSS (Z4)",
        [[_s(1, "m", 400, "max", 480), _s(1, "m", 200, "max", 0)]], dur=True,
        conseil="CSS pour 100 m = (temps du 400 m - temps du 200 m) / 2. Reporte-la dans « Seuils & Zones », ou coche « Auto » : "
                "appuie sur le bouton tour de la montre au début et à la fin du 400 m et du 200 m.",
    ),
}
TEST_PAR_SPORT = {"course": "course_test", "velo": "velo_test", "natation": "natation_test"}


# ------------------------------------------------------------------------------------------------ épreuve visée
def evenement_principal(profil_entrainement: dict[str, Any]) -> dict[str, Any]:
    """Épreuve principale du profil : {"genre": tri_ld | tri_md | tri_court | course | velo | natation | autre, "km"}."""
    texte = str(profil_entrainement.get("format_epreuve") or "")
    chrono = _chrono_objectif_min(profil_entrainement.get("objectif_chrono"))
    nu = sans_accents(texte)
    nom = str(profil_entrainement.get("nom_competition") or "").strip() or texte or "objectif principal"
    if est_triathlon_mi_distance(texte):
        return {"genre": "tri_md", "km": 21.1, "nom": nom, "chrono_min": 0}
    if est_triathlon_longue_distance(texte):
        return {"genre": "tri_ld", "km": 42.2, "nom": nom, "chrono_min": 0}
    if "triathlon" in nu:
        return {"genre": "tri_court", "km": 10.0, "nom": nom, "chrono_min": 0}
    if re.search(r"\bvelo|cyclo|granfondo|gran fondo|contre la montre|\bvtt\b|gravel", nu):
        return {"genre": "velo", "km": 0.0, "nom": nom, "chrono_min": chrono}
    if re.search(r"natation|eau libre|\bnage", nu):
        return {"genre": "natation", "km": _distance_objectif_km({"sport": "natation", "distance": texte}), "nom": nom,
                "chrono_min": chrono}
    km = _distance_objectif_km({"sport": "course", "distance": texte})
    if km > 0 or "trail" in nu or "course" in nu:
        return {"genre": "course", "km": km or 10.0, "nom": nom, "chrono_min": chrono}
    return {"genre": "autre", "km": 0.0, "nom": nom, "chrono_min": 0}


def evenement_intermediaire(objectif: dict[str, Any]) -> dict[str, Any]:
    """Objectif intermédiaire du profil vu comme une épreuve (mêmes clés que evenement_principal)."""
    sport = objectif.get("sport")
    if sport == "triathlon":
        return evenement_principal({
            "format_epreuve": f"Triathlon {objectif.get('distance') or ''}", "nom_competition": objectif.get("nom"),
        })
    return {"genre": sport, "km": _distance_objectif_km(objectif), "nom": objectif.get("nom") or "objectif intermédiaire",
            "chrono_min": _chrono_objectif_min(objectif.get("objectif"))}


def sports_evenement(evenement: dict[str, Any]) -> set[str]:
    """Sports de l'épreuve ; les trois quand le format n'est pas reconnu."""
    return {evenement["genre"]} if evenement["genre"] in SPORTS else set(SPORTS)


def predire_allure_course(seuil_sec: float, km: float) -> float:
    """Allure tenable sur `km` kilomètres (s/km) d'après l'allure seuil (tenable une heure), formule de Riegel."""
    return seuil_sec * (km / (3600.0 / seuil_sec)) ** 0.06 if km > 0 else seuil_sec


def _cible_allure(sport: str, evenement: dict[str, Any] | None, profil_athlete: dict[str, Any]) -> tuple[float, float, int]:
    """Fourchette de l'allure de course, dans l'unité de _CIBLES, et effort ressenti."""
    genre = (evenement or {}).get("genre") or "autre"
    if sport == "velo":
        return {"tri_ld": (0.68, 0.75, 5), "tri_md": (0.78, 0.84, 6), "tri_court": (0.88, 0.90, 7)}.get(genre, (0.78, 0.86, 6))
    if sport == "natation":
        return {"tri_ld": (3, 6, 6), "tri_md": (2, 5, 6), "tri_court": (1, 3, 7)}.get(genre, (2, 5, 6))
    if genre == "course":
        seuil = float(profil_athlete.get("allure_seuil_cap_sec") or 300)
        prevue = predire_allure_course(seuil, float(evenement.get("km") or 10.0))
        chrono, km = float(evenement.get("chrono_min") or 0), float(evenement.get("km") or 0.0)
        # Chrono visé : suivi s'il reste à portée des seuils enregistrés (4 %), sinon on s'entraîne à l'allure réaliste
        if chrono > 0 and km > 0 and abs(chrono * 60.0 / km / prevue - 1) <= 0.04:
            prevue = chrono * 60.0 / km
        ratio = prevue / seuil
        return (ratio * 0.985, ratio * 1.015, 8 if ratio < 1.04 else 6)
    return {"tri_ld": (1.14, 1.22, 5), "tri_md": (1.06, 1.12, 6), "tri_court": (1.01, 1.05, 7)}.get(genre, (1.06, 1.14, 6))


def allure_est_dure(type_id: str, evenement: dict[str, Any] | None, profil_athlete: dict[str, Any]) -> bool:
    """Séance intense ? Une séance à allure course l'est seulement pour les épreuves courues près du seuil."""
    type_seance = TYPES_SEANCES[type_id]
    if type_id == "course_allure":
        return _cible_allure("course", evenement, profil_athlete)[1] < 1.06
    return bool(type_seance["dur"])


# ------------------------------------------------------------------------------------------- écriture d'une séance
def _duree_txt(secondes: float) -> str:
    s = int(round(secondes))
    if s < 60:
        return f"{s} s"
    if s % 60 == 0:
        m = s // 60
        return f"{m} min" if m < 60 else f"{m // 60}h{m % 60:02d}"
    return f"{s // 60} min {s % 60:02d}"


def _metres_txt(metres: float) -> str:
    return f"{int(round(metres)):,}".replace(",", " ") + " m"


class _Cibles:
    """Allures, watts et vitesses d'un athlète pour un sport."""

    def __init__(self, sport: str, profil_athlete: dict[str, Any], evenement: dict[str, Any] | None):
        self.sport, self.profil, self.evenement = sport, profil_athlete or {}, evenement
        self.seuil = float(self.profil.get("allure_seuil_cap_sec") or 300)
        self.ftp = float(self.profil.get("ftp_velo_w") or 200)
        self.css = float(self.profil.get("css_natation_sec") or 120)

    def bornes(self, cible: str) -> tuple[float, float, int] | None:
        """(borne rapide ou basse, autre borne, ressenti) : s/km, watts ou s/100 m."""
        if cible == "allure":
            lo, hi, rpe = _cible_allure(self.sport, self.evenement, self.profil)
        elif cible in _CIBLES[self.sport]:
            lo, hi, rpe = _CIBLES[self.sport][cible]
        else:
            return None
        if self.sport == "course":
            return self.seuil * lo, self.seuil * hi, rpe
        if self.sport == "velo":
            return self.ftp * lo, self.ftp * hi, rpe
        return self.css + lo, self.css + hi, rpe

    def texte(self, cible: str) -> str:
        bornes = self.bornes(cible)
        if bornes is None:
            return _CIBLES_LIBRES[cible]
        lo, hi, rpe = bornes
        if self.sport == "course":
            return f"{sec_to_pace(lo)}–{sec_to_pace(hi)}/km"
        if self.sport == "velo":
            return f"{round(lo)}–{round(hi)} W, ressenti {rpe}/10"
        return f"{sec_to_pace(lo)}–{sec_to_pace(hi)}/100m"

    def vitesse(self, cible: str) -> float:
        """Vitesse en m/s servant à estimer durées et distances (vélo : 27,5 km/h, comme le reste de l'application)."""
        if self.sport == "velo":
            return 27.5 / 3.6
        bornes = self.bornes(cible)
        if self.sport == "course":
            return 1000.0 / ((bornes[0] + bornes[1]) / 2) if bornes else 1000.0 / (self.seuil * 0.95)
        return 100.0 / ((bornes[0] + bornes[1]) / 2) if bornes else 100.0 / (self.css * 1.15)

    def etape(self, type_etape: str, description: str, unite: str, valeur: float, cible: str | None = None) -> dict:
        bornes = self.bornes(cible) if cible else None
        sortie = {"type_etape": type_etape, "description": description,
                  "distance_m": int(valeur) if unite == "m" else None, "duree_sec": int(valeur) if unite == "s" else None,
                  "cible_type": "aucune", "cible_min": None, "cible_max": None}
        if bornes and self.sport == "velo":
            sortie.update(cible_type="puissance", cible_min=str(round(bornes[0])), cible_max=str(round(bornes[1])))
        elif bornes and self.sport == "course":
            sortie.update(cible_type="allure", cible_min=sec_to_pace(bornes[0]), cible_max=sec_to_pace(bornes[1]))
        return sortie


def _rendre_corps(corps: list[dict], cibles: _Cibles, rappel: bool) -> tuple[str, float, float, list[dict]]:
    """(texte, secondes, mètres d'effort et de récupération active, étapes de montre) du corps de séance."""
    textes, secondes, metres, etapes = [], 0.0, 0.0, []
    for bloc in corps:
        n, series = int(bloc["n"]), int(bloc["series"])
        if rappel:  # semaine allégée : même type de séance, environ la moitié du travail
            if series > 1:
                series -= 1
            elif n > 1:
                n = max(2, round(n * 0.6))
        efforts, recup = bloc["efforts"], int(bloc["recup"])
        morceaux, etapes_rep = [], []
        duree_rep = metres_rep = 0.0
        for unite, valeur, cible in efforts:
            vitesse = cibles.vitesse(cible)
            duree_rep += valeur if unite == "s" else valeur / vitesse
            metres_rep += valeur if unite == "m" else valeur * vitesse
            quantite = _duree_txt(valeur) if unite == "s" else _metres_txt(valeur)
            lien = " en " if cible == "educatif" else (" : " if cible in _CIBLES_LIBRES else " à ")
            morceaux.append(f"{quantite}{lien}{cibles.texte(cible)}")
            etapes_rep.append(cibles.etape("corps", f"{quantite} — {cibles.texte(cible)}", unite, valeur, cible))
        effort_txt = " puis ".join(morceaux)
        if len(efforts) > 1:
            texte = f"{n} x ({effort_txt})"
        else:
            texte = f"{n} x {effort_txt}" if n > 1 else effort_txt
        if recup and n > 1:
            texte += f" (récup {_duree_txt(recup)})"
        if series > 1:
            texte = f"{series} séries de {texte}, {_duree_txt(bloc['recup_serie'])} entre les séries"
        elif recup and n == 1:
            texte += f", puis {_duree_txt(recup)} très facile"
        textes.append(texte)
        pauses = series * (n - 1) * recup + (series - 1) * int(bloc["recup_serie"]) + (recup if n == 1 else 0)
        secondes += series * n * duree_rep + pauses
        metres += series * n * metres_rep
        if cibles.sport == "course":
            metres += pauses * 1000.0 / (cibles.seuil * 1.5)  # récupération trottinée ou marchée
        elif cibles.sport == "velo":
            metres += pauses * 27.5 / 3.6
        if recup:
            etapes_rep.append(cibles.etape("recuperation", f"Récupération {_duree_txt(recup)}", "s", recup))
        serie = [{"type_etape": "repetition", "repetitions": n, "etapes": etapes_rep}] if n > 1 else etapes_rep
        for k in range(series):
            etapes.extend(serie)
            if k < series - 1 and bloc["recup_serie"]:
                etapes.append(cibles.etape("recuperation", "Récupération entre les séries", "s", bloc["recup_serie"]))
    return " ; ".join(textes), secondes, metres, etapes


def nombre_niveaux(type_id: str) -> int:
    return len(TYPES_SEANCES[type_id]["niveaux"])


def rendre_seance(
    type_id: str,
    niveau: int,
    profil_athlete: dict[str, Any],
    evenement: dict[str, Any] | None = None,
    rappel: bool = False,
    duree_min: int = 0,
) -> dict[str, Any]:
    """
    Séance complète d'un type de la bibliothèque, au niveau demandé (1 = le plus simple), avec les seuils de l'athlète :
    texte, intensité, cible, durée, distance et étapes de montre. `rappel` : version courte des semaines allégées.
    `duree_min` : durée totale voulue ; le temps en plus du minimum de la séance est de l'endurance facile. Dans une
    sortie longue, le travail est placé dans la dernière partie.
    """
    t = TYPES_SEANCES[type_id]
    sport = t["sport"]
    niveau = max(1, min(int(niveau), nombre_niveaux(type_id)))
    cibles = _Cibles(sport, profil_athlete, evenement)
    corps_txt, corps_sec, corps_m, corps_etapes = _rendre_corps(t["niveaux"][niveau - 1], cibles, rappel)
    z2 = cibles.vitesse("z2")
    plafond = parse_int_tolerant((profil_athlete or {}).get("plafond_z2_bpm"), 0)
    facile = cibles.texte("z2") + (f", ≤ {plafond} bpm" if plafond and sport != "natation" else "")

    if sport == "natation":
        echauffement_m, retour_m = 400, 200
        mini = (echauffement_m + retour_m) / z2 + corps_sec
        voulu = max(mini, duree_min * 60.0)
        plus_m = int((voulu - mini) * z2 / 100.0) * 100
        total_m = int(round((echauffement_m + plus_m + retour_m + corps_m) / 50.0)) * 50
        minutes = int(round(voulu / 60.0))
        consignes = f"Échauffement {echauffement_m} m souple avec éducatifs. Corps : {corps_txt}."
        if plus_m:
            consignes += f" Puis {_metres_txt(plus_m)} faciles à {cibles.texte('z2')}."
        consignes += f" Retour au calme {retour_m} m."
        etapes = [cibles.etape("echauffement", "400 m souple avec éducatifs", "m", echauffement_m), *corps_etapes]
        if plus_m:
            etapes.append(cibles.etape("corps", f"{_metres_txt(plus_m)} faciles", "m", plus_m))
        etapes.append(cibles.etape("retour_calme", "200 m souple", "m", retour_m))
        km = round(total_m / 1000.0, 2)
    else:
        echauffement = 15 * 60 if t["entretien"] or sport == "velo" else 20 * 60
        retour = 5 * 60 if t["entretien"] or t["sortie_longue"] else 10 * 60
        if t["sortie_longue"]:
            echauffement = 45 * 60 if sport == "velo" else 30 * 60
        mini = echauffement + corps_sec + retour
        # Durée totale arrondie à 5 min : l'arrondi va dans la partie facile
        voulu = max(-(-mini // 300) * 300, duree_min * 60.0)
        plus = voulu - mini
        minutes = int(round(voulu / 60.0))
        if t["sortie_longue"] or type_id == "course_lignes_droites":
            debut = int(round((echauffement + plus) / 300.0)) * 300
            fin = max(0, int(voulu - corps_sec - debut))
            consignes = f"{_duree_txt(debut)} faciles à {facile}, puis {corps_txt}."
            if fin >= 60:
                consignes += f" Finir {_duree_txt(fin // 60 * 60)} très souple."
            etapes = [cibles.etape("echauffement", f"Endurance facile, {facile}", "s", debut), *corps_etapes]
            if fin >= 60:
                etapes.append(cibles.etape("retour_calme", "Très souple", "s", fin // 60 * 60))
        else:
            preparation = " avec 4 lignes droites" if sport == "course" and t["dur"] else (
                " avec 3 accélérations de 30 s" if sport == "velo" and t["dur"] else "")
            consignes = f"Échauffement {_duree_txt(echauffement)} facile{preparation}. Corps : {corps_txt}."
            etapes = [cibles.etape("echauffement", f"Échauffement progressif{preparation}", "s", echauffement), *corps_etapes]
            reste = int(plus // 60 * 60)
            if reste >= 300:
                consignes += f" Puis {_duree_txt(reste)} faciles à {facile}."
                etapes.append(cibles.etape("corps", f"Endurance facile, {facile}", "s", reste))
            consignes += f" Retour au calme {_duree_txt(retour)}."
            etapes.append(cibles.etape("retour_calme", "Retour au calme", "s", retour))
        km = round(((voulu - corps_sec) * z2 + corps_m) / 1000.0, 1)

    principale = t["niveaux"][niveau - 1][0]["efforts"]
    cible_txt = " / ".join(dict.fromkeys(cibles.texte(c) for _, _, c in principale))
    intensite = t["intensite"]
    if type_id == "course_allure" and allure_est_dure(type_id, evenement, profil_athlete):
        intensite = "Allure course (Z4)"
    if t["qualite"] == "allure" and evenement and evenement.get("nom"):
        consignes += f" Allure de « {evenement['nom']} »."
    if t["conseil"]:
        consignes += f" {t['conseil']}"
    return {
        "type_seance": type_id,
        "sport": sport,
        "nom": t["nom"],
        "niveau": niveau,
        "rappel": bool(rappel),
        "dur": allure_est_dure(type_id, evenement, profil_athlete),
        "sortie_longue": t["sortie_longue"],
        "intensite": intensite,
        "cible_cardio_allure": cible_txt,
        "corps": corps_txt,
        "consignes": consignes,
        "duree_min": minutes,
        "distance_km": km,
        "etapes_garmin": etapes,
    }


# ----------------------------------------------------------------------------------------- choix possibles d'un bloc
def types_pour(sport: str, qualite: str, evenement: dict[str, Any] | None = None) -> list[str]:
    """Types de séances d'un sport pour une qualité, hors tests ; la sortie longue à allure course demande une épreuve longue."""
    longue = (evenement or {}).get("genre") in ("tri_ld", "tri_md", "velo") or (
        (evenement or {}).get("genre") == "course" and float((evenement or {}).get("km") or 0.0) >= 20.0
    )
    return [
        cle for cle, t in TYPES_SEANCES.items()
        if t["sport"] == sport and t["qualite"] == qualite
        and not (t["sortie_longue"] and qualite == "allure" and not longue)
    ]


def qualites_sport(sport: str) -> list[str]:
    """Qualités travaillables comme priorité d'un bloc pour un sport."""
    presentes = {t["qualite"] for t in TYPES_SEANCES.values() if t["sport"] == sport} - {"test"}
    if sport == "velo":
        presentes.discard("technique")  # la vélocité entretient, elle ne fait pas un bloc
    return [q for q in QUALITES if q in presentes]


def types_entretien(sport: str) -> list[str]:
    """Séances non intenses qui entretiennent un sport pendant que le bloc en développe un autre."""
    return [cle for cle, t in TYPES_SEANCES.items() if t["sport"] == sport and t["entretien"]]
