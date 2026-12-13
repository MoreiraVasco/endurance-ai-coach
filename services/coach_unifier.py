"""
Contexte commun aux deux coachs : cadre du profil d'entraînement (quotas, jours fixes, règles, objectifs) mis en
forme pour les prompts, contexte athlète unifié (seuils, historique, récupération, semaine à planifier, macro-planning)
et report du plan hebdomadaire validé dans la semaine correspondante du macro-planning.

Les autres briques des coachs sont dans leurs propres modules : ia_client (appels à l'IA choisie), garde_fous et
garde_fous_charge (validation des séances), objectifs_intermediaires, regles_profil, seances_outils.
"""
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from core.database import JOURS_SEMAINE_ORDRE, calculer_echeance_et_phase
from core.repositories import (
    get_analyses_macro_8_semaines,
    get_contexte_macro_planning,
    get_donnees_semaine_coach,
    get_historique_plans_coach,
)
from core.repo_profils import get_profil_athlete, get_profil_entrainement_actif, get_profil_entrainement_par_id
from core.utils import (
    canoniser_discipline,
    date_du_jour_semaine,
    index_jour_fr,
    jours_ecoules_semaine,
    lundi_semaine_cible,
    parse_duree_min_tolerante,
)
from services.garde_fous_charge import DISCIPLINES_VOLUME_ENDURANCE
from services.metrics_service import estimer_fc_repos_reference
from services.moments_journee import normaliser_moment_seance
from services.objectifs_intermediaires import formater_objectifs_intermediaires
from services.regles_profil import (
    LIBELLES_REGLES_AGENCEMENT,
    QUOTAS_DISCIPLINES,
    _ligne_quota,
    extraire_flags_profil,
    lignes_jours_fixes,
    moments_jours_fixes,
    normaliser_jour_fr,
)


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

    lignes_jf = [f"     * {ligne}" for ligne in lignes_jours_fixes(p)]
    if moments_jours_fixes(p):
        lignes_jf.append(
            "     * Le moment entre parenthèses (matin, midi, soir) est imposé : l'application l'inscrit sur la séance. "
            "Tiens-en compte pour la récupération entre deux séances rapprochées (ex. soir puis lendemain matin) et pour "
            "la nutrition (petit-déjeuner, déjeuner ou dîner). Deux séances du même jour à des moments différents sont "
            "deux séances séparées, pas un enchaînement ; au même moment, elles se font à la suite."
        )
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

    cadre = f"""CADRE UNIFIÉ DU PROFIL D'ENTRAÎNEMENT ACTIF (« {nom_profil} ») :
1. COMPÉTITION & PÉRIODISATION :
   - Épreuve : {nom_comp} — Format : {format_epreuve}
   - {ligne_echeance}
   - Objectif principal : {obj_principal} | Chrono cible : {obj_chrono}

2. VOLUME HEBDOMADAIRE, QUOTAS & SORTIES LONGUES :
   - Volume cible de référence : {vol_h} h / semaine (~{vol_min} min), renfo compris : c'est le volume du pic de la préparation. Le macro-planning suit la structure de saison calculée par l'application (cycles de 3 semaines de charge + 1 semaine allégée à -30 %, hausse de +8 % au plus d'une semaine de charge à la suivante, affûtage avant la course) ; la charge reste modulée selon l'ACWR et la récupération.
   - Contrôles automatiques de l'application sur tes séances (plafonds de sécurité : en dessous, planifie librement la charge adaptée à l'athlète) : volume d'endurance (natation + vélo + course à pied) au plus 10 % au-dessus du volume prévu de la semaine (semaine du macro-planning, sinon volume cible) — au-delà, les séances d'endurance les plus longues sont raccourcies ; pour le macro-planning, une semaine à plus de 5 % sous son volume prévu est complétée en allongeant ses séances faciles d'endurance (d'un quart au plus chacune, 15 % en course à pied) ; au plus 2 séances intenses de vélo ou de course à pied (seuil, VMA, Z4-Z5) par semaine en base, reprise, assimilation ou affûtage, 3 dans les autres phases, et jamais deux jours intenses de suite — une séance en trop devient facile. La natation, le tempo (Z3) et l'allure longue distance ne comptent pas comme intenses.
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
    bloc_objectifs = formater_objectifs_intermediaires(p)
    return f"{cadre}\n\n{bloc_objectifs}" if bloc_objectifs else cadre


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
    minutes_endurance_passees = 0.0
    if jours_passes:
        for sport_r, duree_r in conn.execute(
            "SELECT sport, duree_min FROM activites WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) < ?",
            (lundi_cible.isoformat(), ref_iso),
        ).fetchall():
            dc_r = canoniser_discipline(sport_r)
            if dc_r in QUOTAS_DISCIPLINES:
                realise_jours_passes[dc_r] = realise_jours_passes.get(dc_r, 0) + 1
            if dc_r in DISCIPLINES_VOLUME_ENDURANCE:
                minutes_endurance_passees += float(duree_r or 0.0)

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
    if jours_passes:
        semaine_a_planifier["minutes_endurance_deja_realisees"] = int(round(minutes_endurance_passees))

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
            "moments_fixes": profil_ent["moments_fixes"],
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
                statut_excel, rpe_reel, notes, moment
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                normaliser_moment_seance(s.get("moment")),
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