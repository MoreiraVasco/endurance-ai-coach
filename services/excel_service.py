import io
import json
import re
import unicodedata
from datetime import date, datetime, timedelta
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.database import (
    JOURS_SEMAINE_ORDRE,
    calculer_echeance_et_phase,
    get_connection,
)
from core.repositories import (
    archiver_semaines_macro,
    get_profil_athlete,
    get_profil_entrainement_actif,
    marquer_seances_realisees,
)
from core.utils import lundi_semaine_cible


def _norm_texte(val) -> str:
    txt = str(val or "").strip().lower()
    txt = unicodedata.normalize("NFD", txt)
    txt = "".join(c for c in txt if unicodedata.category(c) != "Mn")
    return txt


def _parse_int(val, default: int = 0) -> int:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        return int(round(val))
    m = re.search(r"-?\d+(?:[.,]\d+)?", str(val))
    if not m:
        return default
    return int(round(float(m.group(0).replace(",", "."))))


def _parse_date_cellule(val, annee_defaut: int) -> str | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, date):
        return val.strftime("%Y-%m-%d")

    s = str(val).strip()
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2)}-{m_iso.group(3)}"

    m_fr_full = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m_fr_full:
        d, m, y = int(m_fr_full.group(1)), int(m_fr_full.group(2)), int(m_fr_full.group(3))
        try:
            return date(y, m, d).strftime("%Y-%m-%d")
        except ValueError:
            return None

    m_fr_short = re.match(r"^(\d{1,2})/(\d{1,2})$", s)
    if m_fr_short:
        d, m = int(m_fr_short.group(1)), int(m_fr_short.group(2))
        try:
            return date(annee_defaut, m, d).strftime("%Y-%m-%d")
        except ValueError:
            return None

    return None


def _est_assimilation_label(phase: str, focus: str = "") -> int:
    bloc = _norm_texte(f"{phase} {focus}")
    if any(k in bloc for k in ("assim", "recup", "allege", "affut", "taper", "decharge")):
        return 1
    return 0


def _construire_en_tete_objectif(profil_entrainement: dict) -> dict:
    """Construit dynamiquement l'en-tête d'objectif à partir du profil d'entraînement actif."""
    p = profil_entrainement or {}
    nom_comp = (p.get("nom_competition") or p.get("nom_profil") or "Programme d'Entraînement").strip()
    fmt = (p.get("format_epreuve") or "").strip()
    date_comp = (p.get("date_competition") or "").strip()
    obj_p = (p.get("objectif_principal") or "").strip()
    obj_c = (p.get("objectif_chrono") or "").strip()
    vol_h = float(p.get("volume_hebdo_cible_h") or 0.0)

    morceaux = [nom_comp]
    if fmt:
        morceaux.append(fmt)
    if date_comp:
        morceaux.append(f"Échéance : {date_comp}")
    if obj_p:
        morceaux.append(f"Objectif : {obj_p}")
    if obj_c:
        morceaux.append(f"Cible chrono : {obj_c}")
    if vol_h > 0:
        morceaux.append(f"Volume hebdo cible : {vol_h} h")

    return {
        "titre_objectif": " • ".join(morceaux),
        "nom_profil": p.get("nom_profil") or "",
        "nom_competition": nom_comp,
        "format_epreuve": fmt,
        "date_competition": date_comp,
        "objectif_principal": obj_p,
        "objectif_chrono": obj_c,
        "volume_cible_h": vol_h,
        "quotas_ia_auto": bool(p.get("quotas_ia_auto")),
        "quotas_ia_auto_natation": bool(p.get("quotas_ia_auto_natation")),
        "quotas_ia_auto_velo": bool(p.get("quotas_ia_auto_velo")),
        "quotas_ia_auto_course": bool(p.get("quotas_ia_auto_course")),
        "quotas_ia_auto_renfo": bool(p.get("quotas_ia_auto_renfo")),
        "sortie_longue_ia_auto": bool(p.get("sortie_longue_ia_auto")),
        "sortie_longue_ia_auto_velo": bool(p.get("sortie_longue_ia_auto_velo")),
        "sortie_longue_ia_auto_course": bool(p.get("sortie_longue_ia_auto_course")),
        "quotas_profil": {
            "natation": "IA Auto" if p.get("quotas_ia_auto_natation") else int(p.get("nb_natation") or 0),
            "velo": "IA Auto" if p.get("quotas_ia_auto_velo") else int(p.get("nb_velo") or 0),
            "course": "IA Auto" if p.get("quotas_ia_auto_course") else int(p.get("nb_course") or 0),
            "renfo": "IA Auto" if p.get("quotas_ia_auto_renfo") else int(p.get("nb_renfo") or 0),
        },
    }


def _prestructurer_creneaux_semaine(
    profil_entrainement: dict,
    volume_semaine_min: int,
    phase: str,
    est_assimilation: bool,
    profil_athlete: dict | None = None,
) -> list[dict]:
    """
    Lit les quotas (nb_natation, nb_velo, nb_course, nb_renfo), les jours_fixes,
    les jours_repos et les règles d'agencement du profil actif pour pré-structurer
    les créneaux de la semaine sans aucun paramètre codé en dur.
    """
    p = profil_entrainement or {}
    zones = (profil_athlete or {}).get("zones_calculees") or {}
    plafond_z2 = (profil_athlete or {}).get("plafond_z2_bpm") or 149
    allure_cap_z2 = (zones.get("zones_course_allure") or {}).get("Z2_endurance_fondamentale", "Endurance Z2")
    puissance_velo_z2 = (zones.get("zones_velo_watts") or {}).get("Z2_endurance", "Endurance Z2")
    allure_nat_z2 = (zones.get("zones_natation_css") or {}).get("Z2_endurance_aerobie", "Endurance Z2")

    has_per_disc_q = any(
        k in p for k in (
            "quotas_ia_auto_natation",
            "quotas_ia_auto_velo",
            "quotas_ia_auto_course",
            "quotas_ia_auto_renfo",
        )
    )
    if has_per_disc_q:
        q_nat_auto = bool(p.get("quotas_ia_auto_natation"))
        q_velo_auto = bool(p.get("quotas_ia_auto_velo"))
        q_cap_auto = bool(p.get("quotas_ia_auto_course"))
        q_renfo_auto = bool(p.get("quotas_ia_auto_renfo"))
    else:
        q_nat_auto = q_velo_auto = q_cap_auto = q_renfo_auto = bool(p.get("quotas_ia_auto"))

    has_per_disc_sl = any(
        k in p for k in ("sortie_longue_ia_auto_velo", "sortie_longue_ia_auto_course")
    )
    if has_per_disc_sl:
        sl_velo_auto = bool(p.get("sortie_longue_ia_auto_velo"))
        sl_cap_auto = bool(p.get("sortie_longue_ia_auto_course"))
    else:
        sl_velo_auto = sl_cap_auto = bool(p.get("sortie_longue_ia_auto"))

    fmt_norm = _norm_texte(p.get("format_epreuve") or "")
    est_course_pure = ("marathon" in fmt_norm or "semi" in fmt_norm) and "triathlon" not in fmt_norm and "ironman" not in fmt_norm

    if est_course_pure:
        auto_nat = 0
        auto_velo = 1 if volume_semaine_min >= 360 else 0
        auto_cap = 5 if volume_semaine_min >= 450 else (4 if volume_semaine_min >= 300 else 3)
        auto_renfo = 1
    else:
        auto_nat = 3 if volume_semaine_min >= 720 else 2
        auto_velo = 4 if volume_semaine_min >= 780 else (3 if volume_semaine_min >= 480 else 2)
        auto_cap = 4 if volume_semaine_min >= 720 else (3 if volume_semaine_min >= 420 else 2)
        auto_renfo = 1

    nb_nat = auto_nat if q_nat_auto else int(p.get("nb_natation") or 0)
    nb_velo = auto_velo if q_velo_auto else int(p.get("nb_velo") or 0)
    nb_cap = auto_cap if q_cap_auto else int(p.get("nb_course") or 0)
    nb_renfo = auto_renfo if q_renfo_auto else int(p.get("nb_renfo") or 0)

    if est_assimilation:
        nb_nat = max(1, nb_nat - 1) if nb_nat > 1 else nb_nat
        nb_velo = max(1, nb_velo - 1) if nb_velo > 2 else nb_velo
        nb_cap = max(1, nb_cap - 1) if nb_cap > 2 else nb_cap
        nb_renfo = 0 if nb_renfo <= 1 else nb_renfo - 1

    phase_norm = _norm_texte(phase)
    if "affut" in phase_norm or "taper" in phase_norm:
        auto_max_velo, auto_max_cap = 110, 12.0
    elif "assim" in phase_norm:
        auto_max_velo, auto_max_cap = 135, 14.0
    elif "specif" in phase_norm:
        auto_max_velo = 270 if "ironman" in fmt_norm and "half" not in fmt_norm and "70.3" not in fmt_norm else 180
        auto_max_cap = 26.0 if "ironman" in fmt_norm and "half" not in fmt_norm and "70.3" not in fmt_norm else 18.0
    elif "develop" in phase_norm or "build" in phase_norm:
        auto_max_velo = 225 if "ironman" in fmt_norm and "half" not in fmt_norm and "70.3" not in fmt_norm else 150
        auto_max_cap = 21.0 if "ironman" in fmt_norm and "half" not in fmt_norm and "70.3" not in fmt_norm else 16.0
    else:
        auto_max_velo, auto_max_cap = 180, 16.0

    max_velo_min = auto_max_velo if sl_velo_auto else int(p.get("duree_max_sortie_longue_velo") or 240)
    max_cap_km = auto_max_cap if sl_cap_auto else float(p.get("distance_max_sortie_longue_cap") or 24.0)
    jours_fixes = p.get("jours_fixes") or {}
    jours_repos = set(p.get("jours_repos") or [])
    regles = set(p.get("regles_agencement") or [])
    materiel = (p.get("materiel_disponible") or "").strip()
    consignes_spec = (p.get("consignes_specifiques") or "").strip()

    # Allocation des séances par jour (chaque jour peut accueillir 0, 1 ou 2 séances si volume élevé)
    agenda: dict[str, list[str]] = {j: [] for j in JOURS_SEMAINE_ORDRE}
    for j in jours_repos:
        if j in agenda:
            agenda[j] = ["Repos"]

    jours_actifs = [j for j in JOURS_SEMAINE_ORDRE if j not in jours_repos]
    if not jours_actifs:
        jours_actifs = ["Lundi", "Mercredi", "Samedi"]

    restants = {
        "natation": nb_nat,
        "velo": nb_velo,
        "course": nb_cap,
        "renfo": nb_renfo,
    }

    # 1. Placer en priorité les jours fixes déclarés dans le profil actif
    alias_jours_fixes = {
        "natation": ["natation", "swim"],
        "velo": ["velo", "cyclisme", "bike"],
        "course": ["course", "cap", "run"],
        "renfo": ["renfo", "musculation", "muscu", "ppg"],
    }
    for disc_canon, cles in alias_jours_fixes.items():
        jours_imposes: list[str] = []
        for cle in cles:
            for j in jours_fixes.get(cle, []):
                if j in jours_actifs and j not in jours_imposes:
                    jours_imposes.append(j)
        for j in jours_imposes:
            if restants[disc_canon] > 0:
                agenda[j].append(disc_canon)
                restants[disc_canon] -= 1

    # 2. Placer les sorties longues du week-end (Samedi / Dimanche) si disponibles
    weekend_dispo = [j for j in ("Samedi", "Dimanche") if j in jours_actifs]
    if "separer_sorties_longues_weekend" in regles and len(weekend_dispo) >= 2:
        if restants["velo"] > 0 and "velo" not in agenda["Samedi"]:
            agenda["Samedi"].append("velo")
            restants["velo"] -= 1
        if restants["course"] > 0 and "course" not in agenda["Dimanche"]:
            agenda["Dimanche"].append("course")
            restants["course"] -= 1
    else:
        for j_we in weekend_dispo:
            if restants["velo"] > 0 and "velo" not in agenda[j_we]:
                agenda[j_we].append("velo")
                restants["velo"] -= 1
                break
        for j_we in reversed(weekend_dispo):
            if restants["course"] > 0 and "course" not in agenda[j_we]:
                agenda[j_we].append("course")
                restants["course"] -= 1
                break

    # 3. Répartir les séances restantes sur les jours actifs les moins chargés
    ordre_distribution = ["velo", "course", "natation", "renfo"]
    for disc_canon in ordre_distribution:
        while restants[disc_canon] > 0:
            candidats = [j for j in jours_actifs if disc_canon not in agenda[j]]
            if not candidats:
                candidats = jours_actifs
            # Privilégier les jours avec le moins de séances déjà prévues
            candidats.sort(key=lambda j: (len(agenda[j]), JOURS_SEMAINE_ORDRE.index(j)))
            choisi = candidats[0]
            agenda[choisi].append(disc_canon)
            restants[disc_canon] -= 1

    # 4. Calculer les durées / distances cibles selon l'enveloppe hebdomadaire et les plafonds
    poids_disciplines = {"natation": 1.0, "velo": 2.4, "course": 1.5, "renfo": 0.9}
    total_slots_pond = sum(
        poids_disciplines[d] for j in jours_actifs for d in agenda[j] if d in poids_disciplines
    )
    unite_min = (volume_semaine_min / total_slots_pond) if total_slots_pond > 0 else 45.0

    # Identifier la sortie longue vélo (dernier créneau vélo de la semaine) et sortie longue CAP
    slots_velo = [(j, idx) for j in JOURS_SEMAINE_ORDRE for idx, d in enumerate(agenda[j]) if d == "velo"]
    slots_cap = [(j, idx) for j in JOURS_SEMAINE_ORDRE for idx, d in enumerate(agenda[j]) if d == "course"]
    long_velo_pos = slots_velo[-1] if slots_velo else None
    long_cap_pos = slots_cap[-1] if slots_cap else None

    jour_veille_longue = set()
    if "pas_intense_veille_sortie_longue" in regles:
        for pos in (long_velo_pos, long_cap_pos):
            if pos:
                idx_j = JOURS_SEMAINE_ORDRE.index(pos[0])
                if idx_j > 0:
                    jour_veille_longue.add(JOURS_SEMAINE_ORDRE[idx_j - 1])

    creneaux: list[dict] = []
    for jour in JOURS_SEMAINE_ORDRE:
        items = agenda[jour]
        if not items or items == ["Repos"]:
            creneaux.append({
                "jour": jour,
                "discipline": "Repos",
                "duree_min": 0,
                "distance_cible": "-",
                "intensite": "Récupération complète",
                "contenu": "Journée off programmée : sommeil, hydratation et mobilité légère.",
                "nutrition_consigne": "Alimentation équilibrée habituelle, hydratation régulière.",
            })
            continue

        for idx_slot, disc_canon in enumerate(items):
            est_veille_sl = jour in jour_veille_longue
            if disc_canon == "natation":
                duree = max(35, min(90, int(round((unite_min * 1.0) / 5.0) * 5)))
                dist_m = int(round((duree * 42) / 100.0) * 100)
                intensite = "Z2 Technique" if (est_assimilation or est_veille_sl) else "Z2/Z3 Éducatifs & Tempo"
                contenu = (
                    f"Échauffement 400 m souple • Éducatifs techniques • Corps de séance {max(800, dist_m - 700)} m "
                    f"({allure_nat_z2}) • Retour au calme 300 m."
                )
                creneaux.append({
                    "jour": jour,
                    "discipline": "Natation",
                    "duree_min": duree,
                    "distance_cible": f"{dist_m} m",
                    "intensite": intensite,
                    "contenu": contenu,
                    "nutrition_consigne": "500 ml eau + électrolytes au bord du bassin.",
                })

            elif disc_canon == "velo":
                est_sortie_longue = (jour, idx_slot) == long_velo_pos and len(slots_velo) >= 1
                if est_sortie_longue:
                    duree_brute = int(round((unite_min * 2.8) / 10.0) * 10)
                    duree = max(75, min(max_velo_min, duree_brute))
                    intensite = "Z2 Endurance Longue"
                    support = "Route / extérieur" if "route" in _norm_texte(materiel) else "Vélo / Home-trainer"
                    contenu = (
                        f"Sortie longue vélo ({support}, plafond {max_velo_min} min) en Z2 régulière "
                        f"({puissance_velo_z2} ou FC ≤ {plafond_z2} BPM), cadence fluide 85-95 rpm."
                    )
                    nutri = "Test protocole course : 60-80 g glucides/h + 500-750 ml boisson électrolytes/h."
                else:
                    duree = max(45, min(110, int(round((unite_min * 1.7) / 5.0) * 5)))
                    intensite = "Z2 Vélocité" if (est_assimilation or est_veille_sl) else "Z2/Z3 Travail Spécifique"
                    support = "Indoor / Body Bike" if "body bike" in _norm_texte(materiel) or "indoor" in _norm_texte(materiel) else "Vélo"
                    contenu = (
                        f"Séance {support} {duree} min : échauffement 15', travail aérobie/cadence "
                        f"({puissance_velo_z2} / FC ≤ {plafond_z2} BPM), retour au calme 10'."
                    )
                    nutri = "500-750 ml eau + électrolytes (30-45 g glucides si > 75 min)."

                creneaux.append({
                    "jour": jour,
                    "discipline": "Vélo",
                    "duree_min": duree,
                    "distance_cible": "-",
                    "intensite": intensite,
                    "contenu": contenu,
                    "nutrition_consigne": nutri,
                })

            elif disc_canon == "course":
                est_sortie_longue = (jour, idx_slot) == long_cap_pos and len(slots_cap) >= 1
                if est_sortie_longue:
                    duree_brute = int(round((unite_min * 1.85) / 5.0) * 5)
                    km_estimes = round(min(max_cap_km, max(8.0, duree_brute / 5.7)), 1)
                    duree = int(round(km_estimes * 5.7))
                    intensite = "Z2 Endurance Fondamentale"
                    contenu = (
                        f"Sortie longue CAP {km_estimes} km (plafond {max_cap_km} km) strictement en Z2 "
                        f"(FC ≤ {plafond_z2} BPM • {allure_cap_z2})."
                    )
                    nutri = "Hydratation + 1 gel / 40-45 min au-delà de 1h15 d'effort."
                else:
                    duree = max(35, min(80, int(round((unite_min * 1.25) / 5.0) * 5)))
                    km_estimes = round(min(max_cap_km, max(5.0, duree / 5.6)), 1)
                    intensite = "Z2 Fondamentale" if (est_assimilation or est_veille_sl) else "Z2 + Rappels d'Allure"
                    contenu = (
                        f"Course à pied {km_estimes} km en endurance fondamentale (FC ≤ {plafond_z2} BPM • {allure_cap_z2})"
                        + ("" if (est_assimilation or est_veille_sl) else " avec lignes droites progressives en fin de séance.")
                    )
                    nutri = "Eau avant/après ; tester ravitaillement si > 1h10."

                creneaux.append({
                    "jour": jour,
                    "discipline": "Course à pied",
                    "duree_min": duree,
                    "distance_cible": f"{km_estimes} km",
                    "intensite": intensite,
                    "contenu": contenu,
                    "nutrition_consigne": nutri,
                })

            elif disc_canon == "renfo":
                duree = max(30, min(60, int(round((unite_min * 0.9) / 5.0) * 5)))
                creneaux.append({
                    "jour": jour,
                    "discipline": "Renforcement / Muscu",
                    "duree_min": duree,
                    "distance_cible": "-",
                    "intensite": "Prévention & Gainage",
                    "contenu": (
                        "Renforcement fonctionnel triathlon : gainage profond, chaîne postérieure, "
                        "stabilité bassin/chevilles et mobilité thoracique."
                    ),
                    "nutrition_consigne": "Hydratation + collation protéinée après la séance.",
                })

    if consignes_spec and creneaux:
        # Rappeler les consignes spécifiques sur le créneau long principal
        for c in reversed(creneaux):
            if c["discipline"] in ("Vélo", "Course à pied"):
                c["nutrition_consigne"] = f"{c['nutrition_consigne']} | Focus profil : {consignes_spec}"
                break

    return creneaux


def generer_classeur_excel_profil(
    profil_entrainement: dict,
    profil_athlete: dict,
    nb_semaines: int | None = None,
) -> tuple[bytes, dict]:
    """
    Génère un classeur Excel (.xlsx) complet et pré-structuré à partir des quotas,
    jours fixes, règles d'agencement et objectifs du profil d'entraînement actif.
    Retourne (bytes_xlsx, structure_dictionnaire).
    """
    p = profil_entrainement or {}
    en_tete = _construire_en_tete_objectif(p)
    echeance = calculer_echeance_et_phase(p.get("date_competition"))

    lundi_depart = lundi_semaine_cible()

    date_comp_dt: date | None = None
    date_comp_str = (p.get("date_competition") or "").strip()[:10]
    if date_comp_str:
        try:
            date_comp_dt = datetime.strptime(date_comp_str, "%Y-%m-%d").date()
        except ValueError:
            date_comp_dt = None

    if nb_semaines is not None:
        total_semaines = max(1, min(52, int(nb_semaines)))
    elif date_comp_dt and date_comp_dt >= lundi_depart:
        sem_jusqua_course = ((date_comp_dt - lundi_depart).days // 7) + 1
        total_semaines = max(4, min(36, sem_jusqua_course))
    elif echeance.get("valide") and (echeance.get("semaines_entieres") or 0) >= 2:
        total_semaines = max(4, min(36, int(echeance["semaines_entieres"])))
    else:
        total_semaines = 12

    vol_cible_min = int(round(float(p.get("volume_hebdo_cible_h") or 10.5) * 60))
    semaines_gen: list[dict] = []
    seances_gen: list[dict] = []

    for idx_sem in range(total_semaines):
        sem_code = f"S{idx_sem + 1:02d}"
        d_debut = lundi_depart + timedelta(days=7 * idx_sem)
        d_fin = d_debut + timedelta(days=6)
        sem_restantes_ici = total_semaines - idx_sem

        est_semaine_course = bool(date_comp_dt and d_debut <= date_comp_dt <= d_fin)
        pos_bloc = idx_sem % 4
        ramp_intra_bloc = (0.94, 1.00, 1.06, 0.72)[pos_bloc]

        est_assim = False
        if est_semaine_course or sem_restantes_ici == 1:
            phase = "Affûtage & Compétition"
            est_assim = True
            facteur_vol = 0.40
        elif sem_restantes_ici <= 2:
            phase = "Affûtage (Taper)"
            est_assim = True
            facteur_vol = 0.65
        elif pos_bloc == 3:
            phase = "Assimilation / Récupération"
            est_assim = True
            facteur_vol = 0.72
        elif sem_restantes_ici <= 8:
            phase = "Spécifique Compétition"
            facteur_vol = 1.05 * ramp_intra_bloc
        elif sem_restantes_ici <= 16:
            phase = "Développement (Build)"
            facteur_vol = 1.00 * ramp_intra_bloc
        else:
            phase = "Base Aérobie"
            facteur_vol = 0.90 * ramp_intra_bloc

        vol_sem_cible = int(round((vol_cible_min * facteur_vol) / 5.0) * 5)
        creneaux_sem = _prestructurer_creneaux_semaine(
            p, vol_sem_cible, phase, est_assim, profil_athlete
        )

        # Verrouiller le jour J de la compétition (ainsi que veille et lendemain)
        if est_semaine_course and date_comp_dt is not None:
            jour_course_nom = JOURS_SEMAINE_ORDRE[(date_comp_dt - d_debut).days]
            veille_course_nom = (
                JOURS_SEMAINE_ORDRE[(date_comp_dt - d_debut).days - 1]
                if (date_comp_dt - d_debut).days > 0
                else None
            )
            lendemain_course_nom = (
                JOURS_SEMAINE_ORDRE[(date_comp_dt - d_debut).days + 1]
                if (date_comp_dt - d_debut).days < 6
                else None
            )
            fmt_epreuve = p.get("format_epreuve") or "Triathlon"
            nom_comp = p.get("nom_competition") or fmt_epreuve
            obj_chrono = p.get("objectif_chrono") or "Gestion régulière"
            duree_course_min = (
                660
                if "ironman" in _norm_texte(fmt_epreuve)
                and "half" not in _norm_texte(fmt_epreuve)
                and "70.3" not in _norm_texte(fmt_epreuve)
                else 300
            )

            creneaux_ajustes: list[dict] = []
            course_inseree = False
            for c in creneaux_sem:
                j_c = c["jour"]
                if j_c == jour_course_nom:
                    if not course_inseree:
                        creneaux_ajustes.append({
                            "jour": j_c,
                            "discipline": f"Compétition ({fmt_epreuve})",
                            "duree_min": duree_course_min,
                            "distance_cible": fmt_epreuve,
                            "intensite": "Allure Course",
                            "contenu": (
                                f"JOUR J — {nom_comp} ({fmt_epreuve}). Objectif : {obj_chrono}. "
                                "Natation placée, gestion aérobie stricte à vélo, marathon progressif."
                            ),
                            "nutrition_consigne": (
                                "Protocole course : 70-90 g glucides/h + 600-800 mg sodium/h + 600-750 ml boisson/h."
                            ),
                        })
                        course_inseree = True
                elif veille_course_nom and j_c == veille_course_nom:
                    if _norm_texte(c["discipline"]) != "repos":
                        creneaux_ajustes.append({
                            "jour": j_c,
                            "discipline": "Vélo",
                            "duree_min": 25,
                            "distance_cible": "-",
                            "intensite": "Réveil musculaire J-1",
                            "contenu": "Déblocage léger 20-25 min avec 3 accélérations courtes de 15 s puis repos complet.",
                            "nutrition_consigne": "Hydratation régulière + charge glucidique légère.",
                        })
                    else:
                        creneaux_ajustes.append(c)
                elif lendemain_course_nom and j_c == lendemain_course_nom:
                    creneaux_ajustes.append({
                        "jour": j_c,
                        "discipline": "Repos",
                        "duree_min": 0,
                        "distance_cible": "-",
                        "intensite": "Récupération post-compétition",
                        "contenu": "Récupération complète post-course : sommeil, marche douce et hydratation.",
                        "nutrition_consigne": "Réhydratation progressive + protéines et glucides de récupération.",
                    })
                else:
                    creneaux_ajustes.append(c)
            creneaux_sem = creneaux_ajustes

        nat_min = sum(c["duree_min"] for c in creneaux_sem if "nat" in _norm_texte(c["discipline"]))
        velo_min = sum(c["duree_min"] for c in creneaux_sem if "velo" in _norm_texte(c["discipline"]))
        cap_min = sum(c["duree_min"] for c in creneaux_sem if "course" in _norm_texte(c["discipline"]))
        muscu_min = sum(c["duree_min"] for c in creneaux_sem if "renf" in _norm_texte(c["discipline"]) or "musc" in _norm_texte(c["discipline"]))
        for c in creneaux_sem:
            if "competition" in _norm_texte(c["discipline"]):
                d_comp_m = int(c["duree_min"] or 0)
                b_p = int(round(d_comp_m * 0.55))
                r_p = int(round(d_comp_m * 0.35))
                s_p = max(0, d_comp_m - b_p - r_p)
                nat_min += s_p
                velo_min += b_p
                cap_min += r_p

        tot_min = nat_min + velo_min + cap_min + muscu_min
        nb_act = sum(1 for c in creneaux_sem if _norm_texte(c["discipline"]) != "repos")

        q_labels = [
            f"{'IA' if p.get('quotas_ia_auto_natation') else p.get('nb_natation', 0)} Nat",
            f"{'IA' if p.get('quotas_ia_auto_velo') else p.get('nb_velo', 0)} Vélo",
            f"{'IA' if p.get('quotas_ia_auto_course') else p.get('nb_course', 0)} CAP",
            f"{'IA' if p.get('quotas_ia_auto_renfo') else p.get('nb_renfo', 0)} Renfo",
        ]
        focus_txt = f"Quotas profil : {' / '.join(q_labels)}"
        if p.get("consignes_specifiques"):
            focus_txt += f" • {p['consignes_specifiques']}"

        semaines_gen.append({
            "semaine_code": sem_code,
            "date_debut": d_debut.strftime("%Y-%m-%d"),
            "date_fin": d_fin.strftime("%Y-%m-%d"),
            "phase": phase,
            "est_assimilation": 1 if est_assim else 0,
            "volume_total_min": tot_min,
            "min_natation": nat_min,
            "min_velo": velo_min,
            "min_cap": cap_min,
            "min_muscu": muscu_min,
            "nb_seances": nb_act,
            "focus_nutrition": focus_txt,
        })

        for c in creneaux_sem:
            idx_jour = JOURS_SEMAINE_ORDRE.index(c["jour"])
            d_seance = (d_debut + timedelta(days=idx_jour)).strftime("%Y-%m-%d")
            seances_gen.append({
                "semaine_code": sem_code,
                "date_seance": d_seance,
                "jour": c["jour"],
                "phase": phase,
                "discipline": c["discipline"],
                "duree_min": c["duree_min"],
                "distance_cible": c["distance_cible"],
                "intensite": c["intensite"],
                "contenu": c["contenu"],
                "nutrition_consigne": c["nutrition_consigne"],
                "statut_excel": "À faire",
            })

    # Création du classeur OpenPyXL stylisé
    wb = openpyxl.Workbook()
    fill_header = PatternFill("solid", fgColor="0F172A")
    fill_banner = PatternFill("solid", fgColor="1E293B")
    fill_zebra = PatternFill("solid", fgColor="F8FAFC")
    fill_assim = PatternFill("solid", fgColor="FEF3C7")
    font_banner = Font(name="Calibri", size=12, bold=True, color="38BDF8")
    font_sub = Font(name="Calibri", size=10, italic=True, color="E2E8F0")
    font_header = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_body = Font(name="Calibri", size=10, color="0F172A")
    border_thin = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    # Onglet 1 : Planning_Hebdo
    ws_hebdo = wb.active
    ws_hebdo.title = "Planning_Hebdo"
    ws_hebdo.merge_cells("A1:K1")
    ws_hebdo["A1"] = f"PLAN MACRO — {en_tete['titre_objectif']}"
    ws_hebdo["A1"].font = font_banner
    ws_hebdo["A1"].fill = fill_banner
    ws_hebdo["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_hebdo.row_dimensions[1].height = 28

    headers_hebdo = [
        "Semaine", "Début", "Fin", "Phase", "Volume Total (min)",
        "Natation (min)", "Vélo (min)", "CAP (min)", "Renfo (min)",
        "Nb Séances", "Consignes & Objectifs Hebdo"
    ]
    ws_hebdo.append(headers_hebdo)
    for col_idx in range(1, len(headers_hebdo) + 1):
        cell = ws_hebdo.cell(row=2, column=col_idx)
        cell.font = font_header
        cell.fill = fill_header
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border_thin
    ws_hebdo.row_dimensions[2].height = 22

    for idx_r, s in enumerate(semaines_gen, start=3):
        row_vals = [
            s["semaine_code"], s["date_debut"], s["date_fin"], s["phase"],
            s["volume_total_min"], s["min_natation"], s["min_velo"],
            s["min_cap"], s["min_muscu"], s["nb_seances"], s["focus_nutrition"]
        ]
        ws_hebdo.append(row_vals)
        row_fill = fill_assim if s["est_assimilation"] else (fill_zebra if idx_r % 2 == 1 else PatternFill(fill_type=None))
        for col_idx in range(1, len(row_vals) + 1):
            c = ws_hebdo.cell(row=idx_r, column=col_idx)
            c.font = font_body
            if row_fill.fill_type:
                c.fill = row_fill
            c.border = border_thin
            c.alignment = Alignment(
                horizontal="left" if col_idx in (4, 11) else "center",
                vertical="center",
                wrap_text=(col_idx == 11),
            )

    ws_hebdo.freeze_panes = "A3"

    # Onglet 2 : Planning_Quotidien
    ws_quot = wb.create_sheet("Planning_Quotidien")
    ws_quot.merge_cells("A1:K1")
    ws_quot["A1"] = f"PLANNING QUOTIDIEN — {en_tete['titre_objectif']}"
    ws_quot["A1"].font = font_banner
    ws_quot["A1"].fill = fill_banner
    ws_quot["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_quot.row_dimensions[1].height = 28

    headers_quot = [
        "Semaine", "Date", "Jour", "Phase", "Discipline",
        "Durée (min)", "Distance cible", "Intensité", "Contenu détaillé",
        "Nutrition / Consigne", "Statut"
    ]
    ws_quot.append(headers_quot)
    for col_idx in range(1, len(headers_quot) + 1):
        cell = ws_quot.cell(row=2, column=col_idx)
        cell.font = font_header
        cell.fill = fill_header
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border_thin
    ws_quot.row_dimensions[2].height = 22

    for idx_r, sc in enumerate(seances_gen, start=3):
        row_vals = [
            sc["semaine_code"], sc["date_seance"], sc["jour"], sc["phase"],
            sc["discipline"], sc["duree_min"], sc["distance_cible"],
            sc["intensite"], sc["contenu"], sc["nutrition_consigne"], sc["statut_excel"]
        ]
        ws_quot.append(row_vals)
        for col_idx in range(1, len(row_vals) + 1):
            c = ws_quot.cell(row=idx_r, column=col_idx)
            c.font = font_body
            if idx_r % 2 == 1:
                c.fill = fill_zebra
            c.border = border_thin
            c.alignment = Alignment(
                horizontal="left" if col_idx in (4, 8, 9, 10) else "center",
                vertical="center",
                wrap_text=(col_idx in (9, 10)),
            )

    ws_quot.freeze_panes = "A3"

    # Onglet 3 : Reperes_Objectifs
    ws_rep = wb.create_sheet("Reperes_Objectifs")
    ws_rep.append([f"Profil & Objectifs : {p.get('nom_profil', '')}"])
    ws_rep.append(["Paramètre", "Valeur", "Détail / Plafond", "Impact Programmation"])
    lignes_rep = [
        ["Compétition cible", p.get("nom_competition") or "-", p.get("format_epreuve") or "-", f"Date cible : {p.get('date_competition') or 'Non fixée'}"],
        ["Objectif principal", p.get("objectif_principal") or "-", f"Chrono : {p.get('objectif_chrono') or '-'}", f"Phase actuelle : {echeance.get('phase_periodisation')}"],
        [
            "Volume hebdo cible",
            f"{p.get('volume_hebdo_cible_h', 0)} h",
            f"{vol_cible_min} min / semaine",
            f"Quotas : {'IA Auto' if p.get('quotas_ia_auto_natation') else p.get('nb_natation', 0)} Nat, "
            f"{'IA Auto' if p.get('quotas_ia_auto_velo') else p.get('nb_velo', 0)} Vélo, "
            f"{'IA Auto' if p.get('quotas_ia_auto_course') else p.get('nb_course', 0)} CAP, "
            f"{'IA Auto' if p.get('quotas_ia_auto_renfo') else p.get('nb_renfo', 0)} Renfo",
        ],
        [
            "Plafond sortie longue Vélo",
            "Optimisé par l'IA" if p.get("sortie_longue_ia_auto_velo") else f"{p.get('duree_max_sortie_longue_velo', 0)} min",
            "Calibrage progressif auto" if p.get("sortie_longue_ia_auto_velo") else f"{round((p.get('duree_max_sortie_longue_velo', 0) or 0) / 60, 1)} h max",
            "Limitation progressive pour éviter la surcharge",
        ],
        [
            "Plafond sortie longue CAP",
            "Optimisé par l'IA" if p.get("sortie_longue_ia_auto_course") else f"{p.get('distance_max_sortie_longue_cap', 0)} km",
            "Calibrage progressif auto" if p.get("sortie_longue_ia_auto_course") else "Endurance Z2 stricte",
            f"Plafond cardiaque Z2 : <= {(profil_athlete or {}).get('plafond_z2_bpm', 149)} BPM",
        ],
        ["Jours fixes imposés", json.dumps(p.get("jours_fixes") or {}, ensure_ascii=False), f"Jours repos : {', '.join(p.get('jours_repos') or []) or 'Aucun'}", "Verrouillés dans le pré-remplissage hebdomadaire"],
        ["Matériel disponible", p.get("materiel_disponible") or "-", "-", "Adapté aux contraintes logistiques"],
    ]
    for lr in lignes_rep:
        ws_rep.append(lr)

    # Onglet 4 : A_Lire_Regles
    ws_lire = wb.create_sheet("A_Lire_Regles")
    ws_lire.append(["Rubrique", "Règle / Consigne du Profil Actif"])
    ws_lire.append(["Profil actif", f"{p.get('nom_profil', '')} — {en_tete['titre_objectif']}"])
    ws_lire.append(["Règles d'agencement", ", ".join(p.get("regles_agencement") or []) or "Standard"])
    ws_lire.append(["Consignes spécifiques Coach IA", p.get("consignes_specifiques") or "Aucune consigne spécifique."])

    for ws in wb.worksheets:
        for col in ws.columns:
            col_letter = get_column_letter(col[0].column)
            max_len = 12
            for cell in col:
                if cell.row == 1 and ws.title in ("Planning_Hebdo", "Planning_Quotidien"):
                    continue
                val_len = len(str(cell.value or ""))
                if val_len > max_len:
                    max_len = min(55, val_len + 3)
            ws.column_dimensions[col_letter].width = max_len

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), {
        "semaines": semaines_gen,
        "seances": seances_gen,
        "en_tete": en_tete,
    }


def appliquer_trame_profil_en_base(
    profil_entrainement: dict, profil_athlete: dict
) -> dict:
    """
    Génère la trame hebdomadaire et quotidienne depuis le profil d'entraînement actif
    et l'enregistre dans SQLite pour pilotage immédiat et arbitrage par le Coach IA.
    """
    xlsx_bytes, structure = generer_classeur_excel_profil(
        profil_entrainement, profil_athlete
    )
    nom_fichier = (
        f"Trame_{re.sub(r'[^a-zA-Z0-9_-]+', '_', profil_entrainement.get('nom_profil') or 'Profil')}.xlsx"
    )
    return importer_fichier_excel(xlsx_bytes, nom_fichier)


def importer_fichier_excel(contenu_bytes: bytes, nom_fichier: str) -> dict:
    """
    Importe un classeur Excel (.xlsx/.xlsm) dans SQLite en préservant les statuts/notes
    existants et en utilisant le profil actif comme référence dynamique de dates/objectif.
    """
    wb = openpyxl.load_workbook(io.BytesIO(contenu_bytes), data_only=True)
    if not wb.sheetnames:
        raise ValueError("Le classeur Excel ne contient aucune feuille.")

    with get_connection() as conn:
        profil_actif = get_profil_entrainement_actif(conn)
        date_comp = (profil_actif.get("date_competition") or "").strip()
        try:
            annee_cible = int(date_comp[:4]) if len(date_comp) >= 4 else datetime.now().year
        except ValueError:
            annee_cible = datetime.now().year
        titre_phase_defaut = (
            f"Préparation {profil_actif.get('nom_competition') or profil_actif.get('format_epreuve') or 'Objectif'}"
        )

        # Sauvegarder les statuts et notes déjà saisis sur l'interface
        anciens_suivis: dict[tuple[str, str, str], tuple[str, str | None, str | None, str | None]] = {}
        for r in conn.execute(
            """
            SELECT semaine_code, date_seance, discipline, statut_excel, rpe_reel, notes, activity_id_lie
            FROM planning_macro_seances
            """
        ).fetchall():
            cle = (str(r[0] or ""), str(r[1] or ""), str(r[2] or ""))
            anciens_suivis[cle] = (r[3] or "À faire", r[4], r[5], r[6])

        # Conserver l'historique prévu des semaines déjà commencées (alerte cycle 3:1) avant remplacement
        archiver_semaines_macro(conn)

        conn.execute("DELETE FROM planning_macro_feuilles")
        conn.execute("DELETE FROM planning_macro_seances")
        conn.execute("DELETE FROM planning_macro_hebdo")

        feuilles_data = []
        seances_extraites = []
        hebdo_extrait = []

        for ordre, sheet_name in enumerate(wb.sheetnames):
            ws = wb[sheet_name]
            lignes = []
            for row in ws.iter_rows(values_only=True):
                vals = []
                for c in row:
                    if isinstance(c, (datetime, date)):
                        vals.append(c.strftime("%Y-%m-%d"))
                    elif c is None:
                        vals.append("")
                    else:
                        vals.append(str(c) if not isinstance(c, (int, float)) else c)
                if any(v != "" for v in vals):
                    lignes.append(vals)

            feuilles_data.append((ordre, sheet_name, lignes))

            # Détecter la ligne d'en-tête d'une feuille quotidienne ou hebdomadaire
            header_idx = None
            col_map: dict[str, int] = {}
            for idx_l, row in enumerate(lignes[:10]):
                norm_row = [_norm_texte(c) for c in row]
                # Une ligne d'en-tête est faite de libellés courts : un titre ou un paragraphe
                # (ex. « Stratégie IA : ... semaines ... volume ... ») ne doit jamais être pris pour elle.
                libelles = [c for c in norm_row if c and len(c) <= 40]
                has_sem = any("sem" in c for c in libelles)
                has_disc = any("disc" in c or "activit" in c or "sport" in c for c in libelles)
                has_vol = any("volume" in c or "natation" in c for c in libelles)
                if has_sem and (has_disc or has_vol) and len(libelles) >= 3:
                    header_idx = idx_l
                    for c_i, cell_txt in enumerate(norm_row):
                        if "sem" in cell_txt and "semaine" not in col_map:
                            col_map["semaine"] = c_i
                        elif ("debut" in cell_txt or "date" == cell_txt or "date" in cell_txt) and "date" not in col_map:
                            col_map["date"] = c_i
                        elif "fin" in cell_txt and "date_fin" not in col_map:
                            col_map["date_fin"] = c_i
                        elif "jour" in cell_txt and "jour" not in col_map:
                            col_map["jour"] = c_i
                        elif "phase" in cell_txt and "phase" not in col_map:
                            col_map["phase"] = c_i
                        elif "assim" in cell_txt and "assimilation" not in col_map:
                            col_map["assimilation"] = c_i
                        elif (("nb" in cell_txt and ("seance" in cell_txt or "session" in cell_txt)) or cell_txt == "nb") and "nb_seances" not in col_map:
                            col_map["nb_seances"] = c_i
                        elif ("disc" in cell_txt or "sport" in cell_txt or "activit" in cell_txt) and "discipline" not in col_map:
                            col_map["discipline"] = c_i
                        elif "duree" in cell_txt and "duree" not in col_map:
                            col_map["duree"] = c_i
                        elif "dist" in cell_txt and "distance" not in col_map:
                            col_map["distance"] = c_i
                        elif "intens" in cell_txt and "intensite" not in col_map:
                            col_map["intensite"] = c_i
                        elif ("contenu" in cell_txt or "seance" in cell_txt or "detail" in cell_txt) and "contenu" not in col_map:
                            col_map["contenu"] = c_i
                        elif ("nutri" in cell_txt or "consigne" in cell_txt) and "nutrition" not in col_map:
                            col_map["nutrition"] = c_i
                        elif "statut" in cell_txt and "statut" not in col_map:
                            col_map["statut"] = c_i
                        elif "volume total" in cell_txt:
                            col_map["vol_tot"] = c_i
                        elif "natation" in cell_txt:
                            col_map["min_nat"] = c_i
                        elif "velo" in cell_txt:
                            col_map["min_velo"] = c_i
                        elif "cap" in cell_txt or "course" in cell_txt:
                            col_map["min_cap"] = c_i
                        elif "musc" in cell_txt or "renf" in cell_txt:
                            col_map["min_muscu"] = c_i
                        elif "nb" in cell_txt and "nb_seances" not in col_map:
                            col_map["nb_seances"] = c_i
                    break

            if header_idx is None:
                continue

            if "discipline" in col_map and not seances_extraites:
                for row in lignes[header_idx + 1 :]:
                    sem_val = str(row[col_map["semaine"]] if col_map.get("semaine") is not None and col_map["semaine"] < len(row) else "").strip()
                    if not sem_val or not re.match(r"^S\d+", sem_val, re.IGNORECASE):
                        continue
                    sem_code = sem_val.upper()
                    date_raw = row[col_map["date"]] if col_map.get("date") is not None and col_map["date"] < len(row) else ""
                    date_iso = _parse_date_cellule(date_raw, annee_cible) or datetime.now().strftime("%Y-%m-%d")
                    jour_val = str(row[col_map["jour"]] if col_map.get("jour") is not None and col_map["jour"] < len(row) else "").strip() or "Lundi"
                    phase_val = str(row[col_map["phase"]] if col_map.get("phase") is not None and col_map["phase"] < len(row) else "").strip() or titre_phase_defaut
                    disc_val = str(row[col_map["discipline"]] if col_map["discipline"] < len(row) else "").strip() or "Repos"
                    duree_val = _parse_int(row[col_map["duree"]] if col_map.get("duree") is not None and col_map["duree"] < len(row) else 0)
                    dist_val = str(row[col_map["distance"]] if col_map.get("distance") is not None and col_map["distance"] < len(row) else "-").strip() or "-"
                    intens_val = str(row[col_map["intensite"]] if col_map.get("intensite") is not None and col_map["intensite"] < len(row) else "-").strip() or "-"
                    contenu_val = str(row[col_map["contenu"]] if col_map.get("contenu") is not None and col_map["contenu"] < len(row) else "").strip()
                    nutri_val = str(row[col_map["nutrition"]] if col_map.get("nutrition") is not None and col_map["nutrition"] < len(row) else "").strip()
                    statut_val = str(row[col_map["statut"]] if col_map.get("statut") is not None and col_map["statut"] < len(row) else "À faire").strip() or "À faire"

                    seances_extraites.append({
                        "semaine_code": sem_code,
                        "date_seance": date_iso,
                        "jour": jour_val,
                        "phase": phase_val,
                        "discipline": disc_val,
                        "duree_min": duree_val,
                        "distance_cible": dist_val,
                        "intensite": intens_val,
                        "contenu": contenu_val,
                        "nutrition_consigne": nutri_val,
                        "statut_excel": statut_val,
                    })

            elif "vol_tot" in col_map and not hebdo_extrait:
                for row in lignes[header_idx + 1 :]:
                    sem_val = str(row[col_map["semaine"]] if col_map.get("semaine") is not None and col_map["semaine"] < len(row) else "").strip()
                    if not sem_val or not re.match(r"^S\d+", sem_val, re.IGNORECASE):
                        continue
                    sem_code = sem_val.upper()
                    d_deb = _parse_date_cellule(
                        row[col_map["date"]] if col_map.get("date") is not None and col_map["date"] < len(row) else "",
                        annee_cible,
                    )
                    d_fin = _parse_date_cellule(
                        row[col_map["date_fin"]] if col_map.get("date_fin") is not None and col_map["date_fin"] < len(row) else "",
                        annee_cible,
                    )
                    if not d_deb:
                        d_deb = datetime.now().strftime("%Y-%m-%d")
                    if not d_fin:
                        d_fin = (datetime.strptime(d_deb, "%Y-%m-%d").date() + timedelta(days=6)).strftime("%Y-%m-%d")
                    phase_val = str(row[col_map["phase"]] if col_map.get("phase") is not None and col_map["phase"] < len(row) else "").strip() or titre_phase_defaut
                    vol_tot = _parse_int(row[col_map["vol_tot"]] if col_map["vol_tot"] < len(row) else 0)
                    min_nat = _parse_int(row[col_map["min_nat"]] if col_map.get("min_nat") is not None and col_map["min_nat"] < len(row) else 0)
                    min_velo = _parse_int(row[col_map["min_velo"]] if col_map.get("min_velo") is not None and col_map["min_velo"] < len(row) else 0)
                    min_cap = _parse_int(row[col_map["min_cap"]] if col_map.get("min_cap") is not None and col_map["min_cap"] < len(row) else 0)
                    min_muscu = _parse_int(row[col_map["min_muscu"]] if col_map.get("min_muscu") is not None and col_map["min_muscu"] < len(row) else 0)
                    nb_s = _parse_int(row[col_map["nb_seances"]] if col_map.get("nb_seances") is not None and col_map["nb_seances"] < len(row) else 0)
                    focus_val = str(row[col_map["nutrition"]] if col_map.get("nutrition") is not None and col_map["nutrition"] < len(row) else "").strip()
                    assim_raw = _norm_texte(row[col_map["assimilation"]] if col_map.get("assimilation") is not None and col_map["assimilation"] < len(row) else "")
                    est_assim_val = 1 if assim_raw in ("oui", "yes", "1", "true") else _est_assimilation_label(phase_val, focus_val)

                    hebdo_extrait.append({
                        "semaine_code": sem_code,
                        "date_debut": d_deb,
                        "date_fin": d_fin,
                        "phase": phase_val,
                        "est_assimilation": est_assim_val,
                        "volume_total_min": vol_tot,
                        "min_natation": min_nat,
                        "min_velo": min_velo,
                        "min_cap": min_cap,
                        "min_muscu": min_muscu,
                        "nb_seances": nb_s,
                        "focus_nutrition": focus_val,
                    })

        # Réconcilier les totaux hebdomadaires si certaines cellules contenaient des formules non évaluées
        if hebdo_extrait and seances_extraites:
            seances_par_sem: dict[str, list[dict]] = {}
            for sc in seances_extraites:
                seances_par_sem.setdefault(sc["semaine_code"], []).append(sc)
            for h in hebdo_extrait:
                items_sem = seances_par_sem.get(h["semaine_code"], [])
                if not items_sem:
                    continue
                if h["nb_seances"] <= 0:
                    h["nb_seances"] = sum(
                        1 for i in items_sem if "repos" not in _norm_texte(i["discipline"]) and i["duree_min"] > 0
                    )
                if h["volume_total_min"] <= 0:
                    s_nat = sum(i["duree_min"] for i in items_sem if "nat" in _norm_texte(i["discipline"]))
                    s_velo = sum(i["duree_min"] for i in items_sem if "velo" in _norm_texte(i["discipline"]) or "cycl" in _norm_texte(i["discipline"]))
                    s_cap = sum(i["duree_min"] for i in items_sem if "cap" in _norm_texte(i["discipline"]) or "course" in _norm_texte(i["discipline"]) or "run" in _norm_texte(i["discipline"]))
                    s_muscu = sum(i["duree_min"] for i in items_sem if "musc" in _norm_texte(i["discipline"]) or "renf" in _norm_texte(i["discipline"]))
                    for i in items_sem:
                        dn = _norm_texte(i["discipline"])
                        if "brick" in dn:
                            s_velo += int(round(i["duree_min"] * 0.72))
                            s_cap += i["duree_min"] - int(round(i["duree_min"] * 0.72))
                        elif "competition" in dn:
                            s_nat += int(round(i["duree_min"] * 0.10))
                            s_velo += int(round(i["duree_min"] * 0.55))
                            s_cap += i["duree_min"] - int(round(i["duree_min"] * 0.65))
                    h["min_natation"] = s_nat
                    h["min_velo"] = s_velo
                    h["min_cap"] = s_cap
                    h["min_muscu"] = s_muscu
                    h["volume_total_min"] = s_nat + s_velo + s_cap + s_muscu

        if not seances_extraites and not hebdo_extrait:
            raise ValueError(
                "Impossible de détecter les colonnes Semaine / Discipline / Volume dans ce fichier Excel."
            )

        # Si l'onglet hebdomadaire était absent, l'agréger automatiquement depuis les séances quotidiennes
        if not hebdo_extrait and seances_extraites:
            groupes: dict[str, list[dict]] = {}
            for sc in seances_extraites:
                groupes.setdefault(sc["semaine_code"], []).append(sc)

            for sem_code, items in groupes.items():
                dates_tri = sorted(i["date_seance"] for i in items)
                d_deb = dates_tri[0]
                d_fin = dates_tri[-1]
                phase_val = items[0]["phase"] or titre_phase_defaut
                min_nat = sum(i["duree_min"] for i in items if "nat" in _norm_texte(i["discipline"]))
                min_velo = sum(i["duree_min"] for i in items if "velo" in _norm_texte(i["discipline"]) or "cycl" in _norm_texte(i["discipline"]))
                min_cap = sum(i["duree_min"] for i in items if "cap" in _norm_texte(i["discipline"]) or "course" in _norm_texte(i["discipline"]) or "run" in _norm_texte(i["discipline"]))
                min_muscu = sum(i["duree_min"] for i in items if "musc" in _norm_texte(i["discipline"]) or "renf" in _norm_texte(i["discipline"]))
                vol_tot = min_nat + min_velo + min_cap + min_muscu
                nb_s = sum(1 for i in items if "repos" not in _norm_texte(i["discipline"]))

                hebdo_extrait.append({
                    "semaine_code": sem_code,
                    "date_debut": d_deb,
                    "date_fin": d_fin,
                    "phase": phase_val,
                    "est_assimilation": _est_assimilation_label(phase_val),
                    "volume_total_min": vol_tot,
                    "min_natation": min_nat,
                    "min_velo": min_velo,
                    "min_cap": min_cap,
                    "min_muscu": min_muscu,
                    "nb_seances": nb_s,
                    "focus_nutrition": "",
                })

        for ordre, sheet_name, lignes in feuilles_data:
            conn.execute(
                "INSERT INTO planning_macro_feuilles (ordre, nom_feuille, lignes_json) VALUES (?, ?, ?)",
                (ordre, sheet_name, json.dumps(lignes, ensure_ascii=False)),
            )

        for h in hebdo_extrait:
            conn.execute(
                """
                INSERT INTO planning_macro_hebdo (
                    semaine_code, date_debut, date_fin, phase, est_assimilation,
                    volume_total_min, min_natation, min_velo, min_cap, min_muscu,
                    nb_seances, focus_nutrition, volume_endurance_initial_min
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    h["semaine_code"], h["date_debut"], h["date_fin"], h["phase"],
                    h["est_assimilation"], h["volume_total_min"], h["min_natation"],
                    h["min_velo"], h["min_cap"], h["min_muscu"], h["nb_seances"],
                    h["focus_nutrition"],
                    max(0, int(h["volume_total_min"] or 0) - int(h["min_muscu"] or 0)),
                ),
            )

        for sc in seances_extraites:
            cle = (sc["semaine_code"], sc["date_seance"], sc["discipline"])
            statut_prev, rpe_prev, notes_prev, activite_liee = anciens_suivis.get(
                cle, (sc["statut_excel"] or "À faire", None, None, None)
            )
            conn.execute(
                """
                INSERT INTO planning_macro_seances (
                    semaine_code, date_seance, jour, discipline, duree_min,
                    distance_cible, intensite, contenu, nutrition_consigne,
                    statut_excel, rpe_reel, notes, activity_id_lie
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sc["semaine_code"], sc["date_seance"], sc["jour"], sc["discipline"],
                    sc["duree_min"], sc["distance_cible"], sc["intensite"], sc["contenu"],
                    sc["nutrition_consigne"], statut_prev, rpe_prev, notes_prev, activite_liee,
                ),
            )

        conn.execute(
            """
            INSERT INTO planning_macro_meta (id, fichier, date_import)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                fichier = excluded.fichier,
                date_import = excluded.date_import
            """,
            (nom_fichier, datetime.now().strftime("%Y-%m-%d %H:%M")),
        )

        # Valider d'emblée les séances déjà réalisées (activités Garmin/manuelles du même jour)
        marquer_seances_realisees(conn)

    return charger_planning_excel()


def charger_planning_excel() -> dict:
    """Charge l'intégralité du planning Excel en base enrichi des métadonnées du profil actif."""
    with get_connection() as conn:
        profil_actif = get_profil_entrainement_actif(conn)
        en_tete = _construire_en_tete_objectif(profil_actif)

        rows_hebdo = conn.execute(
            """
            SELECT semaine_code, date_debut, date_fin, phase, est_assimilation,
                   volume_total_min, min_natation, min_velo, min_cap, min_muscu,
                   nb_seances, focus_nutrition
            FROM planning_macro_hebdo
            ORDER BY date_debut ASC, semaine_code ASC
            """
        ).fetchall()

        if not rows_hebdo:
            return {
                "actif": False,
                "en_tete_objectif": en_tete,
                "profil_entrainement_actif": profil_actif,
            }

        meta = conn.execute(
            "SELECT fichier, date_import FROM planning_macro_meta WHERE id = 1"
        ).fetchone()
        fichier = meta[0] if meta and meta[0] else "Planning.xlsx"
        date_import = meta[1] if meta and meta[1] else ""

        semaines = []
        phase_par_semaine: dict[str, str] = {}
        for r in rows_hebdo:
            vol_min = int(r[5] or 0)
            phase_par_semaine[r[0]] = r[3]
            semaines.append({
                "semaine_code": r[0],
                "date_debut": r[1],
                "date_fin": r[2],
                "phase": r[3],
                "est_assimilation": int(r[4] or 0),
                "volume_total_min": vol_min,
                "volume_total_heures": round(vol_min / 60.0, 1),
                "natation_min": int(r[6] or 0),
                "velo_min": int(r[7] or 0),
                "course_min": int(r[8] or 0),
                "muscu_min": int(r[9] or 0),
                "nb_seances": int(r[10] or 0),
                "focus_nutrition": r[11] or "",
            })

        rows_seances = conn.execute(
            """
            SELECT id, semaine_code, date_seance, jour, discipline, duree_min,
                   distance_cible, intensite, contenu, nutrition_consigne,
                   statut_excel, rpe_reel, notes, activity_id_lie
            FROM planning_macro_seances
            ORDER BY date_seance ASC, id ASC
            """
        ).fetchall()

        seances = []
        for s in rows_seances:
            seances.append({
                "id": int(s[0]),
                "semaine_code": s[1],
                "date_seance": s[2],
                "jour": s[3],
                "phase": phase_par_semaine.get(s[1], ""),
                "discipline": s[4],
                "duree_min": int(s[5] or 0),
                "distance_cible": s[6] or "-",
                "intensite": s[7] or "-",
                "contenu": s[8] or "",
                "nutrition_consigne": s[9] or "",
                "statut_excel": s[10] or "À faire",
                "rpe_reel": s[11] or "",
                "notes": s[12] or "",
                "activity_id_lie": s[13],
            })

        rows_feuilles = conn.execute(
            "SELECT ordre, nom_feuille, lignes_json FROM planning_macro_feuilles ORDER BY ordre ASC"
        ).fetchall()
        feuilles = [
            {
                "ordre": int(f[0]),
                "nom_feuille": f[1],
                "lignes": json.loads(f[2]) if f[2] else [],
            }
            for f in rows_feuilles
        ]

        # Même règle que le Coach Hebdo : lundi-vendredi = semaine en cours, samedi-dimanche = suivante
        lundi_cible_str = lundi_semaine_cible().isoformat()
        semaine_cible = next(
            (s for s in semaines if s["date_debut"] <= lundi_cible_str <= s["date_fin"]), None
        )
        if not semaine_cible:
            futures = [s for s in semaines if s["date_debut"] > lundi_cible_str]
            semaine_cible = futures[0] if futures else semaines[-1]

        return {
            "actif": True,
            "fichier": fichier,
            "date_import": date_import,
            "en_tete_objectif": en_tete,
            "profil_entrainement_actif": profil_actif,
            "semaines": semaines,
            "seances": seances,
            "feuilles": feuilles,
            "semaine_a_planifier": semaine_cible,
        }