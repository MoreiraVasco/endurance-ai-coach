import io
import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from itertools import groupby

import openpyxl

from core.database import get_connection
from core.repositories import archiver_semaines_macro, marquer_seances_realisees
from core.repo_profils import get_profil_entrainement_actif
from core.utils import lundi_semaine_cible
from services.moments_journee import completer_moments_journee, normaliser_moment_seance
from services.regles_profil import moments_jours_fixes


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


def _est_assimilation_label(phase: str, focus: str = "", reponse: str = "") -> int:
    """
    Semaine allégée : la colonne « Assimilation » du classeur (`reponse`) décide, sinon le nom de la phase. Les consignes
    (`focus`) ne servent que sans phase : elles parlent souvent de la semaine allégée d'avant ou d'après.
    """
    reponse = _norm_texte(reponse)
    if reponse in ("oui", "yes", "1", "true", "vrai"):
        return 1
    if reponse in ("non", "no", "0", "false", "faux"):
        return 0
    bloc = _norm_texte(phase) or _norm_texte(focus)
    return int(any(k in bloc for k in ("assim", "recup", "allege", "affut", "taper", "decharge")))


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
        # Thèmes des blocs du plan remplacé ; le Coach Macro enregistre ceux du nouveau plan après l'import
        conn.execute("DELETE FROM strategie_blocs")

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
                        elif cell_txt == "moment":
                            col_map["moment"] = c_i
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
                        "moment": normaliser_moment_seance(
                            row[col_map["moment"]] if "moment" in col_map and col_map["moment"] < len(row) else ""
                        ),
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
                    assim_raw = str(row[col_map["assimilation"]] if col_map.get("assimilation") is not None and col_map["assimilation"] < len(row) else "")
                    est_assim_val = _est_assimilation_label(phase_val, focus_val, assim_raw)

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
                    statut_excel, rpe_reel, notes, activity_id_lie, moment
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sc["semaine_code"], sc["date_seance"], sc["jour"], sc["discipline"],
                    sc["duree_min"], sc["distance_cible"], sc["intensite"], sc["contenu"],
                    sc["nutrition_consigne"], statut_prev, rpe_prev, notes_prev, activite_liee,
                    sc["moment"],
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
                   statut_excel, rpe_reel, notes, activity_id_lie, moment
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
                "moment": s[14] or "",
            })

        # Plan importé ou généré sans moments : une journée à plusieurs séances dit quand même comment les placer
        moments = moments_jours_fixes(profil_actif)
        seances = [
            s
            for _, journee in groupby(seances, key=lambda s: s["date_seance"])
            for s in completer_moments_journee(list(journee), moments)
        ]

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