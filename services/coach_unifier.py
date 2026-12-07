import json
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any

from google import genai
from google.genai import types

import config
from core.database import JOURS_SEMAINE_ORDRE, calculer_echeance_et_phase
from core.repositories import (
    get_analyses_macro_8_semaines,
    get_contexte_macro_planning,
    get_donnees_semaine_coach,
    get_historique_plans_coach,
    get_profil_athlete,
    get_profil_entrainement_actif,
    get_profil_entrainement_par_id,
)
from core.utils import (
    canoniser_discipline,
    date_du_jour_semaine,
    index_jour_fr,
    jours_ecoules_semaine,
    lundi_semaine_cible,
    parse_duree_min_tolerante,
    parse_float_tolerant,
    parse_int_tolerant,
    sans_accents,
)
from services.metrics_service import estimer_fc_repos_reference

LIBELLES_REGLES_AGENCEMENT = {
    "separer_sorties_longues_weekend": (
        "Séparer la sortie longue vélo et la sortie longue course à pied sur deux jours distincts du week-end "
        "(sauf enchaînement / brick court explicitement prévu en phase spécifique)."
    ),
    "pas_intense_veille_sortie_longue": (
        "Ne placer aucune séance à haute intensité (seuil, VMA, force lourde) la veille d'une sortie longue."
    ),
    "cap_en_kilometres": (
        "Exprimer systématiquement le volume de course à pied en kilomètres (jamais uniquement en minutes)."
    ),
    "z2_strict_endurance": (
        "Maintenir toutes les séances d'endurance fondamentale strictement sous le plafond cardiaque Z2 (<= plafond_z2_bpm)."
    ),
    "pas_enchainement_nat_cap_intense": (
        "Éviter de cumuler une séance intense de natation et une séance intense de course à pied le même jour."
    ),
}

LIBELLES_DISCIPLINES_FIXES = {
    "natation": "Natation",
    "velo": "Vélo",
    "course": "Course à pied",
    "cap": "Course à pied",
    "renfo": "Renforcement / Musculation",
    "musculation": "Renforcement / Musculation",
}

_LOCK_GEMINI = threading.Lock()
_DERNIER_APPEL_TS = 0.0
INTERVALLE_MIN_RPM_SEC = 15.0


def _attendre_fenetre_rpm() -> None:
    global _DERNIER_APPEL_TS
    ecoule = time.monotonic() - _DERNIER_APPEL_TS
    if _DERNIER_APPEL_TS > 0 and ecoule < INTERVALLE_MIN_RPM_SEC:
        attente = round(INTERVALLE_MIN_RPM_SEC - ecoule, 1)
        print(f"[Régulation RPM] Pause de {attente}s avant appel Gemini...", flush=True)
        time.sleep(attente)
    _DERNIER_APPEL_TS = time.monotonic()


def extraire_bloc_json(texte_brut: str) -> dict[str, Any]:
    """Extrait proprement un objet JSON valide depuis une réponse texte Gemini."""
    propre = (texte_brut or "").strip()
    if propre.startswith("```"):
        propre = re.sub(r"^```(?:json)?\s*", "", propre)
        propre = re.sub(r"\s*```$", "", propre)

    debut_obj = propre.find("{")
    fin_obj = propre.rfind("}")
    if debut_obj != -1 and fin_obj != -1 and fin_obj > debut_obj:
        propre = propre[debut_obj : fin_obj + 1]

    data = json.loads(propre)
    if not isinstance(data, dict):
        raise ValueError("La réponse JSON reçue de Gemini n'est pas un objet valide.")
    return data


def appeler_gemini_json(
    prompt: str,
    etiquette: str = "Coach IA",
    temperature: float = 0.2,
) -> dict[str, Any]:
    """Point d'entrée unique et régulé vers Gemini pour le Macro-Planner et le Coach Hebdomadaire."""
    cle_api = (
        getattr(config, "GEMINI_API_KEY", None)
        or getattr(config, "GOOGLE_API_KEY", None)
        or os.getenv("GEMINI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or ""
    ).strip()
    if not cle_api:
        raise RuntimeError("Clé GEMINI_API_KEY manquante dans .env / config.py.")

    modele = (
        getattr(config, "GEMINI_MODEL", None)
        or os.getenv("GEMINI_MODEL")
        or "gemini-2.5-flash"
    ).strip()

    with _LOCK_GEMINI:
        _attendre_fenetre_rpm()
        client = genai.Client(api_key=cle_api, vertexai=False)
        debut = time.time()
        print(
            f"[{datetime.now().strftime('%H:%M:%S')}] Appel Gemini ({etiquette}) • modèle='{modele}'...",
            flush=True,
        )
        try:
            response = client.models.generate_content(
                model=modele,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=temperature,
                ),
            )
            if not response.text:
                raise RuntimeError("Réponse vide reçue de Gemini.")
            resultat = extraire_bloc_json(response.text)
            print(
                f"[{datetime.now().strftime('%H:%M:%S')}] Succès ({etiquette}) en {round(time.time() - debut, 1)} s.",
                flush=True,
            )
            return resultat
        except Exception as exc:
            err_str = str(exc)
            if "API_KEY_INVALID" in err_str and cle_api.startswith("AQ."):
                client_v = genai.Client(api_key=cle_api, vertexai=True)
                response = client_v.models.generate_content(
                    model=modele,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=temperature,
                    ),
                )
                return extraire_bloc_json(response.text or "")
            if "PerDay" in err_str or "GenerateRequestsPerDay" in err_str:
                raise RuntimeError(
                    f"Quota journalier (RPD) Gemini atteint pour '{modele}'. Réessaie après réinitialisation."
                ) from exc
            if "503" in err_str or "UNAVAILABLE" in err_str:
                raise RuntimeError(
                    f"Modèle '{modele}' temporairement saturé côté Google (503). Réessaie dans quelques minutes."
                ) from exc
            raise RuntimeError(f"Échec génération Gemini ({modele}) : {exc}") from exc


_sans_accents = sans_accents  # alias conservé pour compatibilité (canoniser_discipline vit dans core.utils)


def normaliser_jour_fr(val: str) -> str:
    txt = _sans_accents(val)
    for j in JOURS_SEMAINE_ORDRE:
        if txt.startswith(j.lower()[:3]):
            return j
    return "Lundi"


def extraire_flags_profil(profil_entrainement: dict[str, Any]) -> dict[str, Any]:
    """Résout de façon identique les modes IA Auto vs Fixes par discipline pour les deux coaches."""
    p = profil_entrainement or {}
    has_per_disc_q = any(
        k in p
        for k in (
            "quotas_ia_auto_natation",
            "quotas_ia_auto_velo",
            "quotas_ia_auto_course",
            "quotas_ia_auto_renfo",
        )
    )
    if has_per_disc_q:
        q_nat = bool(p.get("quotas_ia_auto_natation"))
        q_velo = bool(p.get("quotas_ia_auto_velo"))
        q_cap = bool(p.get("quotas_ia_auto_course"))
        q_renfo = bool(p.get("quotas_ia_auto_renfo"))
    else:
        q_nat = q_velo = q_cap = q_renfo = bool(p.get("quotas_ia_auto"))

    has_per_disc_sl = any(
        k in p for k in ("sortie_longue_ia_auto_velo", "sortie_longue_ia_auto_course")
    )
    if has_per_disc_sl:
        sl_velo = bool(p.get("sortie_longue_ia_auto_velo"))
        sl_cap = bool(p.get("sortie_longue_ia_auto_course"))
    else:
        sl_velo = sl_cap = bool(p.get("sortie_longue_ia_auto"))

    return {
        "q_nat_auto": q_nat,
        "q_velo_auto": q_velo,
        "q_cap_auto": q_cap,
        "q_renfo_auto": q_renfo,
        "nb_natation": max(0, parse_int_tolerant(p.get("nb_natation"), 0)),
        "nb_velo": max(0, parse_int_tolerant(p.get("nb_velo"), 0)),
        "nb_course": max(0, parse_int_tolerant(p.get("nb_course"), 0)),
        "nb_renfo": max(0, parse_int_tolerant(p.get("nb_renfo"), 0)),
        "sl_velo_auto": sl_velo,
        "sl_cap_auto": sl_cap,
        "max_velo_min": parse_int_tolerant(p.get("duree_max_sortie_longue_velo"), 0) or 240,
        "max_cap_km": parse_float_tolerant(p.get("distance_max_sortie_longue_cap"), 0.0) or 24.0,
    }


# Correspondance discipline canonique -> (clé du flag IA auto, clé du quota fixe, libellé)
QUOTAS_DISCIPLINES = {
    "natation": ("q_nat_auto", "nb_natation", "Natation"),
    "velo": ("q_velo_auto", "nb_velo", "Vélo"),
    "course": ("q_cap_auto", "nb_course", "Course à pied"),
    "renfo": ("q_renfo_auto", "nb_renfo", "Renforcement"),
}


def _ligne_quota(flags: dict[str, Any], discipline: str) -> str:
    cle_auto, cle_nb, libelle = QUOTAS_DISCIPLINES[discipline]
    if flags[cle_auto]:
        return f"     * {libelle} : IA AUTO (optimisation libre)"
    nb = flags[cle_nb]
    if nb == 0:
        return f"     * {libelle} : AUCUNE séance (quota fixe = 0)"
    return f"     * {libelle} : {nb} séance(s) strictement attendue(s)"


def formater_cadre_profil_unifie(
    profil_entrainement: dict[str, Any],
    profil_athlete: dict[str, Any] | None = None,
) -> str:
    """Construit le bloc de contraintes unifié injecté dans le Coach Macro ET le Coach Hebdomadaire."""
    p = profil_entrainement or {}
    plafond_z2 = (profil_athlete or {}).get("plafond_z2_bpm")
    flags = extraire_flags_profil(p)

    nom_profil = p.get("nom_profil") or "Profil actif"
    nom_comp = p.get("nom_competition") or "Objectif principal"
    format_epreuve = p.get("format_epreuve") or "Triathlon / Endurance"
    date_comp = (p.get("date_competition") or "").strip()
    obj_principal = p.get("objectif_principal") or "Progression aérobie régulière"
    obj_chrono = p.get("objectif_chrono") or "Non spécifié"

    echeance = p.get("echeance") or calculer_echeance_et_phase(date_comp)
    if echeance.get("valide"):
        ligne_echeance = (
            f"Date cible : {date_comp} (J-{echeance['jours_restants']} jours / {echeance['semaines_restantes']} semaines) "
            f"— Phase de périodisation : {echeance['phase_periodisation']}"
        )
    else:
        ligne_echeance = (
            f"Date cible : {date_comp or 'Non fixée'} — Phase : {echeance.get('phase_periodisation', 'Développement général')}"
        )

    vol_h = float(p.get("volume_hebdo_cible_h") or 10.5)
    vol_min = int(round(vol_h * 60))

    lignes_q = [_ligne_quota(flags, d) for d in QUOTAS_DISCIPLINES]

    ligne_sl_velo = (
        "     * Sortie longue vélo : CALIBRAGE PROGRESSIF IA AUTO"
        if flags["sl_velo_auto"]
        else f"     * Sortie longue vélo maximale (plafond strict) : {flags['max_velo_min']} min ({round(flags['max_velo_min'] / 60.0, 1)} h)"
    )
    ligne_sl_cap = (
        "     * Sortie longue course à pied : CALIBRAGE PROGRESSIF IA AUTO"
        if flags["sl_cap_auto"]
        else f"     * Sortie longue course à pied maximale (plafond strict) : {flags['max_cap_km']} km"
    )

    jours_fixes = p.get("jours_fixes") or {}
    lignes_jf = [
        f"     * {LIBELLES_DISCIPLINES_FIXES.get(k.lower(), k.capitalize())} : {', '.join(v)}"
        for k, v in jours_fixes.items()
        if v
    ]
    bloc_jf = "\n".join(lignes_jf) if lignes_jf else "     * Aucun jour fixe imposé."

    jours_repos = p.get("jours_repos") or []
    txt_repos = ", ".join(jours_repos) if jours_repos else "Aucun jour fixe (placer au moins 1 journée allégée ou off)"

    lignes_regles = []
    for r in p.get("regles_agencement") or []:
        txt_r = LIBELLES_REGLES_AGENCEMENT.get(r, r)
        if r == "z2_strict_endurance" and plafond_z2:
            txt_r = txt_r.replace("plafond_z2_bpm", f"{plafond_z2} BPM")
        lignes_regles.append(f"     * {txt_r}")
    bloc_regles = "\n".join(lignes_regles) if lignes_regles else "     * Alterner charge et récupération."

    return f"""CADRE UNIFIÉ DU PROFIL D'ENTRAÎNEMENT ACTIF (« {nom_profil} ») :
1. COMPÉTITION & PÉRIODISATION :
   - Épreuve : {nom_comp} — Format : {format_epreuve}
   - {ligne_echeance}
   - Objectif principal : {obj_principal} | Chrono cible : {obj_chrono}

2. VOLUME HEBDOMADAIRE, QUOTAS & SORTIES LONGUES :
   - Volume cible de référence : {vol_h} h / semaine (~{vol_min} min), modulé selon l'ACWR, la récupération et les cycles d'assimilation (-25 % toutes les 4 semaines).
   - Quotas hebdomadaires par discipline :
{chr(10).join(lignes_q)}
   - Plafonds des sorties longues :
{ligne_sl_velo}
{ligne_sl_cap}

3. CONTRAINTES D'AGENDA & RÈGLES D'AGENCEMENT (NON NÉGOCIABLES) :
   - Jours fixes imposés :
{bloc_jf}
   - Jours de repos obligatoires : {txt_repos}
   - Règles d'agencement :
{bloc_regles}
   - Enchaînements (Bricks) : ordre chronologique strict Natation -> Vélo ou Vélo -> Course à pied (JAMAIS Course à pied -> Vélo).

4. MATÉRIEL & CONSIGNES SPÉCIFIQUES :
   - Matériel : {(p.get('materiel_disponible') or '').strip() or 'Standard triathlon'}
   - Consignes : {(p.get('consignes_specifiques') or '').strip() or 'Aucune consigne particulière'}"""


def construire_contexte_unifie_athlete(
    conn: sqlite3.Connection,
    profile_id: int | None = None,
    reference_date: str | None = None,
) -> dict[str, Any]:
    """
    Source unique de vérité analysée à la fois par le Coach Macro et le Coach Hebdomadaire.
    """
    ref_dt = (
        datetime.strptime(reference_date[:10], "%Y-%m-%d").date()
        if reference_date
        else datetime.now().date()
    )
    ref_iso = ref_dt.isoformat()

    if profile_id is not None:
        profil_ent = get_profil_entrainement_par_id(conn, profile_id)
        if not profil_ent:
            raise ValueError(f"Profil d'entraînement introuvable (id={profile_id}).")
    else:
        profil_ent = get_profil_entrainement_actif(conn)

    profil_physio = get_profil_athlete(conn)
    echeance = calculer_echeance_et_phase(profil_ent.get("date_competition"), ref_dt)
    flags = extraire_flags_profil(profil_ent)

    # 1. Analyses macro 8 semaines (ACWR exact + EF Z2 course/vélo)
    analyses_8s = get_analyses_macro_8_semaines(conn)

    # 2. Fenêtre récente 7 jours (séances détaillées + récupération nocturne), sans repli sur d'anciennes séances
    seances_7j, recup_7j = get_donnees_semaine_coach(conn, ref_iso)

    row_derniere = conn.execute(
        "SELECT substr(date_act, 1, 10), sport, duree_min FROM activites ORDER BY date_act DESC LIMIT 1"
    ).fetchone()
    derniere_seance = None
    if row_derniere and row_derniere[0]:
        try:
            jours_depuis = (ref_dt - date.fromisoformat(row_derniere[0])).days
        except ValueError:
            jours_depuis = None
        derniere_seance = {
            "date": row_derniere[0],
            "sport": row_derniere[1],
            "duree_min": row_derniere[2],
            "jours_depuis_derniere_seance": jours_depuis,
        }

    # Semaine à planifier (règle unique : lundi-vendredi = semaine en cours, samedi-dimanche = suivante)
    lundi_cible = lundi_semaine_cible(ref_dt)
    jours_passes = jours_ecoules_semaine(lundi_cible, ref_dt)
    realise_jours_passes: dict[str, int] = {}
    if jours_passes:
        for (sport_r,) in conn.execute(
            "SELECT sport FROM activites WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) < ?",
            (lundi_cible.isoformat(), ref_iso),
        ).fetchall():
            dc_r = canoniser_discipline(sport_r)
            if dc_r in QUOTAS_DISCIPLINES:
                realise_jours_passes[dc_r] = realise_jours_passes.get(dc_r, 0) + 1

    # 3. Synthèse glissante sur 28 jours
    cutoff_28d = (ref_dt - timedelta(days=28)).isoformat()
    cutoff_7d = (ref_dt - timedelta(days=7)).isoformat()
    rows_28d = conn.execute(
        """
        SELECT date_act, sport, distance_km, duree_min, bpm_moy,
               temps_z2_min, temps_z3_plus_min, decouplage_pct,
               puissance_moy, np_watts, training_load, tss
        FROM activites
        WHERE substr(date_act, 1, 10) >= ?
        ORDER BY date_act ASC
        """,
        (cutoff_28d,),
    ).fetchall()

    stats_28d: dict[str, dict[str, Any]] = {
        "natation": {"minutes": 0.0, "km": 0.0, "seances": 0},
        "velo": {"minutes": 0.0, "km": 0.0, "seances": 0, "bpm": [], "watts": [], "decouplage": []},
        "course": {"minutes": 0.0, "km": 0.0, "seances": 0, "bpm": [], "decouplage": []},
        "renfo": {"minutes": 0.0, "seances": 0},
    }
    total_z2_min = 0.0
    total_z3_min = 0.0

    for r in rows_28d:
        disc = canoniser_discipline(r[1])
        dist_km = float(r[2] or 0.0)
        duree_min = float(r[3] or 0.0)
        bpm_moy = int(r[4] or 0)
        total_z2_min += float(r[5] or 0.0)
        total_z3_min += float(r[6] or 0.0)
        decoup = r[7]
        pwr = int(r[9] or 0) if int(r[9] or 0) > 0 else int(r[8] or 0)

        if disc in stats_28d:
            stats_28d[disc]["minutes"] += duree_min
            stats_28d[disc]["seances"] += 1
            if "km" in stats_28d[disc]:
                stats_28d[disc]["km"] += dist_km
            if "bpm" in stats_28d[disc] and bpm_moy > 0:
                stats_28d[disc]["bpm"].append(bpm_moy)
            if "watts" in stats_28d[disc] and pwr > 0:
                stats_28d[disc]["watts"].append(pwr)
            if "decouplage" in stats_28d[disc] and decoup is not None and float(decoup) != 0.0:
                stats_28d[disc]["decouplage"].append(float(decoup))

    rows_physio_7d = conn.execute(
        """
        SELECT hrv_nuit, fc_repos, score_sommeil, training_readiness, body_battery
        FROM etat_physiologique
        WHERE date_jour >= ? AND date_jour <= ?
        ORDER BY date_jour DESC
        """,
        (cutoff_7d, ref_iso),
    ).fetchall()

    def _moy(vals: list[Any]) -> float | None:
        clean = [float(v) for v in vals if v is not None and float(v) > 0]
        return round(sum(clean) / len(clean), 1) if clean else None

    # FC de repos : une nuit est mesurée quand le même jour a une HRV ou un score de sommeil.
    # Sans nuit mesurée, Garmin relève la FC de repos en journée et la surestime : le coach doit le savoir.
    fc_repos_nuits_7d = [r[1] for r in rows_physio_7d if r[1] is not None and (r[0] is not None or r[2] is not None)]
    fc_repos_releves_7d = [r[1] for r in rows_physio_7d if r[1] is not None]
    fc_repos_reference = estimer_fc_repos_reference(conn, ref_iso)
    if fc_repos_nuits_7d:
        fc_repos_source = f"{len(fc_repos_nuits_7d)} nuit(s) mesurée(s) sur 7 jours"
    elif fc_repos_releves_7d:
        fc_repos_source = (
            "relevés de journée uniquement (montre non portée la nuit) : valeurs surestimées, "
            "ne pas en conclure une fatigue"
        )
    else:
        fc_repos_source = "aucun relevé sur 7 jours"

    par_sport_hebdo: dict[str, dict[str, Any]] = {}
    for k, v in stats_28d.items():
        item: dict[str, Any] = {
            "heures_hebdo_moy": round(v["minutes"] / 60.0 / 4.0, 2),
            "minutes_hebdo_moy": int(round(v["minutes"] / 4.0)),
            "seances_hebdo_moy": round(v["seances"] / 4.0, 1),
        }
        if "km" in v:
            item["km_hebdo_moy"] = round(v["km"] / 4.0, 1)
        if v.get("bpm"):
            item["fc_moy_bpm"] = round(sum(v["bpm"]) / len(v["bpm"]), 1)
        if v.get("watts"):
            item["puissance_moy_w"] = round(sum(v["watts"]) / len(v["watts"]), 1)
        if v.get("decouplage"):
            item["decouplage_moy_pct"] = round(sum(v["decouplage"]) / len(v["decouplage"]), 2)
        par_sport_hebdo[k] = item

    heures_hebdo_moy = round(sum(v["minutes"] for v in stats_28d.values()) / 60.0 / 4.0, 2)
    total_zone = total_z2_min + total_z3_min
    pct_z2 = round((total_z2_min / total_zone) * 100.0, 1) if total_zone > 0 else None
    acwr_obj = analyses_8s.get("acwr") or {}

    regles_traduites = [
        LIBELLES_REGLES_AGENCEMENT.get(r, r).replace("plafond_z2_bpm", f"{profil_physio['plafond_z2_bpm']} BPM")
        for r in (profil_ent.get("regles_agencement") or [])
    ]

    # 4. Contexte planning macro & historique hebdo
    planning_macro = get_contexte_macro_planning(conn, ref_iso)
    historique_hebdo = get_historique_plans_coach(conn, limit=3)

    semaine_macro = (planning_macro.get("semaine_a_planifier") or {}) if planning_macro.get("actif") else {}
    semaine_a_planifier = {
        "lundi": lundi_cible.isoformat(),
        "dimanche": (lundi_cible + timedelta(days=6)).isoformat(),
        "numero_semaine_iso": lundi_cible.isocalendar()[1],
        "semaine_macro": semaine_macro.get("semaine_code"),
        "dates_par_jour": {j: date_du_jour_semaine(lundi_cible, j) for j in JOURS_SEMAINE_ORDRE},
        "jours_deja_ecoules": jours_passes,
        "seances_deja_realisees_cette_semaine": realise_jours_passes,
    }

    return {
        "date_du_jour": ref_iso,
        "semaine_a_planifier": semaine_a_planifier,
        "derniere_seance": derniere_seance,
        "profil_entrainement_actif": {
            "id": profil_ent["id"],
            "nom_profil": profil_ent["nom_profil"],
            "nom_competition": profil_ent["nom_competition"],
            "date_competition": profil_ent["date_competition"],
            "format_epreuve": profil_ent["format_epreuve"],
            "objectif_principal": profil_ent["objectif_principal"],
            "objectif_chrono": profil_ent["objectif_chrono"],
            "echeance": echeance,
            "volume_hebdo_cible_h": profil_ent["volume_hebdo_cible_h"],
            "quotas_hebdo": {
                "natation": "IA_AUTO" if flags["q_nat_auto"] else flags["nb_natation"],
                "velo": "IA_AUTO" if flags["q_velo_auto"] else flags["nb_velo"],
                "course": "IA_AUTO" if flags["q_cap_auto"] else flags["nb_course"],
                "renfo": "IA_AUTO" if flags["q_renfo_auto"] else flags["nb_renfo"],
                "natation_ia_auto": flags["q_nat_auto"],
                "velo_ia_auto": flags["q_velo_auto"],
                "course_ia_auto": flags["q_cap_auto"],
                "renfo_ia_auto": flags["q_renfo_auto"],
                "plafond_natation_brut": flags["nb_natation"],
            },
            "sorties_longues": {
                "velo_ia_auto": flags["sl_velo_auto"],
                "course_ia_auto": flags["sl_cap_auto"],
                "duree_max_sortie_longue_velo_min": "IA_AUTO" if flags["sl_velo_auto"] else flags["max_velo_min"],
                "distance_max_sortie_longue_cap_km": "IA_AUTO" if flags["sl_cap_auto"] else flags["max_cap_km"],
            },
            "duree_max_sortie_longue_velo_min": flags["max_velo_min"],
            "distance_max_sortie_longue_cap_km": flags["max_cap_km"],
            "jours_fixes": profil_ent["jours_fixes"],
            "jours_repos": profil_ent["jours_repos"],
            "regles_agencement": regles_traduites,
            "materiel_disponible": profil_ent["materiel_disponible"],
            "consignes_specifiques": profil_ent["consignes_specifiques"],
        },
        "seuils_physiologiques": {
            "poids_kg": profil_physio["poids_kg"],
            "ftp_velo_w": profil_physio["ftp_velo_w"],
            "allure_seuil_cap": profil_physio["allure_seuil_cap"],
            "css_natation": profil_physio["css_natation"],
            "plafond_z2_bpm": profil_physio["plafond_z2_bpm"],
            "z2_auto": profil_physio.get("z2_auto", False),
            "zones_calculees": profil_physio.get("zones_calculees", {}),
        },
        "historique_garmin_28j": {
            "nb_activites_28j": len(rows_28d),
            "heures_hebdo_moy": heures_hebdo_moy,
            "charge_chronique_hebdo_28j": acwr_obj.get("charge_chronique_hebdo_28j", 0.0),
            "charge_aigue_7j": acwr_obj.get("charge_aigue_7j", 0.0),
            "acwr": acwr_obj.get("acwr") if acwr_obj.get("disponible") else 1.0,
            "acwr_statut": acwr_obj.get("statut", ""),
            "pct_temps_zone_2": pct_z2,
            "ef_course_evolution_pct": analyses_8s.get("ef_course_evolution_pct"),
            "ef_velo_evolution_pct": analyses_8s.get("ef_velo_evolution_pct"),
            "par_sport_hebdo_moy": par_sport_hebdo,
            "recuperation_7j_moy": {
                "hrv_nuit_ms": _moy([r[0] for r in rows_physio_7d]),
                "fc_repos_bpm": _moy(fc_repos_nuits_7d or fc_repos_releves_7d),
                "fc_repos_source": fc_repos_source,
                "fc_repos_reference_bpm": fc_repos_reference["fc_repos_bpm"],
                "fc_repos_reference_methode": fc_repos_reference["methode"],
                "score_sommeil": _moy([r[2] for r in rows_physio_7d]),
                "training_readiness": _moy([r[3] for r in rows_physio_7d]),
                "body_battery": _moy([r[4] for r in rows_physio_7d]),
            },
        },
        "analyses_macro_8_semaines": analyses_8s,
        "seances_7_derniers_jours": seances_7j,
        "recuperation_7_derniers_jours": recup_7j,
        "planning_excel": planning_macro,
        "historique_plans_precedents": historique_hebdo,
    }


def _formater_duree_humaine(duree_min: int) -> str:
    if duree_min <= 0:
        return "0 min"
    h = duree_min // 60
    m = duree_min % 60
    if h > 0:
        return f"{h}h{m:02d}" if m > 0 else f"{h}h00"
    return f"{duree_min} min"


def _nombre_positif(val: Any) -> float | None:
    v = parse_float_tolerant(val, 0.0)
    return v if v > 0 else None


def _mettre_a_l_echelle_etapes(etapes: list[Any], ratio: float) -> list[Any]:
    """
    Réduit proportionnellement les durées et distances des étapes Garmin (blocs de répétition compris,
    récupérations exclues) pour que la séance envoyée sur la montre respecte le plafond appliqué.
    """
    resultat: list[Any] = []
    for et in etapes or []:
        if not isinstance(et, dict):
            continue
        copie = dict(et)
        cle_sous = next(
            (k for k in ("etapes", "sous_etapes") if isinstance(et.get(k), list) and et.get(k)),
            None,
        )
        if cle_sous:
            copie[cle_sous] = _mettre_a_l_echelle_etapes(et[cle_sous], ratio)
        elif sans_accents(et.get("type_etape")) not in ("repos", "recuperation", "rest", "recovery"):
            duree_sec = _nombre_positif(et.get("duree_sec"))
            if duree_sec:
                copie["duree_sec"] = max(5, int(round(duree_sec * ratio / 5.0)) * 5)
            distance_m = _nombre_positif(et.get("distance_m"))
            if distance_m:
                copie["distance_m"] = max(10, int(round(distance_m * ratio / 10.0)) * 10)
        resultat.append(copie)
    return resultat


def _jours_fixes_par_discipline(profil_entrainement: dict[str, Any]) -> dict[str, list[str]]:
    """Jours fixes du profil indexés par discipline canonique : {'natation': ['Lundi', 'Jeudi'], ...}."""
    resultat: dict[str, list[str]] = {}
    for cle, jours in (profil_entrainement.get("jours_fixes") or {}).items():
        dc = canoniser_discipline(str(cle))
        if dc not in QUOTAS_DISCIPLINES or not isinstance(jours, list):
            continue
        for j in jours:
            if index_jour_fr(str(j)) is None:
                continue
            jour = normaliser_jour_fr(str(j))
            if jour not in resultat.setdefault(dc, []):
                resultat[dc].append(jour)
    return resultat


def normaliser_et_valider_seances_semaine(
    seances_brutes: list[dict[str, Any]],
    profil_entrainement: dict[str, Any],
    profil_athlete: dict[str, Any],
    lundi_semaine: date | None = None,
    completer_jours_repos: bool = True,
    jours_exclus: list[str] | None = None,
    quotas_consommes: dict[str, int] | None = None,
    journal: list[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Normalise et applique les garde-fous déterministes communs aux séances générées
    par le Coach Macro et par le Coach Hebdomadaire :
    - Jours déjà écoulés (génération en cours de semaine) : aucune séance n'y est conservée
    - Quotas fixes des 4 disciplines (natation, vélo, course, renfo ; 0 = aucune séance), en gardant
      en priorité les séances posées sur les jours fixes du profil (moins les séances déjà réalisées)
    - Jours fixes : une séance de la discipline posée ailleurs est ramenée sur un jour fixe resté vide
    - Jours de repos obligatoires : repositionnement en deux passes sur le jour disponible le moins chargé
    - Plafonnement visible des sorties longues non-auto (vélo en min, CAP en km) : volume, distance,
      consignes et étapes Garmin sont recalculés
    - Correction des bricks inversés (CAP -> Vélo interdit)
    - Unification des unités : natation en mètres, CAP en km, cible cardio/allure explicite
    - Verrouillage Jour J / J-1 / J+1 si la compétition tombe dans la semaine
    - Conservation de plusieurs séances distinctes sur un même jour (pas de fusion destructive)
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
    notes: list[str] = journal if journal is not None else []

    plafond_z2 = int((profil_athlete or {}).get("plafond_z2_bpm") or 149)
    zones = (profil_athlete or {}).get("zones_calculees") or {}
    z_nat = (zones.get("zones_natation_css") or {}).get("Z2_endurance_aerobie", "")
    z_velo = (zones.get("zones_velo_watts") or {}).get("Z2_endurance", "")
    z_cap = (zones.get("zones_course_allure") or {}).get("Z2_endurance_fondamentale", "")

    # 1. Lecture tolérante des séances brutes (repos, durées nulles et jours déjà écoulés écartés)
    seances: list[dict[str, Any]] = []
    for raw in seances_brutes or []:
        if not isinstance(raw, dict):
            continue
        jour = normaliser_jour_fr(str(raw.get("jour") or "Lundi"))
        disc_raw = str(raw.get("discipline") or "Repos").strip() or "Repos"
        disc_canon = canoniser_discipline(disc_raw)
        duree_min = parse_duree_min_tolerante(raw.get("duree_min"), 0)

        if disc_canon == "repos" or duree_min <= 0:
            continue
        if jour in exclus:
            notes.append(f"{disc_raw} du {jour} retirée : ce jour est déjà passé.")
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
        })

    # 2. Quotas fixes des 4 disciplines (0 = aucune séance) : on garde d'abord les séances posées
    #    sur un jour fixe de la discipline, puis celles hors jour de repos, dans l'ordre proposé.
    for dc, (cle_auto, cle_nb, libelle) in QUOTAS_DISCIPLINES.items():
        if flags[cle_auto]:
            continue
        deja_faites = consommes.get(dc, 0)
        quota = max(0, flags[cle_nb] - deja_faites)
        items = [s for s in seances if s["disc_canon"] == dc]
        detail = f"quota fixe de {flags[cle_nb]}" + (f" dont {deja_faites} déjà réalisée(s)" if deja_faites else "")
        if len(items) < quota:
            notes.append(f"{libelle} : {len(items)} séance(s) au programme pour un {detail}.")
            continue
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
            if not jours_disponibles:
                notes.append(f"{s['discipline']} du {s['jour']} retirée : aucun jour d'entraînement disponible.")
                seances = [x for x in seances if x is not s]
                continue
            jf = fixes.get(s["disc_canon"], [])
            cible = min(
                jours_disponibles,
                key=lambda j, s=s, jf=jf: (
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
                # Si Gemini a renvoyé 2200 au lieu de 2.2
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
                consignes = f"[Plafond profil] {note} {consignes}".strip()
                etapes = _mettre_a_l_echelle_etapes(etapes, ratio)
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
                consignes = f"[Plafond profil] {note} {consignes}".strip()
                etapes = _mettre_a_l_echelle_etapes(etapes, ratio)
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
        })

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
                est_full_im = (
                    "ironman" in _sans_accents(fmt_epreuve)
                    and "half" not in _sans_accents(fmt_epreuve)
                    and "70.3" not in _sans_accents(fmt_epreuve)
                )
                duree_j = 660 if est_full_im else 300
                dist_j = 226.0 if est_full_im else 113.0

                filtres_comp = [
                    x
                    for x in resultat_final
                    if x["jour"] not in {jour_comp, jour_veille, jour_lendemain}
                ]
                if jour_veille:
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

    # 7. Ordonner Lundi -> Dimanche et hydrater les jours de repos manquants (hors jours déjà écoulés)
    par_jour: dict[str, list[dict[str, Any]]] = {j: [] for j in JOURS_SEMAINE_ORDRE}
    for s in resultat_final:
        par_jour[s["jour"]].append(s)

    ordonne: list[dict[str, Any]] = []
    for j in JOURS_SEMAINE_ORDRE:
        if par_jour[j]:
            ordonne.extend(par_jour[j])
        elif completer_jours_repos and j not in exclus:
            ordonne.append({
                "jour": j,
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


def synchroniser_plan_hebdo_vers_macro(
    conn: sqlite3.Connection,
    plan_obj: dict[str, Any],
    date_ref: date | None = None,
    lundi_semaine: date | None = None,
    jours_exclus: list[str] | None = None,
) -> dict[str, Any] | None:
    """
    Synchronise le programme hebdomadaire généré par le Coach Hebdo avec la semaine
    correspondante du Macro-Planning en base SQLite (planning_macro_seances & planning_macro_hebdo) :
    - la semaine visée est celle du plan (`semaine_cible`), sinon la règle commune lundi_semaine_cible ;
    - chaque séance est datée à partir du lundi de cette semaine ;
    - les séances déjà marquées 'Fait' (RPE, notes, activité liée) sont conservées ;
    - les jours déjà écoulés (génération en cours de semaine) ne sont pas modifiés.
    """
    cible = plan_obj.get("semaine_cible") or {}
    if lundi_semaine is None and cible.get("lundi"):
        try:
            lundi_semaine = date.fromisoformat(str(cible["lundi"])[:10])
        except ValueError:
            lundi_semaine = None
    lundi_cible = lundi_semaine or lundi_semaine_cible(date_ref)
    if jours_exclus is None:
        jours_exclus = [str(j) for j in (cible.get("jours_exclus") or [])]
    lundi_iso = lundi_cible.isoformat()
    dimanche_iso = (lundi_cible + timedelta(days=6)).isoformat()
    dates_exclues = sorted(
        {date_du_jour_semaine(lundi_cible, j) for j in jours_exclus if index_jour_fr(j) is not None}
    )

    row_sem = conn.execute(
        """
        SELECT semaine_code, date_debut, date_fin, phase
        FROM planning_macro_hebdo
        WHERE date_debut <= ? AND date_fin >= ?
        ORDER BY date_debut ASC LIMIT 1
        """,
        (dimanche_iso, lundi_iso),
    ).fetchone()

    if not row_sem:
        return None

    sem_code, d_deb, d_fin, phase_macro = row_sem

    # Conserver les séances déjà marquées 'Fait' et les suivis existants
    existantes = conn.execute(
        """
        SELECT id, date_seance, discipline, statut_excel, rpe_reel, notes
        FROM planning_macro_seances
        WHERE semaine_code = ?
        """,
        (sem_code,),
    ).fetchall()

    suivis_par_cle: dict[tuple[str, str], tuple[str, str | None, str | None]] = {}
    dates_faites: set[tuple[str, str]] = set()
    for _, d_s, disc_s, stat_s, rpe_s, notes_s in existantes:
        cle = (str(d_s or ""), canoniser_discipline(disc_s))
        suivis_par_cle[cle] = (stat_s or "À faire", rpe_s, notes_s)
        if (stat_s or "").strip().lower() == "fait":
            dates_faites.add(cle)

    sql_suppr = (
        "DELETE FROM planning_macro_seances WHERE semaine_code = ? "
        "AND LOWER(COALESCE(statut_excel, '')) != 'fait'"
    )
    params_suppr: list[Any] = [sem_code]
    if dates_exclues:
        sql_suppr += f" AND date_seance NOT IN ({', '.join('?' for _ in dates_exclues)})"
        params_suppr.extend(dates_exclues)
    conn.execute(sql_suppr, params_suppr)

    seances_hebdo = plan_obj.get("programme_semaine_suivante") or []
    for s in seances_hebdo:
        jour = normaliser_jour_fr(str(s.get("jour") or "Lundi"))
        date_s = date_du_jour_semaine(lundi_cible, jour)
        if date_s in dates_exclues:
            continue
        disc = str(s.get("discipline") or "Repos").strip()
        cle = (date_s, canoniser_discipline(disc))
        if cle in dates_faites:
            continue

        statut_prev, rpe_prev, notes_prev = suivis_par_cle.get(cle, ("À faire", None, None))
        if statut_prev.lower() == "fait":
            statut_prev = "À faire"

        duree_val = 0 if canoniser_discipline(disc) == "repos" else parse_duree_min_tolerante(s.get("duree_min"), 0)
        dist_cible = str(s.get("distance_cible") or s.get("volume") or "-").strip()
        intensite_val = str(s.get("cible_cardio_allure") or s.get("intensite") or "-").strip()
        contenu_val = str(s.get("consignes") or "").strip()
        nutri_val = str(s.get("nutrition") or "").strip()

        conn.execute(
            """
            INSERT INTO planning_macro_seances (
                semaine_code, date_seance, jour, discipline, duree_min,
                distance_cible, intensite, contenu, nutrition_consigne,
                statut_excel, rpe_reel, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sem_code,
                date_s,
                jour,
                disc,
                duree_val,
                dist_cible,
                intensite_val,
                contenu_val,
                nutri_val,
                statut_prev,
                rpe_prev,
                notes_prev,
            ),
        )

    # Recalculer les totaux hebdomadaires de planning_macro_hebdo
    toutes_sem = conn.execute(
        "SELECT discipline, duree_min FROM planning_macro_seances WHERE semaine_code = ?",
        (sem_code,),
    ).fetchall()
    min_nat = min_velo = min_cap = min_muscu = nb_s = 0
    for disc_row, dur_row in toutes_sem:
        dc = canoniser_discipline(disc_row)
        d_m = int(dur_row or 0)
        if dc == "repos" or d_m <= 0:
            continue
        nb_s += 1
        if dc == "natation":
            min_nat += d_m
        elif dc == "velo":
            min_velo += d_m
        elif dc == "course":
            min_cap += d_m
        elif dc == "renfo":
            min_muscu += d_m
        elif dc == "brick":
            v_p = int(round(d_m * 0.72))
            min_velo += v_p
            min_cap += d_m - v_p

    vol_tot = min_nat + min_velo + min_cap + min_muscu
    conn.execute(
        """
        UPDATE planning_macro_hebdo
        SET volume_total_min = ?, min_natation = ?, min_velo = ?,
            min_cap = ?, min_muscu = ?, nb_seances = ?
        WHERE semaine_code = ?
        """,
        (vol_tot, min_nat, min_velo, min_cap, min_muscu, nb_s, sem_code),
    )

    return {
        "semaine_code": sem_code,
        "phase": phase_macro,
        "lundi": lundi_iso,
        "jours_preserves": [j for j in JOURS_SEMAINE_ORDRE if date_du_jour_semaine(lundi_cible, j) in dates_exclues],
        "volume_total_min": vol_tot,
        "nb_seances": nb_s,
    }