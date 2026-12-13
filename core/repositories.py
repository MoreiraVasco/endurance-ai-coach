"""
Requêtes de la base pour les coachs et le suivi : analyses des 8 dernières semaines, contexte du macro-planning,
données de la semaine et historique des plans pour le coach hebdomadaire, tableau de bord, suivi « Fait » des
séances du planning importé, archivage des semaines du macro-planning.

Profils et réglages : core/repo_profils.py. Séances réalisées et récupération : core/repo_activites.py.
"""
import json
import sqlite3
from datetime import datetime, timedelta

from core.repo_profils import get_profil_athlete
from core.utils import canoniser_discipline, date_du_jour_semaine, lundi_semaine_cible, sans_accents
from services.metrics_service import (
    calculer_acwr,
    calculer_decouplage_isole,
    calculer_ef_segments_z2,
    estimer_fc_repos_reference,
)


def get_analyses_macro_8_semaines(conn: sqlite3.Connection) -> dict:
    """Calcule les volumes/charges hebdomadaires sur 8 semaines, l'ACWR (7j/28j) et l'EF sur segments Z2 purs."""
    profil = get_profil_athlete(conn)
    plafond_z2 = profil["plafond_z2_bpm"]

    aujourd_hui = datetime.now().date()
    lundi_courant = aujourd_hui - timedelta(days=aujourd_hui.weekday())
    lundi_debut = lundi_courant - timedelta(days=49)

    semaines_map: dict[str, dict] = {}
    for i in range(8):
        lundi_sem = lundi_debut + timedelta(days=7 * i)
        cle = lundi_sem.strftime("%Y-%m-%d")
        num_sem = lundi_sem.isocalendar()[1]
        semaines_map[cle] = {
            "semaine_debut": cle,
            "label": f"S{num_sem} ({lundi_sem.strftime('%d/%m')})",
            "natation_km": 0.0,
            "velo_km": 0.0,
            "velo_heures": 0.0,
            "course_km": 0.0,
            "muscu_min": 0.0,
            "duree_totale_heures": 0.0,
            "charge_totale": 0.0,
            "nb_seances": 0,
        }

    rows = conn.execute(
        """
        SELECT date_act, nom_seance, sport, distance_km, duree_min,
               bpm_moy, puissance_moy, np_watts, training_load, courbe_json
        FROM activites
        WHERE date_act >= ?
        ORDER BY date_act ASC
        """,
        (lundi_debut.strftime("%Y-%m-%d"),),
    ).fetchall()

    ef_course = []
    ef_velo = []

    for r in rows:
        date_str = (r[0] or "")[:10]
        try:
            d_act = datetime.strptime(date_str, "%Y-%m-%d").date()
        except Exception:
            continue

        lundi_act = d_act - timedelta(days=d_act.weekday())
        cle_sem = lundi_act.strftime("%Y-%m-%d")
        if cle_sem not in semaines_map:
            continue

        nom_seance = r[1] or r[2] or ""
        sport = (r[2] or "").lower()
        dist_km = float(r[3] or 0.0)
        duree_min = float(r[4] or 0.0)
        bpm_moy = int(r[5] or 0)
        pwr_moy = int(r[6] or 0)
        np_w = int(r[7] or 0)
        load = float(r[8] or 0.0)
        courbe_pts = json.loads(r[9]) if r[9] else []

        bucket = semaines_map[cle_sem]
        bucket["nb_seances"] += 1
        bucket["duree_totale_heures"] = round(bucket["duree_totale_heures"] + duree_min / 60.0, 2)
        bucket["charge_totale"] = round(bucket["charge_totale"] + load, 1)

        if "swim" in sport or "nat" in sport:
            bucket["natation_km"] = round(bucket["natation_km"] + dist_km, 2)
        elif "cycl" in sport or "bik" in sport or "ride" in sport or "vel" in sport:
            bucket["velo_km"] = round(bucket["velo_km"] + dist_km, 2)
            bucket["velo_heures"] = round(bucket["velo_heures"] + duree_min / 60.0, 2)
            pwr_ref = np_w if np_w > 0 else pwr_moy
            ef_res = calculer_ef_segments_z2(
                courbe_pts, r[2], plafond_z2, duree_min, dist_km, bpm_moy, pwr_ref
            )
            if ef_res:
                ef_velo.append({
                    "date": date_str,
                    "titre": nom_seance,
                    **ef_res,
                })
        elif "run" in sport or "course" in sport:
            bucket["course_km"] = round(bucket["course_km"] + dist_km, 2)
            ef_res = calculer_ef_segments_z2(
                courbe_pts, r[2], plafond_z2, duree_min, dist_km, bpm_moy, 0
            )
            if ef_res:
                ef_course.append({
                    "date": date_str,
                    "titre": nom_seance,
                    **ef_res,
                })
        elif "strength" in sport or "musc" in sport:
            bucket["muscu_min"] = round(bucket["muscu_min"] + duree_min, 1)

    semaines_liste = list(semaines_map.values())

    def _evolution_pct(serie: list[dict]) -> float | None:
        if len(serie) < 2 or serie[0]["ef"] <= 0:
            return None
        return round(((serie[-1]["ef"] - serie[0]["ef"]) / serie[0]["ef"]) * 100.0, 1)

    return {
        "plafond_z2_bpm": plafond_z2,
        "acwr": calculer_acwr(conn),
        "semaines": semaines_liste,
        "ef_course_z2": ef_course,
        "ef_velo_z2": ef_velo,
        "ef_course_evolution_pct": _evolution_pct(ef_course),
        "ef_velo_evolution_pct": _evolution_pct(ef_velo),
    }


def get_contexte_macro_planning(conn: sqlite3.Connection, reference_date: str | None = None) -> dict:
    """
    Croise l'enveloppe macroscopique Excel avec le réalisé Garmin et l'ACWR.
    Transmet le squelette chiffré (jour, discipline, durée, distance, intensité) pour comparaison
    tout en masquant le détail des exercices afin d'éviter le recopiage brut, sauf celui des séances clés du bloc.
    """
    if not reference_date:
        reference_date = datetime.now().strftime("%Y-%m-%d")

    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()

        nb_semaines = cur.execute("SELECT COUNT(*) AS c FROM planning_macro_hebdo").fetchone()["c"]
        if nb_semaines == 0:
            return {"actif": False}

        meta_row = cur.execute(
            "SELECT fichier, date_import FROM planning_macro_meta WHERE id = 1"
        ).fetchone()
        fichier_source = meta_row["fichier"] if meta_row and meta_row["fichier"] else "Base SQLite de l'application"
        date_import = meta_row["date_import"] if meta_row and meta_row["date_import"] else ""

        lundi_cible = lundi_semaine_cible(reference_date)
        lundi_iso = lundi_cible.isoformat()
        dimanche_iso = (lundi_cible + timedelta(days=6)).isoformat()

        semaine_courante = cur.execute(
            """
            SELECT * FROM planning_macro_hebdo
            WHERE date_debut <= ? AND date_fin >= ?
            LIMIT 1
            """,
            (reference_date, reference_date),
        ).fetchone()

        semaines_suivantes = cur.execute(
            """
            SELECT * FROM planning_macro_hebdo
            WHERE date_debut > ?
            ORDER BY date_debut ASC
            LIMIT 3
            """,
            (lundi_iso,),
        ).fetchall()

        # Historique du cycle 3:1 : uniquement des semaines TERMINÉES avant la semaine cible,
        # issues du plan actif ou des plans précédents archivés lors d'un nouvel import.
        historique_4s = cur.execute(
            """
            SELECT semaine_code, date_debut, date_fin, phase, est_assimilation, volume_total_min
            FROM planning_macro_hebdo WHERE date_fin < ?
            UNION ALL
            SELECT semaine_code, date_debut, date_fin, phase, est_assimilation, volume_total_min
            FROM planning_macro_archive
            WHERE date_fin < ? AND date_debut NOT IN (SELECT date_debut FROM planning_macro_hebdo)
            ORDER BY date_debut DESC
            LIMIT 4
            """,
            (lundi_iso, lundi_iso),
        ).fetchall()

        comparatif_4s = []
        for s in historique_4s:
            realise = cur.execute(
                """
                SELECT COALESCE(SUM(duree_min), 0) AS min_tot,
                       COUNT(*) AS nb_act
                FROM activites
                WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) <= ?
                """,
                (s["date_debut"], s["date_fin"]),
            ).fetchone()

            prevu_min = s["volume_total_min"] or 0
            realise_min = int(round(realise["min_tot"] or 0))
            taux = round((realise_min / prevu_min) * 100, 1) if prevu_min > 0 else 0.0

            comparatif_4s.append({
                "semaine": s["semaine_code"],
                "dates": f"{s['date_debut']} au {s['date_fin']}",
                "date_debut": s["date_debut"],
                "date_fin": s["date_fin"],
                "phase": s["phase"],
                "est_assimilation": bool(s["est_assimilation"]),
                "prevu_min": prevu_min,
                "realise_min": realise_min,
                "taux_realisation_pct": taux,
            })

        # Semaines de charge consécutives (de la plus récente à la plus ancienne, sans trou dans le calendrier)
        semaines_charge_consecutives = 0
        debut_suivant = lundi_cible
        for item in comparatif_4s:
            try:
                fin_sem = datetime.strptime(item["date_fin"][:10], "%Y-%m-%d").date()
                debut_sem = datetime.strptime(item["date_debut"][:10], "%Y-%m-%d").date()
            except ValueError:
                break
            if (debut_suivant - fin_sem).days > 1:
                break
            phase_txt = sans_accents(item["phase"])
            est_allegee = item["est_assimilation"] or any(
                k in phase_txt for k in ("assim", "recup", "allege", "affut", "taper", "decharge")
            )
            if est_allegee or item["prevu_min"] <= 0 or item["taux_realisation_pct"] < 75:
                break
            semaines_charge_consecutives += 1
            debut_suivant = debut_sem

        semaine_cible_row = (
            cur.execute(
                "SELECT * FROM planning_macro_hebdo WHERE date_debut <= ? AND date_fin >= ? ORDER BY date_debut ASC LIMIT 1",
                (lundi_iso, lundi_iso),
            ).fetchone()
            or cur.execute(
                "SELECT * FROM planning_macro_hebdo WHERE date_debut <= ? AND date_fin >= ? ORDER BY date_debut ASC LIMIT 1",
                (dimanche_iso, lundi_iso),
            ).fetchone()
            or cur.execute(
                "SELECT * FROM planning_macro_hebdo WHERE date_debut > ? ORDER BY date_debut ASC LIMIT 1",
                (lundi_iso,),
            ).fetchone()
            or cur.execute(
                "SELECT * FROM planning_macro_hebdo ORDER BY date_debut DESC LIMIT 1"
            ).fetchone()
        )
        semaine_cible = dict(semaine_cible_row) if semaine_cible_row else None

        themes_intensite = []
        brick_prevu = False
        seances_reference_excel = []
        if semaine_cible:
            rows = cur.execute(
                """
                SELECT date_seance, jour, discipline, duree_min, distance_cible, intensite, contenu, statut_excel, moment
                FROM planning_macro_seances
                WHERE semaine_code = ?
                ORDER BY date_seance ASC, id ASC
                """,
                (semaine_cible["semaine_code"],),
            ).fetchall()
            for r in rows:
                intens = (r["intensite"] or "").strip()
                if intens and intens not in themes_intensite:
                    themes_intensite.append(intens)
                texte_bloc = f"{r['discipline']} {r['contenu']}".lower()
                if "brick" in texte_bloc or "enchaînement" in texte_bloc or "enchainement" in texte_bloc:
                    brick_prevu = True

                seances_reference_excel.append({
                    "date": r["date_seance"],
                    "jour": r["jour"],
                    "discipline": r["discipline"],
                    "duree_prevue_min": r["duree_min"],
                    "distance_prevue": r["distance_cible"],
                    "intensite_prevue": r["intensite"],
                    "statut": r["statut_excel"] or "À faire",
                    "moment": r["moment"] or "",
                    # Séance clé du thème du bloc : son contenu fait partie du plan, il doit rester le même
                    **({"contenu_prevu": r["contenu"]} if any(m in (r["contenu"] or "") for m in ("[Séance clé", "[Test")) else {}),
                })

        directives = []
        if semaine_cible:
            min_muscu = semaine_cible.get("min_muscu") or 0
            muscu_txt = f", Muscu ~{min_muscu} min" if min_muscu > 0 else ""
            if semaine_cible["est_assimilation"]:
                directives.append(
                    f"SEMAINE D'ASSIMILATION PROGRAMMÉE ({semaine_cible['semaine_code']} - {semaine_cible['phase']}) : "
                    f"plafonner le volume autour de {semaine_cible['volume_total_min']} min, "
                    "privilégier l'endurance Z1/Z2 et la technique sans bloc lactique dur."
                )
            elif semaines_charge_consecutives >= 3:
                directives.append(
                    f"ALERTE CYCLE 3:1 : {semaines_charge_consecutives} semaines de charge consécutives réalisées à ≥75 %. "
                    "Réduire le volume cible de 20 à 30 % par rapport à l'enveloppe Excel."
                )
            else:
                directives.append(
                    f"Cibler l'enveloppe de {semaine_cible['semaine_code']} ({semaine_cible['phase']}) : "
                    f"Natation ~{semaine_cible['min_natation']} min, Vélo ~{semaine_cible['min_velo']} min, "
                    f"CAP ~{semaine_cible['min_cap']} min{muscu_txt}. Suivre le thème du bloc quand il est donné, détailler chaque séance et justifier chaque maintien ou écart par rapport à seances_reference_excel."
                )

        return {
            "actif": True,
            "fichier_source": fichier_source,
            "date_import": date_import,
            "semaine_courante": dict(semaine_courante) if semaine_courante else None,
            "semaine_a_planifier": semaine_cible,
            "seances_reference_excel": seances_reference_excel,
            "themes_semaine_excel": themes_intensite,
            "brick_samedi_prevu": brick_prevu,
            "prochaines_semaines": [dict(r) for r in semaines_suivantes],
            "comparatif_4_semaines": list(reversed(comparatif_4s)),
            "semaines_charge_consecutives": semaines_charge_consecutives,
            "directives_arbitrage": directives,
        }
    finally:
        conn.row_factory = None


def get_donnees_semaine_coach(
    conn: sqlite3.Connection, reference_date: str | None = None
) -> tuple[list[dict], list[dict]]:
    """
    Séances et récupération des 7 derniers jours (fenêtre stricte : aucune séance plus ancienne
    n'est présentée comme récente ; l'inactivité est signalée via `derniere_seance` du contexte).
    """
    profil = get_profil_athlete(conn)
    plafond_z2 = profil["plafond_z2_bpm"]

    ref = datetime.strptime(reference_date[:10], "%Y-%m-%d") if reference_date else datetime.now()
    ref_iso = ref.strftime("%Y-%m-%d")
    date_limite = (ref - timedelta(days=7)).strftime("%Y-%m-%d")
    rows = conn.execute(
        """
        SELECT date_act, nom_seance, sport, distance_km, duree_min, bpm_moy, bpm_max,
               temps_z2_min, temps_z3_plus_min, decouplage_pct, puissance_moy, np_watts,
               variability_index, cadence_moy, te_aerobie, te_anaerobie, training_load,
               tss, denivele_pos, swolf, dynamiques_json, laps_json, zones_fc_json, courbe_json
        FROM activites
        WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) <= ?
        ORDER BY date_act ASC
        """,
        (date_limite, ref_iso),
    ).fetchall()

    physio_rows = conn.execute(
        """
        SELECT date_jour, hrv_nuit, fc_repos, score_sommeil, training_readiness, body_battery
        FROM etat_physiologique
        WHERE date_jour >= ? AND date_jour <= ?
        ORDER BY date_jour DESC LIMIT 7
        """,
        (date_limite, ref_iso),
    ).fetchall()

    donnees_semaine = []
    for r in rows:
        courbe_pts = json.loads(r[23]) if r[23] else []
        decouplage_isole = calculer_decouplage_isole(courbe_pts, r[2], plafond_z2)
        pwr_ref = int(r[11] or 0) if int(r[11] or 0) > 0 else int(r[10] or 0)
        ef_z2 = calculer_ef_segments_z2(
            courbe_pts, r[2], plafond_z2, float(r[4] or 0.0), float(r[3] or 0.0), int(r[5] or 0), pwr_ref
        )
        donnees_semaine.append({
            "date": r[0],
            "titre": r[1],
            "sport": r[2],
            "distance_km": r[3],
            "duree_min": r[4],
            "bpm_moy": r[5],
            "bpm_max": r[6],
            "min_en_zone_2": r[7],
            "min_au_dessus_z2": r[8],
            "decouplage_cardiaque_pct": r[9],
            "decouplage_isole_hors_10min_echauffement": decouplage_isole,
            "ef_segments_z2": ef_z2,
            "puissance_moy_w": r[10],
            "normalized_power_w": r[11],
            "variability_index": r[12],
            "cadence_moy": r[13],
            "te_aerobie": r[14],
            "te_anaerobie": r[15],
            "training_load": r[16],
            "tss": r[17],
            "denivele_pos_m": r[18],
            "swolf": r[19],
            "dynamiques_biomecaniques": json.loads(r[20]) if r[20] else {},
            "tours_splits": json.loads(r[21]) if r[21] else [],
            "zones_fc_garmin": json.loads(r[22]) if r[22] else [],
        })

    recuperation_semaine = [
        {
            "date": p[0],
            "hrv_nuit_ms": p[1],
            "fc_repos_bpm": p[2],
            # Nuit mesurée (HRV ou sommeil ce jour-là) : sinon la FC de repos vient d'un relevé de journée
            "mesure_de_nuit": p[1] is not None or p[3] is not None,
            "score_sommeil": p[3],
            "training_readiness": p[4],
            "body_battery": p[5],
        }
        for p in physio_rows
    ]

    return donnees_semaine, recuperation_semaine


def _resoudre_date_plan(date_gen_str: str, jour_fr: str) -> str:
    """Associe chaque jour d'un plan enregistré à sa date ISO exacte (même règle que la génération)."""
    try:
        date_ref = datetime.strptime(date_gen_str[:10], "%Y-%m-%d").date()
    except Exception:
        date_ref = datetime.now().date()
    return date_du_jour_semaine(lundi_semaine_cible(date_ref), jour_fr)


def get_historique_plans_coach(conn: sqlite3.Connection, limit: int = 3) -> list[dict]:
    """Récupère les derniers plans proposés pour comparaison et périodisation."""
    rows = conn.execute(
        "SELECT date_generation, contenu_json FROM coach_rapports ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    rows.reverse()

    historique = []
    for date_gen, contenu_str in rows:
        try:
            plan = json.loads(contenu_str)
        except Exception:
            continue

        seances_epurees = []
        for s in plan.get("programme_semaine_suivante", []):
            seances_epurees.append({
                "date_prevue": s.get("date_iso") or _resoudre_date_plan(date_gen, s.get("jour", "")),
                "jour": s.get("jour"),
                "discipline": s.get("discipline"),
                "volume": s.get("volume"),
                "intensite": s.get("intensite"),
                "cible_cardio_allure": s.get("cible_cardio_allure"),
                "consignes": s.get("consignes"),
            })

        entree = {
            "genere_le": date_gen,
            "bilan_precedent": plan.get("bilan_semaine", ""),
            "ajustements_precedents": plan.get("ajustements_cles", []),
            "seances_prevues": seances_epurees,
        }
        if plan.get("etat_forme_declare"):
            # État de forme déclaré par l'athlète pour ce plan (ex. blessure en cours) : suivi d'une semaine à l'autre
            entree["etat_forme_declare"] = plan["etat_forme_declare"]
        historique.append(entree)

    return historique


def sauvegarder_rapport_coach(conn: sqlite3.Connection, json_valide: str) -> None:
    conn.execute(
        "INSERT INTO coach_rapports (date_generation, contenu_json) VALUES (?, ?)",
        (datetime.now().strftime("%Y-%m-%d %H:%M"), json_valide),
    )


def get_donnees_dashboard(conn: sqlite3.Connection) -> tuple[list, tuple | None, dict | None]:
    acts = conn.execute(
        """
        SELECT date_act, sport, distance_km, duree_min, bpm_moy, bpm_max,
               temps_z2_min, temps_z3_plus_min, decouplage_pct, puissance_moy,
               cadence_moy, te_aerobie, activity_id, training_load, np_watts, denivele_pos,
               source_donnees
        FROM activites ORDER BY date_act DESC LIMIT 15
        """
    ).fetchall()

    rapport = conn.execute(
        "SELECT date_generation, contenu_json FROM coach_rapports ORDER BY id DESC LIMIT 1"
    ).fetchone()

    physio_rows = conn.execute(
        """
        SELECT date_jour, hrv_nuit, fc_repos, score_sommeil, training_readiness, body_battery
        FROM etat_physiologique ORDER BY date_jour DESC LIMIT 7
        """
    ).fetchall()

    physio = None
    if physio_rows:
        def dernier_valide(idx: int):
            for r in physio_rows:
                if r[idx] is not None:
                    return r[idx]
            return None

        ligne_fc = next((r for r in physio_rows if r[2] is not None), None)
        reference = estimer_fc_repos_reference(conn)
        physio = {
            "date": physio_rows[0][0],
            "hrv_nuit": dernier_valide(1),
            "fc_repos": dernier_valide(2),
            "fc_repos_date": ligne_fc[0] if ligne_fc else None,
            "fc_repos_de_nuit": bool(ligne_fc and (ligne_fc[1] is not None or ligne_fc[3] is not None)),
            "fc_repos_reference": reference["fc_repos_bpm"] if reference["nb_releves"] else None,
            "fc_repos_reference_methode": reference["methode"],
            "score_sommeil": dernier_valide(3),
            "training_readiness": dernier_valide(4),
            "body_battery": dernier_valide(5),
        }

    return acts, rapport, physio


def maj_seance_excel(
    conn: sqlite3.Connection,
    seance_id: int,
    statut_excel: str | None = None,
    rpe_reel: str | None = None,
    notes: str | None = None,
) -> bool:
    """Met à jour le statut, le RPE réel ou les notes d'une séance du planning Excel."""
    row = conn.execute(
        "SELECT statut_excel, rpe_reel, notes FROM planning_macro_seances WHERE id = ?",
        (seance_id,),
    ).fetchone()
    if not row:
        return False

    nouveau_statut = statut_excel.strip() if statut_excel is not None else (row[0] or "À faire")
    nouveau_rpe = rpe_reel.strip() if rpe_reel is not None else row[1]
    nouvelles_notes = notes.strip() if notes is not None else row[2]

    conn.execute(
        """
        UPDATE planning_macro_seances
        SET statut_excel = ?, rpe_reel = ?, notes = ?
        WHERE id = ?
        """,
        (nouveau_statut, nouveau_rpe, nouvelles_notes, seance_id),
    )
    return True


# ==============================================================================
# SUIVI AUTOMATIQUE DU RÉALISÉ & ARCHIVE DES SEMAINES PLANIFIÉES
# ==============================================================================

_COMPATIBILITES_REALISE = {
    "brick": {"velo", "course"},
    "competition": {"natation", "velo", "course"},
}


def _est_statut_a_faire(statut: str | None) -> bool:
    return sans_accents(statut or "") in ("", "a faire")


def marquer_seances_realisees(
    conn: sqlite3.Connection, date_ref: str | None = None, jours_recul: int = 21
) -> int:
    """
    Passe à 'Fait' les séances du planning macro encore « À faire » pour lesquelles une activité
    (Garmin ou saisie manuelle) de la même discipline existe le même jour, et mémorise l'activité liée.
    Une activité ne valide qu'une seule séance et une séance déjà liée n'est jamais revalidée :
    la fonction est idempotente et respecte un statut modifié à la main.
    """
    fin = datetime.strptime(date_ref[:10], "%Y-%m-%d").date() if date_ref else datetime.now().date()
    debut = fin - timedelta(days=max(0, int(jours_recul)))

    seances = [
        r
        for r in conn.execute(
            """
            SELECT id, date_seance, discipline, statut_excel
            FROM planning_macro_seances
            WHERE date_seance >= ? AND date_seance <= ? AND activity_id_lie IS NULL
            ORDER BY date_seance ASC, id ASC
            """,
            (debut.isoformat(), fin.isoformat()),
        ).fetchall()
        if _est_statut_a_faire(r[3])
    ]
    if not seances:
        return 0

    deja_liees = {
        r[0]
        for r in conn.execute(
            "SELECT activity_id_lie FROM planning_macro_seances WHERE activity_id_lie IS NOT NULL"
        ).fetchall()
    }
    disponibles: dict[str, list[tuple[str, str]]] = {}
    for act_id, jour_act, sport in conn.execute(
        """
        SELECT activity_id, substr(date_act, 1, 10), sport
        FROM activites
        WHERE substr(date_act, 1, 10) >= ? AND substr(date_act, 1, 10) <= ?
        ORDER BY date_act ASC
        """,
        (debut.isoformat(), fin.isoformat()),
    ).fetchall():
        if act_id not in deja_liees:
            disponibles.setdefault(jour_act, []).append((act_id, canoniser_discipline(sport)))

    nb_validees = 0
    for seance_id, date_seance, discipline, _ in seances:
        dc = canoniser_discipline(discipline)
        if dc in ("repos", "autre"):
            continue
        compatibles = _COMPATIBILITES_REALISE.get(dc, {dc})
        candidates = disponibles.get(date_seance, [])
        activite = next((a for a in candidates if a[1] in compatibles), None)
        if not activite:
            continue
        candidates.remove(activite)
        conn.execute(
            "UPDATE planning_macro_seances SET statut_excel = 'Fait', activity_id_lie = ? WHERE id = ?",
            (activite[0], seance_id),
        )
        nb_validees += 1
    return nb_validees


def delier_seances_activite(conn: sqlite3.Connection, activity_id: str) -> int:
    """Quand une activité est supprimée, les séances qu'elle avait validées repassent « À faire »."""
    cur = conn.execute(
        """
        UPDATE planning_macro_seances
        SET statut_excel = CASE WHEN statut_excel = 'Fait' THEN 'À faire' ELSE statut_excel END,
            activity_id_lie = NULL
        WHERE activity_id_lie = ?
        """,
        (activity_id,),
    )
    return cur.rowcount


def archiver_semaines_macro(conn: sqlite3.Connection, date_ref: str | None = None) -> int:
    """
    Copie dans planning_macro_archive les semaines du plan actuel déjà commencées, avant qu'un nouvel
    import ne les remplace : l'historique prévu/réalisé (alerte cycle 3:1) survit au changement de plan.
    """
    limite = (date_ref or datetime.now().strftime("%Y-%m-%d"))[:10]
    meta = conn.execute("SELECT fichier FROM planning_macro_meta WHERE id = 1").fetchone()
    fichier = meta[0] if meta and meta[0] else ""
    cur = conn.execute(
        """
        INSERT OR REPLACE INTO planning_macro_archive (
            date_debut, semaine_code, date_fin, phase, est_assimilation, volume_total_min,
            min_natation, min_velo, min_cap, min_muscu, nb_seances, fichier_source, date_archivage
        )
        SELECT date_debut, semaine_code, date_fin, phase, est_assimilation, volume_total_min,
               min_natation, min_velo, min_cap, min_muscu, nb_seances, ?, ?
        FROM planning_macro_hebdo
        WHERE date_debut <= ?
        """,
        (fichier, datetime.now().strftime("%Y-%m-%d %H:%M"), limite),
    )
    return cur.rowcount
