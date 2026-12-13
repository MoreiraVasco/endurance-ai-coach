from datetime import date, timedelta
from io import BytesIO
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.database import JOURS_SEMAINE_ORDRE
from services.gemini_macro_planner import MacroPlanPayload
from services.regles_profil import lignes_jours_fixes
from services.structure_saison import (
    BAISSE_SEMAINE_ALLEGEE_PCT,
    HAUSSE_MAX_SEMAINE_CHARGE_PCT,
    LIBELLES_MONTEE,
    resume_structure,
)


def _ventiler_minutes_jour(discipline: str, duree_min: int) -> tuple[int, int, int, int]:
    """Ventile la durée d'une séance en (natation, vélo, cap, muscu) en minutes."""
    disc = (discipline or "").lower()
    dur = max(0, int(duree_min or 0))
    if "repos" in disc or dur == 0:
        return 0, 0, 0, 0
    if "compétition" in disc or "competition" in disc:
        b = int(round(dur * 0.55))
        r = int(round(dur * 0.35))
        s = max(0, dur - b - r)
        return s, b, r, 0
    if "brick" in disc or ("vélo" in disc and ("course" in disc or "cap" in disc)):
        b = int(round(dur * 0.72))
        r = dur - b
        return 0, b, r, 0
    if any(k in disc for k in ("nat", "swim", "piscine")):
        return dur, 0, 0, 0
    if any(k in disc for k in ("vélo", "velo", "cycl", "bike", "home")):
        return 0, dur, 0, 0
    if any(k in disc for k in ("course", "cap", "run", "footing")):
        return 0, 0, dur, 0
    if any(k in disc for k in ("musc", "renf", "ppg", "gainage")):
        return 0, 0, 0, dur
    return 0, 0, 0, 0


def _duree_h(minutes: Any) -> str:
    m = max(0, int(minutes or 0))
    return f"{m // 60}h{m % 60:02d}" if m >= 60 else f"{m} min"


def _ligne_depart(depart: dict[str, Any]) -> list[str]:
    """Ligne « Départ du plan (S01) » des repères : semaine de charge réelle retenue par l'app et S01 générée."""
    lundi = date.fromisoformat(str(depart.get("semaine_du"))[:10])
    detail = (
        f"Dernière semaine de charge réelle (hors semaine allégée et semaine en cours) : semaine du {lundi:%d/%m}, "
        f"{_duree_h(depart.get('endurance_min'))} de natation + vélo + course"
        + (f" + {_duree_h(depart.get('renfo_min'))} de renfo" if depart.get("renfo_min") else "")
        + f" ; plus longues séances : vélo {_duree_h(depart.get('sortie_longue_velo_min'))}, "
        f"course {_duree_h(depart.get('sortie_longue_course_min'))}"
    )
    if depart.get("plafonnee"):
        detail += f" (repère plafonné à 1,3 × la moyenne des {depart.get('semaines_examinees')} dernières semaines)"
    s01 = depart.get("s01") or {}
    bilan = (
        f"S01 prévue : {_duree_h(s01.get('endurance_min'))} de natation + vélo + course, vélo long "
        f"{_duree_h(s01.get('sortie_longue_velo_min'))}, course longue {_duree_h(s01.get('sortie_longue_course_min'))}"
        if s01
        else "-"
    )
    vise = s01.get("vise_endurance_min") or depart.get("cible_s01_endurance_min")
    return ["Départ du plan (S01)", f"{_duree_h(vise)} visées", detail, bilan]


def build_macro_plan_xlsx(plan: MacroPlanPayload, context: dict[str, Any]) -> BytesIO:
    """
    Génère un classeur .xlsx multi-onglets prêt à être importé en base (data_only=True)
    et affiché dans l'interface :
    1. Planning_Quotidien : séances jour par jour
    2. Macro_Hebdo : synthèse hebdomadaire avec valeurs numériques pré-calculées
    3. Reperes_Objectifs : profil actif, seuils physiologiques et calibrage Garmin 28j
    4. Baseline_Garmin_28j : données brutes détaillées du contexte d'entrée
    """
    wb = openpyxl.Workbook()

    header_fill = PatternFill(start_color="1F3A52", end_color="1F3A52", fill_type="solid")
    sub_fill = PatternFill(start_color="EBF1F6", end_color="EBF1F6", fill_type="solid")
    recov_fill = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
    race_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    repos_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True)
    regular_font = Font(name="Calibri", size=10)
    thin_border = Border(
        left=Side(style="thin", color="D0D7DE"),
        right=Side(style="thin", color="D0D7DE"),
        top=Side(style="thin", color="D0D7DE"),
        bottom=Side(style="thin", color="D0D7DE"),
    )

    # =========================================================================
    # ONGLET 1 : PLANNING QUOTIDIEN (compatible avec l'onglet Programme Excel)
    # =========================================================================
    ws_daily = wb.active
    ws_daily.title = "Planning_Quotidien"
    ws_daily.freeze_panes = "A4"

    ws_daily["A1"] = plan.plan_title
    ws_daily["A1"].font = Font(name="Calibri", size=14, bold=True, color="1F3A52")
    # La stratégie (texte libre) est écrite dans « Reperes_Objectifs » : une phrase contenant
    # « semaines » ou « volume » ici était confondue avec la ligne d'en-tête lors du réimport.
    ws_daily["A2"] = f"Généré le {date.today().strftime('%d/%m/%Y')} — stratégie détaillée dans l'onglet Reperes_Objectifs"
    ws_daily["A2"].font = Font(name="Calibri", size=10, italic=True)

    headers_daily = [
        "Semaine",
        "Date",
        "Jour",
        "Phase",
        "Discipline",
        "Durée (min)",
        "Distance cible",
        "Intensité",
        "Contenu détaillé",
        "Nutrition / Consignes",
        "Statut",
        "Moment",
    ]
    ws_daily.append(headers_daily)

    for col_idx in range(1, len(headers_daily) + 1):
        cell = ws_daily.cell(row=3, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    ws_daily.row_dimensions[3].height = 26

    row_cursor = 4
    totaux_par_semaine: dict[int, dict[str, int]] = {}

    for w in plan.weeks:
        sem_code = f"S{w.week_number:02d}"
        lundi_dt = date.fromisoformat(w.start_date)
        jours_liste = w.days if w.days else []

        s_nat = s_velo = s_cap = s_muscu = s_nb = 0

        jours_map_offset = {j: idx for idx, j in enumerate(JOURS_SEMAINE_ORDRE)}
        for d_idx, day_item in enumerate(jours_liste):
            jour_nom = day_item.jour or JOURS_SEMAINE_ORDRE[min(d_idx, 6)]
            offset_j = jours_map_offset.get(jour_nom, min(d_idx, 6))
            date_seance = (lundi_dt + timedelta(days=offset_j)).isoformat()
            disc_txt = day_item.discipline or "Repos"
            est_repos = "repos" in disc_txt.lower()
            est_comp = "compétition" in disc_txt.lower() or "competition" in disc_txt.lower()
            duree_val = 0 if est_repos else max(0, int(day_item.duree_min or 0))

            if not est_repos and duree_val > 0:
                s_nb += 1
                dn, dv, dc, dm = _ventiler_minutes_jour(disc_txt, duree_val)
                s_nat += dn
                s_velo += dv
                s_cap += dc
                s_muscu += dm

            ws_daily.append([
                sem_code,
                date_seance,
                jour_nom,
                w.phase,
                disc_txt,
                duree_val,
                day_item.distance_cible or "-",
                day_item.intensite or "-",
                day_item.contenu or "",
                day_item.nutrition_consigne or w.focus_nutrition or "",
                "À faire",
                day_item.moment.capitalize(),
            ])
            ws_daily.row_dimensions[row_cursor].height = 38 if not est_repos else 22

            for c in range(1, len(headers_daily) + 1):
                cell = ws_daily.cell(row=row_cursor, column=c)
                cell.font = bold_font if est_comp else regular_font
                cell.border = thin_border
                if est_comp:
                    cell.fill = race_fill
                elif est_repos:
                    cell.fill = repos_fill
                elif w.is_recovery_week:
                    cell.fill = recov_fill
                cell.alignment = Alignment(
                    horizontal="center" if c in (1, 2, 3, 5, 6, 7, 11, 12) else "left",
                    vertical="center",
                    wrap_text=True,
                )
            row_cursor += 1

        if s_nb == 0:
            s_nat = int(w.swim_minutes or 0)
            s_velo = int(w.bike_minutes or 0)
            s_cap = int(w.run_minutes or 0)
            s_muscu = int(w.strength_minutes or 0)
            s_nb = int((w.swim_sessions or 0) + (w.bike_sessions or 0) + (w.run_sessions or 0))

        totaux_par_semaine[w.week_number] = {
            "nat": s_nat,
            "velo": s_velo,
            "cap": s_cap,
            "muscu": s_muscu,
            "total": s_nat + s_velo + s_cap + s_muscu,
            "nb_seances": s_nb,
        }

    # =========================================================================
    # ONGLET 2 : MACRO HEBDO (valeurs numériques exactes compatibles data_only)
    # =========================================================================
    ws_macro = wb.create_sheet(title="Macro_Hebdo")
    ws_macro.freeze_panes = "A4"

    ws_macro["A1"] = f"{plan.plan_title} — Synthèse Hebdomadaire"
    ws_macro["A1"].font = Font(name="Calibri", size=13, bold=True, color="1F3A52")
    ws_macro["A2"] = "Volumes calibrés sur le profil actif et l'historique Garmin des 28 derniers jours"
    ws_macro["A2"].font = Font(name="Calibri", size=10, italic=True)

    headers_macro = [
        "Semaine",
        "Date début",
        "Date fin",
        "Phase",
        "Assimilation",
        "Volume total (min)",
        "Natation (min)",
        "Vélo (min)",
        "CAP (min)",
        "Muscu (min)",
        "Nb séances",
        "Total Heures",
        "TSS Cible",
        "Enchaînement (Brick)",
        "Focus Nutrition & Justification IA",
        "Volume visé app (min)",
    ]
    ws_macro.append(headers_macro)
    structure = plan.structure_saison or {}
    vises = {s["semaine"]: s["volume_total_min"] for s in structure.get("semaines") or []}

    for col_idx in range(1, len(headers_macro) + 1):
        cell = ws_macro.cell(row=3, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    ws_macro.row_dimensions[3].height = 28

    start_row = 4
    sum_tot = sum_nat = sum_velo = sum_cap = sum_muscu = sum_seances = sum_tss = sum_vise = 0

    for idx, w in enumerate(plan.weeks):
        r = start_row + idx
        lundi_dt = date.fromisoformat(w.start_date)
        dimanche_str = (lundi_dt + timedelta(days=6)).isoformat()

        t_sem = totaux_par_semaine.get(w.week_number, {})
        nat_min = t_sem.get("nat", int(w.swim_minutes or 0))
        velo_min = t_sem.get("velo", int(w.bike_minutes or 0))
        cap_min = t_sem.get("cap", int(w.run_minutes or 0))
        muscu_min = t_sem.get("muscu", int(w.strength_minutes or 0))
        tot_min = nat_min + velo_min + cap_min + muscu_min
        nb_seances = t_sem.get("nb_seances", 0)
        tot_heures = round(tot_min / 60.0, 1)
        tss_cible = int(w.target_tss or 0)

        sum_tot += tot_min
        sum_nat += nat_min
        sum_velo += velo_min
        sum_cap += cap_min
        sum_muscu += muscu_min
        sum_seances += nb_seances
        sum_tss += tss_cible
        vise = vises.get(w.week_number)
        sum_vise += vise or 0

        note_complete = f"{w.focus_nutrition} | {w.coach_rationale}".strip(" |")
        ws_macro.append([
            f"S{w.week_number:02d}",
            w.start_date,
            dimanche_str,
            w.phase,
            "Oui" if w.is_recovery_week else "Non",
            tot_min,
            nat_min,
            velo_min,
            cap_min,
            muscu_min,
            nb_seances,
            tot_heures,
            tss_cible,
            w.brick_session or "Aucune",
            note_complete,
            vise if vise is not None else "-",
        ])
        ws_macro.row_dimensions[r].height = 38

        est_comp_sem = "compétition" in (w.phase or "").lower()
        for c in range(1, len(headers_macro) + 1):
            cell = ws_macro.cell(row=r, column=c)
            cell.font = bold_font if est_comp_sem else regular_font
            cell.border = thin_border
            if est_comp_sem:
                cell.fill = race_fill
            elif w.is_recovery_week:
                cell.fill = recov_fill
            if c in (1, 2, 3, 4, 5):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif c in (6, 7, 8, 9, 10, 11, 12, 13, 16):
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            if c == 12:
                cell.number_format = "0.0"

    total_row = start_row + len(plan.weeks)
    ws_macro.append([
        "TOTAL",
        "",
        "",
        f"{len(plan.weeks)} semaines",
        "",
        sum_tot,
        sum_nat,
        sum_velo,
        sum_cap,
        sum_muscu,
        sum_seances,
        round(sum_tot / 60.0, 1),
        sum_tss,
        "",
        "Cumul global sur l'ensemble du macro-planning IA",
        sum_vise if vises else "-",
    ])
    for c in range(1, len(headers_macro) + 1):
        cell = ws_macro.cell(row=total_row, column=c)
        cell.fill = sub_fill
        cell.border = thin_border
        cell.font = bold_font
        if c in (6, 7, 8, 9, 10, 11, 12, 13, 16):
            cell.alignment = Alignment(horizontal="right", vertical="center")
            if c == 12:
                cell.number_format = "0.0"
        elif c == 1:
            cell.alignment = Alignment(horizontal="center", vertical="center")

    # =========================================================================
    # ONGLET 3 : REPÈRES & OBJECTIFS (affiché dans l'onglet web Repères & Nutrition)
    # =========================================================================
    ws_rep = wb.create_sheet(title="Reperes_Objectifs")
    profil = context.get("profil_entrainement_actif") or {}
    seuils = context.get("seuils_physiologiques") or {}
    garmin_28j = context.get("historique_garmin_28j") or {}
    echeance = profil.get("echeance") or {}
    quotas = profil.get("quotas_hebdo") or {}
    depart = plan.reference_depart or {}
    resume = resume_structure(structure) if structure else None

    ws_rep.append(["Profil & Objectif Compétition"])
    ws_rep.cell(row=ws_rep.max_row, column=1).font = bold_font
    ws_rep.append(["Paramètre", "Valeur", "Détail / Plafond", "Impact Programmation"])
    for c in range(1, 5):
        cell = ws_rep.cell(row=ws_rep.max_row, column=c)
        cell.fill = header_fill
        cell.font = header_font
        cell.border = thin_border

    lignes_rep_1 = [
        [
            "Compétition cible",
            profil.get("nom_competition") or "-",
            profil.get("format_epreuve") or "-",
            f"Date cible : {profil.get('date_competition') or 'Non fixée'}",
        ],
        [
            "Objectif principal",
            profil.get("objectif_principal") or "-",
            f"Chrono cible : {profil.get('objectif_chrono') or '-'}",
            f"Phase actuelle : {echeance.get('phase_periodisation') or '-'}",
        ],
        [
            "Volume hebdo cible",
            f"{profil.get('volume_hebdo_cible_h', 0)} h (renfo compris)",
            f"Quotas : {quotas.get('natation')} Nat / {quotas.get('velo')} Vélo / {quotas.get('course')} CAP / {quotas.get('renfo')} Renfo",
            (
                f"Volume du pic de la préparation ; {resume['montee']}"
                if resume
                else "Convergence progressive depuis la dernière semaine de charge réelle "
                f"(+{HAUSSE_MAX_SEMAINE_CHARGE_PCT} % max d'une semaine de charge à la suivante)"
                if depart
                else "Convergence progressive depuis la charge Garmin 28j"
            ),
        ],
        *(
            [[
                "Structure de saison (app)",
                f"Montée {LIBELLES_MONTEE.get(structure.get('mode_montee'), '-')}",
                resume["reperes"] or "-",
                "Calculée par l'application : phase, semaine allégée et volume visé (renfo compris) de chaque semaine, "
                "colonne « Volume visé app (min) » de Macro_Hebdo ; une semaine à plus de 5 % sous ce volume est "
                "complétée en allongeant ses séances faciles",
            ]]
            if resume
            else []
        ),
        [
            "Plafonds sorties longues",
            f"Vélo max : {profil.get('duree_max_sortie_longue_velo_min', 0)} min",
            f"CAP max : {profil.get('distance_max_sortie_longue_cap_km', 0)} km",
            f"Progression par mésocycles 3+1 avec semaine allégée (-{BAISSE_SEMAINE_ALLEGEE_PCT} %)",
        ],
        [
            "Jours fixes & Repos",
            " ; ".join(lignes_jours_fixes(profil)) or "Aucun jour fixe",
            f"Repos : {', '.join(profil.get('jours_repos') or []) or 'Aucun'}",
            f"Matériel : {profil.get('materiel_disponible') or '-'}",
        ],
        [
            "Consignes spécifiques",
            profil.get("consignes_specifiques") or "Aucune consigne spécifique.",
            "-",
            "Intégré dans les consignes nutritionnelles et séances clés",
        ],
    ]
    for row_r in lignes_rep_1:
        ws_rep.append(row_r)
        for c in range(1, 5):
            cell = ws_rep.cell(row=ws_rep.max_row, column=c)
            cell.font = regular_font
            cell.border = thin_border
            cell.alignment = Alignment(vertical="center", wrap_text=True)

    ws_rep.append([])
    ws_rep.append(["Seuils Physiologiques & Calibrage Garmin 28j"])
    ws_rep.cell(row=ws_rep.max_row, column=1).font = bold_font
    ws_rep.append(["Indicateur", "Valeur", "Référence / Zone", "Impact IA"])
    for c in range(1, 5):
        cell = ws_rep.cell(row=ws_rep.max_row, column=c)
        cell.fill = header_fill
        cell.font = header_font
        cell.border = thin_border

    lignes_rep_2 = [
        [
            "Plafond cardiaque Z2",
            f"<= {seuils.get('plafond_z2_bpm', 149)} BPM",
            f"Temps en Z2 (28j) : {garmin_28j.get('pct_temps_zone_2', '-')}%",
            "Endurance fondamentale strictement sous ce plafond",
        ],
        [
            "FTP Vélo & Poids",
            f"{seuils.get('ftp_velo_w', '-')} W",
            f"Poids : {seuils.get('poids_kg', '-')} kg",
            "Calibrage des intensités Z2, Tempo et Seuil vélo",
        ],
        [
            "Seuil CAP & CSS Natation",
            f"CAP : {seuils.get('allure_seuil_cap', '-')}/km",
            f"CSS : {seuils.get('css_natation', '-')}/100m",
            "Allures de référence pour les fractions spécifiques",
        ],
        [
            "Charge Garmin 28j & ACWR",
            f"{garmin_28j.get('heures_hebdo_moy', 0)} h/sem",
            f"ACWR : {garmin_28j.get('acwr', 1.0)} ({garmin_28j.get('nb_activites_28j', 0)} séances)",
            (
                "Information : le départ de S01 est calé sur la dernière semaine de charge réelle (ligne suivante)"
                if depart
                else "Calibrage de S01 pour éviter toute surcharge aiguë"
            ),
        ],
    ]
    if depart:
        lignes_rep_2.append(_ligne_depart(depart))
    for row_r in lignes_rep_2:
        ws_rep.append(row_r)
        for c in range(1, 5):
            cell = ws_rep.cell(row=ws_rep.max_row, column=c)
            cell.font = regular_font
            cell.border = thin_border
            cell.alignment = Alignment(vertical="center", wrap_text=True)

    if plan.strategie_blocs:
        from services.bibliotheque_seances import SPORTS, TYPES_SEANCES  # noqa: PLC0415

        ws_rep.append([])
        ws_rep.append(["Thèmes des blocs", "Priorité", "Séances clés et entretien", "Pourquoi"])
        for c in range(1, 5):
            ws_rep.cell(row=ws_rep.max_row, column=c).font = bold_font
        for b in plan.strategie_blocs["blocs"]:
            ws_rep.append([
                f"S{b['semaine_debut']:02d} à S{b['semaine_fin']:02d}",
                b["libelle"],
                " + ".join(TYPES_SEANCES[t]["nom"] for t in [*b["types"], *([b["secondaire"]] if b.get("secondaire") else [])])
                + "".join(f" ; {SPORTS[s].lower()} : {TYPES_SEANCES[t]['nom'].lower()}" for s, t in b["entretien"].items()),
                f"{b['justification']} {b.get('apport') or ''}".strip(),
            ])
            for c in range(1, 5):
                cell = ws_rep.cell(row=ws_rep.max_row, column=c)
                cell.font = regular_font
                cell.border = thin_border
                cell.alignment = Alignment(vertical="center", wrap_text=True)

    if (plan.macro_strategy or "").strip():
        ws_rep.append([])
        ws_rep.append(["Stratégie du macro-cycle (IA)"])
        ws_rep.cell(row=ws_rep.max_row, column=1).font = bold_font
        ws_rep.append([plan.macro_strategy.strip()])
        r_strat = ws_rep.max_row
        ws_rep.merge_cells(start_row=r_strat, start_column=1, end_row=r_strat, end_column=4)
        cell = ws_rep.cell(row=r_strat, column=1)
        cell.font = regular_font
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        ws_rep.row_dimensions[r_strat].height = max(30, 15 * (1 + len(plan.macro_strategy) // 120))

    # =========================================================================
    # ONGLET 4 : BASELINE GARMIN 28J & PROFIL ACTIF (DÉTAIL BRUT)
    # =========================================================================
    ws_base = wb.create_sheet(title="Baseline_Garmin_28j")

    def _ecrire_dict(prefixe: str, d: dict[str, Any]) -> None:
        for k, v in d.items():
            cle = f"{prefixe}.{k}" if prefixe else str(k)
            if isinstance(v, dict):
                _ecrire_dict(cle, v)
            else:
                ws_base.append([cle, str(v)])

    for sec_name, sec_data in context.items():
        ws_base.append([sec_name.upper()])
        r_sec = ws_base.max_row
        ws_base.cell(row=r_sec, column=1).font = bold_font
        ws_base.cell(row=r_sec, column=1).fill = sub_fill
        ws_base.append(["Paramètre", "Valeur"])
        r_hdr = ws_base.max_row
        for c in (1, 2):
            ws_base.cell(row=r_hdr, column=c).fill = header_fill
            ws_base.cell(row=r_hdr, column=c).font = header_font
            ws_base.cell(row=r_hdr, column=c).border = thin_border
        if isinstance(sec_data, dict):
            _ecrire_dict("", sec_data)

    # Largeurs de colonnes propres
    daily_widths = {1: 10, 2: 13, 3: 12, 4: 24, 5: 22, 6: 13, 7: 16, 8: 24, 9: 52, 10: 40, 11: 12, 12: 20}
    for idx_c, width in daily_widths.items():
        ws_daily.column_dimensions[get_column_letter(idx_c)].width = width

    macro_widths = {1: 10, 2: 13, 3: 13, 4: 24, 5: 13, 6: 17, 7: 14, 8: 13, 9: 13, 10: 13, 11: 12, 12: 13, 13: 12, 14: 24, 15: 56, 16: 15}
    for idx_c, width in macro_widths.items():
        ws_macro.column_dimensions[get_column_letter(idx_c)].width = width

    for idx_c, width in {1: 28, 2: 28, 3: 32, 4: 48}.items():
        ws_rep.column_dimensions[get_column_letter(idx_c)].width = width

    ws_base.column_dimensions["A"].width = 44
    ws_base.column_dimensions["B"].width = 48

    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer