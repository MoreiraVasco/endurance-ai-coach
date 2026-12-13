"""
Garde-fou commun des deux coachs : normalise et valide les séances proposées par l'IA pour une semaine (jours,
disciplines, quotas, jours fixes et de repos, objectifs intermédiaires, cibles et étapes de montre, contrôles de
charge). Règles : README, section « Garde-fous communs aux deux coachs ».
"""
import re
from datetime import date, timedelta
from typing import Any

from core.database import JOURS_SEMAINE_ORDRE, calculer_echeance_et_phase
from core.formats_epreuve import est_triathlon_longue_distance
from core.utils import (
    canoniser_discipline,
    index_jour_fr,
    parse_duree_min_tolerante,
    parse_float_tolerant,
    parse_int_tolerant,
    sans_accents,
)
from services.garde_fous_charge import _controler_charge_semaine
from services.moments_journee import poser_moments_journee
from services.objectifs_intermediaires import (
    _encadrer_veille_lendemain,
    _objectifs_intermediaires_semaine,
    _seance_objectif_intermediaire,
)
from services.regles_profil import (
    QUOTAS_DISCIPLINES,
    _jours_fixes_par_discipline,
    _sans_accents,
    extraire_flags_profil,
    moments_jours_fixes,
    normaliser_jour_fr,
)
from services.seances_outils import _formater_duree_humaine, _mettre_a_l_echelle_etapes


def normaliser_et_valider_seances_semaine(
    seances_brutes: list[dict[str, Any]],
    profil_entrainement: dict[str, Any],
    profil_athlete: dict[str, Any],
    lundi_semaine: date | None = None,
    completer_jours_repos: bool = True,
    jours_exclus: list[str] | None = None,
    quotas_consommes: dict[str, int] | None = None,
    journal: list[str] | None = None,
    disciplines_a_eviter: list[str] | None = None,
    motif_eviction: str = "discipline à éviter cette semaine",
    seances_habituelles: dict[str, float] | None = None,
    enveloppe: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Normalise et applique les garde-fous déterministes communs aux séances générées
    par le Coach Macro et par le Coach Hebdomadaire :
    - Jours déjà écoulés (génération en cours de semaine) : aucune séance n'y est conservée
    - Disciplines à éviter (ex. blessure déclarée) : aucune séance de ces disciplines n'est conservée,
      ni enchaînement vélo-course si le vélo ou la course est à éviter ; leurs quotas ne s'appliquent pas
      et les séances libérées peuvent être remplacées au-delà du quota fixe (non nul) d'une autre discipline
      (séances libérées = quota fixe restant, ou séances habituelles `seances_habituelles` si le quota est en IA auto)
    - Quotas fixes des 4 disciplines (natation, vélo, course, renfo ; 0 = aucune séance), en gardant
      en priorité les séances posées sur les jours fixes du profil (moins les séances déjà réalisées)
    - Objectifs intermédiaires du profil : course posée à sa date et comptée dans le quota de sa discipline ;
      jour J réservé à la course (niveaux 2-3, triathlon), veille plafonnée (niveaux 2-3), lendemain
      plafonné (niveau 2) ou au repos (niveau 3) ; aucun déplacement de séance vers ces jours
    - Jours fixes : une séance de la discipline posée ailleurs est ramenée sur un jour fixe resté vide
    - Jours de repos obligatoires : repositionnement en deux passes sur le jour disponible le moins chargé
    - Plafonnement visible des sorties longues non-auto (vélo en min, CAP en km) : volume, distance,
      consignes et étapes Garmin sont recalculés
    - Correction des bricks inversés (CAP -> Vélo interdit)
    - Unification des unités : natation en mètres, CAP en km, cible cardio/allure explicite
    - Charge de la semaine (`enveloppe` : volume d'endurance prévu en min, phase, minutes déjà réalisées, cf.
      enveloppe_volume_semaine) : règles d'agencement cochées, au plus 2 séances intenses (3 en construction /
      spécifique), jamais deux jours intenses de suite (séances en trop rendues faciles), volume d'endurance plafonné
      à +10 % (séances d'endurance les plus longues raccourcies) et, pour le macro-planning (`allonger_sous`), complété
      s'il manque plus de 5 % (séances faciles allongées), sauf la semaine de la course d'un objectif intermédiaire de
      niveau 2 ou 3 ; sans enveloppe : phase du profil, volume non contrôlé
    - Verrouillage Jour J / J-1 / J+1 si la compétition tombe dans la semaine
    - Conservation de plusieurs séances distinctes sur un même jour (pas de fusion destructive)
    - Moment de la journée (`moment`, cf. services/moments_journee.py) : celui choisi dans le profil pour ce jour fixe de
      la discipline ; un jour à plusieurs séances dit toujours quand faire chacune (matin, midi, soir, à la suite) et
      les range dans cet ordre. Jamais sur une course, dont l'horaire est imposé
    Chaque correction est décrite dans `journal` (si fourni) afin d'être affichée à l'athlète.
    """
    profil_entrainement = profil_entrainement or {}
    flags = extraire_flags_profil(profil_entrainement)
    jours_repos = {
        normaliser_jour_fr(str(j))
        for j in (profil_entrainement.get("jours_repos") or [])
        if index_jour_fr(str(j)) is not None
    }
    exclus = {normaliser_jour_fr(str(j)) for j in (jours_exclus or []) if index_jour_fr(str(j)) is not None}
    jours_disponibles = [j for j in JOURS_SEMAINE_ORDRE if j not in jours_repos and j not in exclus]
    fixes = _jours_fixes_par_discipline(profil_entrainement)
    consommes = {k: max(0, parse_int_tolerant(v, 0)) for k, v in (quotas_consommes or {}).items()}
    a_eviter = {canoniser_discipline(str(d)) for d in (disciplines_a_eviter or [])} & set(QUOTAS_DISCIPLINES)
    retirees_eviter: dict[str, int] = {}
    notes: list[str] = journal if journal is not None else []

    # Objectifs intermédiaires (courses pendant la prépa) dont le jour J, la veille ou le lendemain tombe dans la semaine
    objectifs = _objectifs_intermediaires_semaine(
        profil_entrainement, lundi_semaine, a_eviter, exclus, notes, motif_eviction
    )
    objectifs_jour: dict[str, list[dict[str, Any]]] = {}
    courses_par_disc: dict[str, int] = {}
    jours_course_par_disc: dict[str, set[str]] = {}
    bloques: set[str] = set()  # aucune autre séance : jour J exclusif, lendemain d'un niveau 3
    regles_encadrement: dict[str, dict[str, Any]] = {}  # veille / lendemain : une séance courte au plus
    for o in objectifs:
        if o["jour"] and o["jour"] not in exclus:
            objectifs_jour.setdefault(o["jour"], []).append(o)
            if o["sport_canon"]:
                courses_par_disc[o["sport_canon"]] = courses_par_disc.get(o["sport_canon"], 0) + 1
                jours_course_par_disc.setdefault(o["sport_canon"], set()).add(o["jour"])
            if o["exclusif"]:
                bloques.add(o["jour"])
        encadrements = []
        if o["veille"] and o["niveau"] >= 2:
            encadrements.append(("veille", o["veille"], 45 if o["niveau"] == 2 else 30,
                                 f"veille de l'objectif « {o['nom']} »",
                                 "Facile (Z1-Z2) + quelques accélérations courtes",
                                 "Séance courte et facile, sans intensité, quelques accélérations courtes au plus."))
        if o["lendemain"] and o["niveau"] >= 2:
            encadrements.append(("lendemain", o["lendemain"], 60 if o["niveau"] == 2 else 0,
                                 f"lendemain de l'objectif « {o['nom']} »",
                                 "Récupération (Z1)", "Récupération active, très facile."))
        for type_r, jour_r, duree_max, motif, intensite, consigne in encadrements:
            if jour_r in exclus or (jour_r in regles_encadrement and regles_encadrement[jour_r]["max"] <= duree_max):
                continue
            regles_encadrement[jour_r] = {"type": type_r, "max": duree_max, "motif": motif, "sport": o["sport_canon"],
                                          "intensite": intensite, "consigne": consigne}
            if duree_max <= 0:
                bloques.add(jour_r)

    plafond_z2 = int((profil_athlete or {}).get("plafond_z2_bpm") or 149)
    zones = (profil_athlete or {}).get("zones_calculees") or {}
    z_nat = (zones.get("zones_natation_css") or {}).get("Z2_endurance_aerobie", "")
    z_velo = (zones.get("zones_velo_watts") or {}).get("Z2_endurance", "")
    z_cap = (zones.get("zones_course_allure") or {}).get("Z2_endurance_fondamentale", "")

    # 1. Lecture tolérante des séances brutes (repos, durées nulles et jours déjà écoulés écartés)
    seances: list[dict[str, Any]] = []
    precedente_du_jour: dict[str, str] = {}  # discipline proposée juste avant, le même jour (séance « à la suite »)
    for raw in seances_brutes or []:
        if not isinstance(raw, dict):
            continue
        jour = normaliser_jour_fr(str(raw.get("jour") or "Lundi"))
        disc_raw = str(raw.get("discipline") or "Repos").strip() or "Repos"
        disc_canon = canoniser_discipline(disc_raw)
        duree_min = parse_duree_min_tolerante(raw.get("duree_min"), 0)

        if disc_canon == "repos" or duree_min <= 0:
            continue
        precedente, precedente_du_jour[jour] = precedente_du_jour.get(jour, ""), disc_canon
        if jour in exclus:
            notes.append(f"{disc_raw} du {jour} retirée : ce jour est déjà passé.")
            continue
        if disc_canon in a_eviter or (disc_canon == "brick" and a_eviter & {"velo", "course"}):
            notes.append(f"{disc_raw} du {jour} retirée : {motif_eviction}.")
            retirees_eviter[disc_canon] = retirees_eviter.get(disc_canon, 0) + 1
            continue
        if jour in objectifs_jour:
            texte_seance = sans_accents(f"{disc_raw} {raw.get('consignes') or raw.get('contenu') or ''}")
            course = next(
                (
                    o
                    for o in objectifs_jour[jour]
                    if o["base"] is None
                    and disc_canon in o["canons_base"]
                    and (
                        disc_canon in ("competition", "autre")
                        or any(k in texte_seance for k in ("objectif", "compet", sans_accents(o["nom"])))
                    )
                ),
                None,
            )
            if course:
                course["base"] = raw  # séance de course proposée par le coach : fusionnée dans la séance objectif
                continue
            bloquant = next(
                (o for o in objectifs_jour[jour] if o["exclusif"] or disc_canon in o["canons_conflit"]), None
            )
            if bloquant:
                notes.append(f"{disc_raw} du {jour} retirée : jour de l'objectif « {bloquant['nom']} ».")
                continue

        seances.append({
            "jour": jour,
            "discipline": disc_raw,
            "disc_canon": disc_canon,
            "duree_min": duree_min,
            "distance_km": max(0.0, parse_float_tolerant(raw.get("distance_km"), 0.0)),
            "volume": str(raw.get("volume") or "").strip(),
            "intensite": str(raw.get("intensite") or "").strip(),
            "cible_cardio_allure": str(raw.get("cible_cardio_allure") or "").strip(),
            "consignes": str(raw.get("consignes") or raw.get("contenu") or "").strip(),
            "nutrition": str(raw.get("nutrition") or raw.get("nutrition_consigne") or "").strip(),
            "justification_ecart_excel": str(raw.get("justification_ecart_excel") or "").strip(),
            "etapes_garmin": raw.get("etapes_garmin") if isinstance(raw.get("etapes_garmin"), list) else [],
            "_moment_propose": (raw.get("moment"), jour, precedente),
            # Séance de la bibliothèque (services/strategie_blocs.py) : sait se réécrire pour une autre durée
            "_rendre": raw.get("_rendre"),
            "_duree_mini": raw.get("_duree_mini") or 0,
        })

    # 2. Quotas fixes des 4 disciplines (0 = aucune séance) : on garde d'abord les séances posées
    #    sur un jour fixe de la discipline, puis celles hors jour de repos, dans l'ordre proposé.
    #    Les séances libérées par une discipline à éviter peuvent être remplacées au-delà du quota d'une autre
    #    discipline (jamais si ce quota est 0). Séances libérées = quota fixe restant ou, en IA auto, séances
    #    hebdomadaires habituelles restantes (au moins les séances de la discipline retirées ci-dessus).
    remplacements = 0
    for d in a_eviter:
        cle_auto, cle_nb, _ = QUOTAS_DISCIPLINES[d]
        if flags[cle_auto]:
            prevues = int(max(0.0, parse_float_tolerant((seances_habituelles or {}).get(d), 0.0)) + 0.5)
        else:
            prevues = flags[cle_nb]
        remplacements += max(prevues - consommes.get(d, 0), retirees_eviter.get(d, 0), 0)
    noms_eviter = ", ".join(lib for d, (_, _, lib) in QUOTAS_DISCIPLINES.items() if d in a_eviter)
    for dc, (cle_auto, cle_nb, libelle) in QUOTAS_DISCIPLINES.items():
        if flags[cle_auto] or dc in a_eviter:
            continue
        deja_faites = consommes.get(dc, 0)
        en_course = courses_par_disc.get(dc, 0)
        quota = max(0, flags[cle_nb] - deja_faites - en_course)
        items = [s for s in seances if s["disc_canon"] == dc]
        detail = (
            f"quota fixe de {flags[cle_nb]}"
            + (f" dont {deja_faites} déjà réalisée(s)" if deja_faites else "")
            + (f" dont {en_course} course(s) objectif" if en_course else "")
        )
        if len(items) < quota:
            notes.append(f"{libelle} : {len(items)} séance(s) au programme pour un {detail}.")
            continue
        if len(items) == quota:
            continue
        if remplacements and flags[cle_nb] > 0:
            en_plus = min(len(items) - quota, remplacements)
            remplacements -= en_plus
            quota += en_plus
            notes.append(
                f"{libelle} : {en_plus} séance(s) gardée(s) au-delà du {detail}, en remplacement de : "
                f"{noms_eviter} ({motif_eviction})."
            )
            detail += f" + {en_plus} remplacement(s)"
            if len(items) == quota:
                continue
        jf = set(fixes.get(dc, []))
        rang = {id(s): i for i, s in enumerate(seances)}
        tries = sorted(
            items,
            key=lambda s, jf=jf: (
                0 if (s["jour"] in jf and s["jour"] not in jours_repos) else (1 if s["jour"] not in jours_repos else 2),
                rang[id(s)],
            ),
        )
        gardees = {id(s) for s in tries[:quota]}
        retirees = [s for s in items if id(s) not in gardees]
        seances = [s for s in seances if s["disc_canon"] != dc or id(s) in gardees]
        notes.append(
            f"{libelle} : {len(items)} séance(s) proposée(s) pour un {detail} — "
            f"retirée(s) : {', '.join(s['jour'] for s in retirees)}."
        )

    # 3. Jours fixes : une séance de la discipline posée hors de ses jours fixes est ramenée
    #    sur un jour fixe resté sans cette discipline (priorité aux séances posées sur un jour de repos).
    for dc, jours_f in fixes.items():
        for j_fixe in jours_f:
            if j_fixe in jours_repos or j_fixe in exclus:
                continue
            if j_fixe in bloques or j_fixe in regles_encadrement or j_fixe in jours_course_par_disc.get(dc, set()):
                continue
            if any(s["disc_canon"] == dc and s["jour"] == j_fixe for s in seances):
                continue
            candidates = [s for s in seances if s["disc_canon"] == dc and s["jour"] not in jours_f]
            if not candidates:
                continue
            candidates.sort(key=lambda s: 0 if s["jour"] in jours_repos else 1)
            s = candidates[0]
            notes.append(f"{s['discipline']} déplacée du {s['jour']} au {j_fixe} (jour fixe du profil).")
            s["jour"] = j_fixe

    # 4. Jours de repos obligatoires : repositionnement en deux passes (la charge de chaque jour
    #    est entièrement connue avant le moindre déplacement).
    a_deplacer = [s for s in seances if s["jour"] in jours_repos]
    if a_deplacer:
        charge = {j: 0 for j in JOURS_SEMAINE_ORDRE}
        disciplines_jour: dict[str, set[str]] = {j: set() for j in JOURS_SEMAINE_ORDRE}
        for s in seances:
            if s["jour"] not in jours_repos:
                charge[s["jour"]] += 1
                disciplines_jour[s["jour"]].add(s["disc_canon"])
        for s in a_deplacer:
            cibles = [j for j in jours_disponibles if j not in bloques]
            if not cibles:
                notes.append(f"{s['discipline']} du {s['jour']} retirée : aucun jour d'entraînement disponible.")
                seances = [x for x in seances if x is not s]
                continue
            jf = fixes.get(s["disc_canon"], [])
            cible = min(
                cibles,
                key=lambda j, s=s, jf=jf: (
                    j in regles_encadrement or j in jours_course_par_disc.get(s["disc_canon"], set()),
                    s["disc_canon"] in disciplines_jour[j],
                    charge[j],
                    0 if j in jf else 1,
                    JOURS_SEMAINE_ORDRE.index(j),
                ),
            )
            notes.append(f"{s['discipline']} déplacée du {s['jour']} (jour de repos obligatoire) au {cible}.")
            s["jour"] = cible
            charge[cible] += 1
            disciplines_jour[cible].add(s["disc_canon"])

    # 5. Plafonds des sorties longues (visibles dans le volume, les consignes et la montre) + unités
    resultat_final: list[dict[str, Any]] = []

    for s in seances:
        dc = s["disc_canon"]
        duree = s["duree_min"]
        dist_km = s["distance_km"]
        disc_label = s["discipline"]
        volume_brut = s["volume"]
        consignes = s["consignes"]
        etapes = s["etapes_garmin"]

        if dc == "natation":
            if dist_km <= 0:
                m_match = re.search(r"(\d[\d\s]*)\s*m\b", volume_brut.lower())
                if m_match:
                    dist_m = int(m_match.group(1).replace(" ", ""))
                else:
                    dist_m = int(round((duree * 42) / 100.0) * 100)
                dist_km = round(dist_m / 1000.0, 2)
            else:
                # Si l'IA a renvoyé 2200 au lieu de 2.2
                if dist_km > 25:
                    dist_m = int(round(dist_km))
                    dist_km = round(dist_m / 1000.0, 2)
                else:
                    dist_m = int(round(dist_km * 1000))

            dist_cible = f"{dist_m:,}".replace(",", " ") + " m"
            volume_txt = volume_brut or f"{dist_cible} (~{duree} min)"
            cible_txt = s["cible_cardio_allure"] or z_nat or "Z2 Technique"

        elif dc == "velo":
            if not flags["sl_velo_auto"] and flags["max_velo_min"] > 0 and duree > flags["max_velo_min"]:
                ratio = flags["max_velo_min"] / duree
                note = (
                    f"Sortie vélo ramenée de {_formater_duree_humaine(duree)} à "
                    f"{_formater_duree_humaine(flags['max_velo_min'])} (plafond du profil)."
                )
                duree = flags["max_velo_min"]
                if dist_km > 0:
                    dist_km = round(dist_km * ratio, 1)
                volume_brut = ""
                if s["_rendre"] and duree >= s["_duree_mini"]:
                    consignes, etapes = s["_rendre"](duree)
                else:
                    etapes = _mettre_a_l_echelle_etapes(etapes, ratio)
                consignes = f"[Plafond profil] {note} {consignes}".strip()
                notes.append(f"{s['jour']} — {note}")
            if dist_km <= 0:
                dist_km = round((duree / 60.0) * 27.5, 1)
            dist_cible = f"{dist_km:g} km"
            volume_txt = volume_brut or f"{_formater_duree_humaine(duree)} • {dist_cible}"
            cible_txt = s["cible_cardio_allure"] or f"Z2 ≤ {plafond_z2} BPM • {z_velo}".strip(" •")

        elif dc == "course":
            if dist_km <= 0:
                km_match = re.search(r"(\d+(?:[.,]\d+)?)\s*km", volume_brut.lower())
                if km_match:
                    dist_km = float(km_match.group(1).replace(",", "."))
                else:
                    dist_km = round(max(4.0, duree / 5.7), 1)
            if not flags["sl_cap_auto"] and flags["max_cap_km"] > 0 and dist_km > flags["max_cap_km"]:
                ratio = flags["max_cap_km"] / dist_km
                nouvelle_dist = round(flags["max_cap_km"], 1)
                note = f"Sortie course ramenée de {dist_km:g} km à {nouvelle_dist:g} km (plafond du profil)."
                dist_km = nouvelle_dist
                duree = max(1, int(round(duree * ratio)))
                if s["_rendre"] and duree >= s["_duree_mini"]:
                    consignes, etapes = s["_rendre"](duree)
                else:
                    etapes = _mettre_a_l_echelle_etapes(etapes, ratio)
                consignes = f"[Plafond profil] {note} {consignes}".strip()
                notes.append(f"{s['jour']} — {note}")
            dist_cible = f"{dist_km:g} km"
            volume_txt = f"{dist_km:g} km ({_formater_duree_humaine(duree)})"
            cible_txt = s["cible_cardio_allure"] or f"Z2 ≤ {plafond_z2} BPM • {z_cap}".strip(" •")

        elif dc == "brick":
            # Corriger tout enchaînement inversé Course -> Vélo
            if re.search(r"(course|cap|run).*(velo|vélo|cycl)", _sans_accents(f"{disc_label} {consignes}")):
                disc_label = "Brick (Vélo -> Course à pied)"
            if dist_km <= 0:
                dist_km = round((duree * 0.72 / 60.0) * 28.0 + (duree * 0.28 / 5.5), 1)
            dist_cible = f"{dist_km:g} km"
            volume_txt = volume_brut or f"{_formater_duree_humaine(duree)} • {dist_cible}"
            cible_txt = s["cible_cardio_allure"] or f"Z2/Z3 • ≤ {plafond_z2} BPM"

        elif dc == "renfo":
            dist_km = 0.0
            dist_cible = "-"
            volume_txt = volume_brut or f"{duree} min"
            cible_txt = s["cible_cardio_allure"] or "Prévention & Gainage"

        else:
            dist_cible = f"{dist_km:g} km" if dist_km > 0 else "-"
            volume_txt = volume_brut or _formater_duree_humaine(duree)
            cible_txt = s["cible_cardio_allure"] or f"≤ {plafond_z2} BPM"

        resultat_final.append({
            "jour": s["jour"],
            "discipline": disc_label,
            "duree_min": duree,
            "distance_km": round(dist_km, 2),
            "distance_cible": dist_cible,
            "volume": volume_txt,
            "intensite": s["intensite"] or f"Z2 ≤ {plafond_z2} BPM",
            "cible_cardio_allure": cible_txt,
            "consignes": consignes,
            "nutrition": s["nutrition"] or "Hydratation + électrolytes adaptés à la durée.",
            "justification_ecart_excel": s["justification_ecart_excel"],
            "etapes_garmin": etapes,
            "_moment_propose": s["_moment_propose"],
            "_rendre": s["_rendre"],
            "_duree_mini": s["_duree_mini"],
        })

    # 5b. Objectifs intermédiaires : veille et lendemain encadrés selon le niveau, course posée le jour J
    #     (les cibles faciles Z2 servent aussi en 5c aux séances intenses en trop)
    z1 = {
        cle: (zones.get(groupe) or {}).get(sous_cle, "")
        for cle, groupe, sous_cle in (
            ("cardio", "zones_cardio_bpm", "Z1_recuperation"),
            ("velo", "zones_velo_watts", "Z1_recuperation"),
            ("course", "zones_course_allure", "Z1_recuperation"),
            ("natation", "zones_natation_css", "Z1_technique_echauffement"),
        )
    }
    bpm_z1 = z1["cardio"] or f"< {max(90, plafond_z2 - 19)} BPM"
    cibles_faciles = {
        "veille": {
            "velo": f"Z2 ≤ {plafond_z2} BPM • {z_velo}".strip(" •"),
            "course": f"Z2 ≤ {plafond_z2} BPM • {z_cap}".strip(" •"),
            "natation": z_nat or "Z2 Technique",
            "autre": f"Z1-Z2 ≤ {plafond_z2} BPM",
        },
        "lendemain": {
            "velo": f"Z1 {bpm_z1} • {z1['velo']}".strip(" •"),
            "course": f"Z1 {bpm_z1} • {z1['course']}".strip(" •"),
            "natation": z1["natation"] or "Z1 Technique",
            "autre": f"Z1 {bpm_z1}",
        },
    }
    if regles_encadrement:
        resultat_final = _encadrer_veille_lendemain(resultat_final, regles_encadrement, notes, cibles_faciles)
    for jour_obj, liste_obj in objectifs_jour.items():
        restantes = []
        for s in resultat_final:
            if s["jour"] == jour_obj:
                canon_s = canoniser_discipline(s["discipline"])
                bloquant = next((o for o in liste_obj if o["exclusif"] or canon_s in o["canons_conflit"]), None)
                if bloquant:
                    notes.append(f"{s['discipline']} du {jour_obj} retirée : jour de l'objectif « {bloquant['nom']} ».")
                    continue
            restantes.append(s)
        resultat_final = restantes
    for jour_obj in JOURS_SEMAINE_ORDRE:
        for o in objectifs_jour.get(jour_obj, []):
            resultat_final.append(_seance_objectif_intermediaire(o, profil_athlete or {}))

    # 5c. Charge de la semaine : règles d'agencement cochées, séances intenses (nombre, jours consécutifs) et volume
    #     d'endurance. Semaine de la compétition principale : J-1, J et J+1 (reconstruits en 6) restent hors contrôle
    #     et le volume, régi par l'affûtage, n'est pas plafonné.
    jours_verrouilles: set[str] = set()
    date_principale = (profil_entrainement.get("date_competition") or "").strip()[:10]
    if lundi_semaine and date_principale:
        try:
            ecart_comp = (date.fromisoformat(date_principale) - lundi_semaine).days
        except ValueError:
            ecart_comp = -1
        if 0 <= ecart_comp <= 6:
            jours_verrouilles = {
                JOURS_SEMAINE_ORDRE[i] for i in (ecart_comp - 1, ecart_comp, ecart_comp + 1) if 0 <= i <= 6
            }
    env = dict(enveloppe or {})
    if any(o["niveau"] >= 2 for liste in objectifs_jour.values() for o in liste):
        # Course d'un objectif intermédiaire avec affûtage (niveaux 2-3) cette semaine : volume réduit voulu
        env["allonger_sous"] = False
    if env.get("allonger_sous"):
        env.setdefault("plafond_velo_min", 0 if flags["sl_velo_auto"] else flags["max_velo_min"])
        env.setdefault("plafond_course_km", 0.0 if flags["sl_cap_auto"] else flags["max_cap_km"])
    if not env.get("phase"):
        env["phase"] = calculer_echeance_et_phase(date_principale or None, lundi_semaine).get("phase_periodisation", "")
    if jours_verrouilles:
        env["volume_min"] = 0
    _controler_charge_semaine(
        resultat_final,
        env,
        set(profil_entrainement.get("regles_agencement") or []),
        jours_proteges=set(regles_encadrement) | jours_verrouilles,
        jours_bloques=jours_repos | exclus | bloques | set(regles_encadrement) | set(objectifs_jour) | jours_verrouilles,
        fixes=fixes,
        cibles_faciles=cibles_faciles["veille"],
        notes=notes,
    )

    # 6. Verrouillage déterministe du Jour J (Compétition), J-1 et J+1 si applicable
    date_comp_str = (profil_entrainement.get("date_competition") or "").strip()[:10]
    if lundi_semaine and date_comp_str:
        try:
            d_comp = date.fromisoformat(date_comp_str)
            d_fin_sem = lundi_semaine + timedelta(days=6)
            if lundi_semaine <= d_comp <= d_fin_sem:
                idx_comp = (d_comp - lundi_semaine).days
                jour_comp = JOURS_SEMAINE_ORDRE[idx_comp]
                jour_veille = JOURS_SEMAINE_ORDRE[idx_comp - 1] if idx_comp > 0 else None
                jour_lendemain = JOURS_SEMAINE_ORDRE[idx_comp + 1] if idx_comp < 6 else None

                fmt_epreuve = profil_entrainement.get("format_epreuve") or "Triathlon"
                nom_comp = profil_entrainement.get("nom_competition") or fmt_epreuve
                obj_chrono = profil_entrainement.get("objectif_chrono") or "Gestion régulière"
                est_longue = est_triathlon_longue_distance(fmt_epreuve)
                duree_j = 660 if est_longue else 300
                dist_j = 226.0 if est_longue else 113.0

                filtres_comp = [
                    x
                    for x in resultat_final
                    if x["jour"] not in {jour_comp, jour_veille, jour_lendemain}
                ]
                if jour_veille and "velo" in a_eviter:
                    notes.append(f"Déblocage vélo du {jour_veille} (veille de course) non ajouté : {motif_eviction}.")
                elif jour_veille:
                    filtres_comp.append({
                        "jour": jour_veille,
                        "discipline": "Vélo",
                        "duree_min": 25,
                        "distance_km": 10.0,
                        "distance_cible": "10 km",
                        "volume": "25 min (déblocage)",
                        "intensite": "Réveil musculaire J-1",
                        "cible_cardio_allure": "Z1/Z2 souple + 3x15s vélocité",
                        "consignes": "Déblocage léger 20-25 min avec 3 accélérations courtes de 15 s puis repos complet.",
                        "nutrition": "Hydratation régulière + charge glucidique légère.",
                        "justification_ecart_excel": "Verrouillage protocolaire J-1 avant compétition.",
                        "etapes_garmin": [],
                    })
                filtres_comp.append({
                    "jour": jour_comp,
                    "discipline": f"Compétition ({fmt_epreuve})",
                    "duree_min": duree_j,
                    "distance_km": dist_j,
                    "distance_cible": fmt_epreuve,
                    "volume": fmt_epreuve,
                    "intensite": "Allure Compétition",
                    "cible_cardio_allure": obj_chrono,
                    "consignes": f"JOUR J — {nom_comp} ({fmt_epreuve}). Objectif : {obj_chrono}.",
                    "nutrition": "Protocole course : 70-90 g glucides/h + 600-800 mg sodium/h + 600-750 ml/h.",
                    "justification_ecart_excel": "Jour J de la compétition cible.",
                    "etapes_garmin": [],
                })
                if jour_lendemain:
                    filtres_comp.append({
                        "jour": jour_lendemain,
                        "discipline": "Repos",
                        "duree_min": 0,
                        "distance_km": 0.0,
                        "distance_cible": "-",
                        "volume": "Repos",
                        "intensite": "Récupération post-compétition",
                        "cible_cardio_allure": "-",
                        "consignes": "Récupération complète post-course : sommeil, marche douce et réhydratation.",
                        "nutrition": "Réhydratation progressive + protéines et glucides.",
                        "justification_ecart_excel": "Récupération obligatoire J+1.",
                        "etapes_garmin": [],
                    })
                resultat_final = [x for x in filtres_comp if x["jour"] not in exclus]
        except ValueError:
            pass

    # 7. Ordre Lundi -> Dimanche, moments de chaque journée (et ordre matin -> soir), jours de repos manquants (hors
    #    jours déjà écoulés)
    moments = moments_jours_fixes(profil_entrainement)
    par_jour: dict[str, list[dict[str, Any]]] = {j: [] for j in JOURS_SEMAINE_ORDRE}
    for s in resultat_final:
        s.pop("_rendre", None)
        s.pop("_duree_mini", None)
        par_jour[s["jour"]].append(s)
    par_jour = {j: poser_moments_journee(seances_jour, j, moments) for j, seances_jour in par_jour.items()}

    ordonne: list[dict[str, Any]] = []
    for j in JOURS_SEMAINE_ORDRE:
        if par_jour[j]:
            ordonne.extend(par_jour[j])
        elif completer_jours_repos and j not in exclus:
            ordonne.append({
                "jour": j,
                "moment": "",
                "discipline": "Repos",
                "duree_min": 0,
                "distance_km": 0.0,
                "distance_cible": "-",
                "volume": "Repos",
                "intensite": "Repos complet",
                "cible_cardio_allure": "-",
                "consignes": "Récupération et assimilation.",
                "nutrition": "Hydratation standard.",
                "justification_ecart_excel": "Journée de récupération programmée.",
                "etapes_garmin": [],
            })

    return ordonne
