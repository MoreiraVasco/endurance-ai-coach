import datetime
import io
import json
import re
import unicodedata
from pathlib import Path
import openpyxl
from database import get_connection, get_contexte_macro_planning, init_db

LEGACY_PLANNING_JSON = Path("planning_excel.json")

JOURS_OFFSET = {
    "lun": 0,
    "mar": 1,
    "mer": 2,
    "jeu": 3,
    "ven": 4,
    "sam": 5,
    "dim": 6,
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}


def _normaliser_texte(texte) -> str:
    if texte is None:
        return ""
    s = str(texte).strip().lower()
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s)


def _serialiser_cellule_excel(val):
    """Convertit proprement une cellule openpyxl en valeur sérialisable JSON."""
    if val is None:
        return ""
    if isinstance(val, datetime.datetime):
        if val.hour == 0 and val.minute == 0 and val.second == 0:
            return val.strftime("%Y-%m-%d")
        return val.strftime("%Y-%m-%d %H:%M")
    if isinstance(val, datetime.date):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, datetime.time):
        return val.strftime("%H:%M")
    if isinstance(val, float):
        if val.is_integer():
            return int(val)
        return round(val, 3)
    if isinstance(val, int):
        return val
    return str(val).strip()


def _extraire_toutes_feuilles(wb: openpyxl.Workbook) -> list[dict]:
    """Extrait l'intégralité des onglets, en-têtes et lignes d'un classeur Excel."""
    feuilles = []
    for ordre, name in enumerate(wb.sheetnames):
        ws = wb[name]
        lignes_brutes = []
        max_col_utile = 0

        for row in ws.iter_rows(values_only=True):
            serialisee = [_serialiser_cellule_excel(c) for c in row]
            while serialisee and serialisee[-1] == "":
                serialisee.pop()
            if serialisee:
                max_col_utile = max(max_col_utile, len(serialisee))
            lignes_brutes.append(serialisee)

        # Supprimer les lignes vides de début et de fin
        while lignes_brutes and not any(c != "" for c in lignes_brutes[0]):
            lignes_brutes.pop(0)
        while lignes_brutes and not any(c != "" for c in lignes_brutes[-1]):
            lignes_brutes.pop()

        # Uniformiser la largeur des lignes pour l'affichage tabulaire
        lignes_norm = [
            r + [""] * (max_col_utile - len(r))
            for r in lignes_brutes
        ]
        feuilles.append({
            "ordre": ordre,
            "nom_feuille": name,
            "lignes": lignes_norm,
        })
    return feuilles


def _parser_date_simple(val, annee_defaut: int = 2026) -> datetime.date:
    """Convertit une cellule Excel (datetime, date, ISO ou JJ/MM[/AAAA]) en datetime.date."""
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val

    propre = str(val or "").strip()
    if not propre:
        raise ValueError("Date vide.")

    match_iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", propre)
    if match_iso:
        return datetime.date(int(match_iso.group(1)), int(match_iso.group(2)), int(match_iso.group(3)))

    match_fr_full = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", propre)
    if match_fr_full:
        return datetime.date(int(match_fr_full.group(3)), int(match_fr_full.group(2)), int(match_fr_full.group(1)))

    match_fr_court = re.search(r"(\d{1,2})/(\d{1,2})", propre)
    if match_fr_court:
        j, m = int(match_fr_court.group(1)), int(match_fr_court.group(2))
        return datetime.date(annee_defaut, m, j)

    raise ValueError(f"Format de date non reconnu : '{val}'")


def _parser_plage_dates(val, annee_courante: int | None = None) -> tuple[str, str, int]:
    """
    Convertit '05/10–11/10', '28/12–03/01', '05/10/2026-11/10/2026' ou une date Excel
    en ('YYYY-MM-DD', 'YYYY-MM-DD', nouvelle_annee_courante).
    """
    if isinstance(val, datetime.datetime):
        d1 = val.date()
        lundi = d1 - datetime.timedelta(days=d1.weekday())
        dimanche = lundi + datetime.timedelta(days=6)
        return lundi.strftime("%Y-%m-%d"), dimanche.strftime("%Y-%m-%d"), lundi.year
    if isinstance(val, datetime.date):
        lundi = val - datetime.timedelta(days=val.weekday())
        dimanche = lundi + datetime.timedelta(days=6)
        return lundi.strftime("%Y-%m-%d"), dimanche.strftime("%Y-%m-%d"), lundi.year

    propre = str(val or "").replace("—", "–").replace("-", "–").strip()
    if not propre:
        raise ValueError("Plage de dates vide.")

    dates_iso = re.findall(r"\d{4}-\d{2}-\d{2}", propre)
    if len(dates_iso) >= 2:
        d1 = datetime.date.fromisoformat(dates_iso[0])
        d2 = datetime.date.fromisoformat(dates_iso[1])
        return d1.strftime("%Y-%m-%d"), d2.strftime("%Y-%m-%d"), d2.year
    if len(dates_iso) == 1:
        d1 = datetime.date.fromisoformat(dates_iso[0])
        lundi = d1 - datetime.timedelta(days=d1.weekday())
        dimanche = lundi + datetime.timedelta(days=6)
        return lundi.strftime("%Y-%m-%d"), dimanche.strftime("%Y-%m-%d"), dimanche.year

    dates_fr_annee = re.findall(r"(\d{1,2})/(\d{1,2})/(\d{4})", propre)
    if len(dates_fr_annee) >= 2:
        j1, m1, y1 = map(int, dates_fr_annee[0])
        j2, m2, y2 = map(int, dates_fr_annee[1])
        d1 = datetime.date(y1, m1, j1)
        d2 = datetime.date(y2, m2, j2)
        return d1.strftime("%Y-%m-%d"), d2.strftime("%Y-%m-%d"), y2

    parties = [p.strip() for p in re.split(r"\s*(?:–|au)\s*", propre) if p.strip()]
    if len(parties) < 2:
        raise ValueError(f"Format de plage de dates non reconnu : '{val}'")

    j1, m1 = map(int, parties[0].split("/")[:2])
    j2, m2 = map(int, parties[1].split("/")[:2])

    if annee_courante is None:
        annee_debut = 2026 if m1 >= 8 else 2027
    else:
        annee_debut = annee_courante

    annee_fin = annee_debut + 1 if m2 < m1 else annee_debut
    d1 = datetime.date(annee_debut, m1, j1)
    d2 = datetime.date(annee_fin, m2, j2)
    return d1.strftime("%Y-%m-%d"), d2.strftime("%Y-%m-%d"), annee_fin


def _parser_duree_min(val) -> int:
    """Convertit une durée Excel (ex: 90, '120-140', '120–140', '1h30', '45 min') en minutes."""
    if val is None:
        return 0
    if isinstance(val, datetime.timedelta):
        return int(round(val.total_seconds() / 60))
    if isinstance(val, datetime.time):
        return val.hour * 60 + val.minute
    if isinstance(val, (int, float)):
        return max(0, int(round(float(val))))

    texte = _normaliser_texte(val).replace(",", ".")
    if not texte or texte in ("-", "—", "repos", "off", "n/a", "rest"):
        return 0

    match_hm = re.fullmatch(r"(\d+)\s*h\s*(\d+)?", texte)
    if match_hm:
        return int(match_hm.group(1)) * 60 + int(match_hm.group(2) or 0)

    match_col = re.fullmatch(r"(\d+):(\d{1,2})(?::\d{1,2})?", texte)
    if match_col:
        return int(match_col.group(1)) * 60 + int(match_col.group(2))

    nombres = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", texte)]
    if not nombres:
        return 0
    if len(nombres) >= 2 and ("-" in texte or "–" in texte or "a" in texte):
        return int(round(sum(nombres[:2]) / 2.0))
    return int(round(nombres[0]))


def _trouver_colonne(headers_norm: list[str], defaut: int | None, *aliases: str) -> int | None:
    """Recherche une colonne par priorité stricte des alias (correspondance exacte puis partielle)."""
    for alias in aliases:
        for idx, h in enumerate(headers_norm):
            if h == alias:
                return idx
    for alias in aliases:
        for idx, h in enumerate(headers_norm):
            if alias in h:
                return idx
    return defaut


def _selectionner_feuille(wb: openpyxl.Workbook) -> tuple[openpyxl.worksheet.worksheet.Worksheet, str]:
    """
    Sélectionne en priorité l'onglet quotidien ('Planning quotidien' / colonnes Jour + Discipline),
    sinon bascule sur l'onglet récapitulatif hebdomadaire ('Planning_Hebdo_Import').
    """
    for name in wb.sheetnames:
        norm = _normaliser_texte(name)
        if "quotidien" in norm or "daily" in norm:
            return wb[name], "quotidien"

    for name in wb.sheetnames:
        ws = wb[name]
        for row in ws.iter_rows(max_row=8, values_only=True):
            txt = " ".join(_normaliser_texte(c) for c in row if c is not None)
            if "semaine" in txt and ("discipline" in txt or "jour" in txt):
                return ws, "quotidien"

    for name in wb.sheetnames:
        norm = _normaliser_texte(name)
        if "hebdo" in norm or "planning" in norm:
            ws = wb[name]
            for row in ws.iter_rows(max_row=8, values_only=True):
                txt = " ".join(_normaliser_texte(c) for c in row if c is not None)
                if "semaine" in txt and ("volume" in txt or "natation" in txt):
                    return ws, "hebdo"

    return wb.active, "quotidien"


def _parser_onglet_hebdo(lignes: list[tuple]) -> tuple[dict[str, dict], list[tuple]]:
    """Parse un onglet hebdomadaire synthétique (Semaine, Date début, Date fin, Phase, Volume, Nat, Vélo, CAP, Muscu)."""
    mots_cles = ("semaine", "date", "phase", "volume", "natation", "velo", "cap")
    idx_header = 0
    for i, row in enumerate(lignes[:10]):
        texte_ligne = " ".join(_normaliser_texte(c) for c in row if c is not None)
        if sum(1 for mc in mots_cles if mc in texte_ligne) >= 3:
            idx_header = i
            break

    headers_norm = [_normaliser_texte(c) if c is not None else "" for c in lignes[idx_header]]
    col_sem = _trouver_colonne(headers_norm, 0, "semaine", "sem", "week")
    col_deb = _trouver_colonne(headers_norm, 1, "date debut", "debut", "dates", "date")
    col_fin = _trouver_colonne(headers_norm, 2, "date fin", "fin")
    col_phase = _trouver_colonne(headers_norm, 3, "phase", "bloc", "cycle")
    col_vol = _trouver_colonne(headers_norm, 4, "volume total (min)", "volume total", "volume")
    col_nat = _trouver_colonne(headers_norm, 5, "natation", "swim")
    col_velo = _trouver_colonne(headers_norm, 6, "velo", "bike", "cycl")
    col_cap = _trouver_colonne(headers_norm, 7, "cap", "course", "run")
    col_musc = _trouver_colonne(headers_norm, 8, "musculation", "muscu", "renf")
    col_cons = _trouver_colonne(headers_norm, 9, "consignes cles", "consigne", "nutrition")

    def cell(row, idx):
        return row[idx] if idx is not None and idx < len(row) else None

    semaines_agg: dict[str, dict] = {}
    seances_rows: list[tuple] = []
    annee_courante: int | None = None

    for row in lignes[idx_header + 1 :]:
        if not row or not cell(row, col_sem) or not cell(row, col_deb):
            continue
        semaine = str(cell(row, col_sem)).strip()
        if _normaliser_texte(semaine).startswith("total"):
            continue

        val_deb = cell(row, col_deb)
        val_fin = cell(row, col_fin)
        if val_fin is not None and col_fin != col_deb:
            d1 = _parser_date_simple(val_deb, annee_courante or 2026)
            d2 = _parser_date_simple(val_fin, d1.year)
            date_debut, date_fin, annee_courante = d1.strftime("%Y-%m-%d"), d2.strftime("%Y-%m-%d"), d2.year
        else:
            date_debut, date_fin, annee_courante = _parser_plage_dates(val_deb, annee_courante)

        phase = str(cell(row, col_phase) or "Préparation Ironman").strip()
        min_nat = _parser_duree_min(cell(row, col_nat))
        min_velo = _parser_duree_min(cell(row, col_velo))
        min_cap = _parser_duree_min(cell(row, col_cap))
        min_musc = _parser_duree_min(cell(row, col_musc))
        vol_tot = _parser_duree_min(cell(row, col_vol)) or (min_nat + min_velo + min_cap + min_musc)
        consignes = str(cell(row, col_cons) or "").strip()

        phase_low = _normaliser_texte(phase)
        est_assim = 1 if any(k in phase_low for k in ("assimilation", "recuperation", "affutage", "taper")) else 0

        nb_s = sum(1 for m in (min_nat, min_velo, min_cap, min_musc) if m > 0)
        semaines_agg[semaine] = {
            "semaine_code": semaine,
            "date_debut": date_debut,
            "date_fin": date_fin,
            "phase": phase,
            "est_assimilation": est_assim,
            "volume_total_min": vol_tot,
            "min_natation": min_nat,
            "min_velo": min_velo,
            "min_cap": min_cap,
            "min_muscu": min_musc,
            "nb_seances": nb_s,
            "focus_nutrition": [consignes] if consignes else [],
        }

        repartition = [
            ("Lun", 0, "Natation", min_nat),
            ("Mer", 2, "Vélo", min_velo),
            ("Sam", 5, "Vélo", 0),
            ("Dim", 6, "CAP", min_cap),
        ]
        for jour_lbl, offset, disc_lbl, d_min in repartition:
            if d_min > 0:
                d_s = (datetime.date.fromisoformat(date_debut) + datetime.timedelta(days=offset)).strftime("%Y-%m-%d")
                seances_rows.append((
                    semaine, d_s, jour_lbl, disc_lbl, d_min, "", "Z2",
                    f"Enveloppe hebdo {disc_lbl}", consignes, "À faire", None, None
                ))

    return semaines_agg, seances_rows


def importer_fichier_excel(contenu_bytes: bytes, nom_fichier: str) -> dict:
    """
    Parse le classeur Excel (tous les onglets + planning quotidien/hebdomadaire),
    remplace intégralement le planning macro dans SQLite et retourne toutes les données.
    """
    init_db()
    wb = openpyxl.load_workbook(io.BytesIO(contenu_bytes), data_only=True)
    feuilles_serialisees = _extraire_toutes_feuilles(wb)
    ws, mode_feuille = _selectionner_feuille(wb)
    lignes = list(ws.iter_rows(values_only=True))

    if len(lignes) <= 1:
        raise ValueError("Aucune ligne de données trouvée dans le classeur Excel.")

    if mode_feuille == "hebdo":
        semaines_agg, seances_rows = _parser_onglet_hebdo(lignes)
    else:
        mots_cles = ("semaine", "date", "phase", "jour", "discipline", "duree", "distance", "intensite", "contenu")
        idx_header = 0
        for i, row in enumerate(lignes[:10]):
            texte_ligne = " ".join(_normaliser_texte(c) for c in row if c is not None)
            if sum(1 for mc in mots_cles if mc in texte_ligne) >= 3:
                idx_header = i
                break

        if len(lignes) <= idx_header + 1:
            raise ValueError("Aucune ligne de données trouvée dans le classeur Excel.")

        headers_norm = [_normaliser_texte(c) if c is not None else "" for c in lignes[idx_header]]

        col_sem = _trouver_colonne(headers_norm, 0, "semaine", "sem", "week")
        col_date_deb = _trouver_colonne(headers_norm, None, "date debut", "debut")
        col_dates = _trouver_colonne(headers_norm, 1, "dates", "periode", "plage", "date")
        col_phase = _trouver_colonne(headers_norm, 2, "phase", "bloc", "cycle")
        col_jour = _trouver_colonne(headers_norm, 3, "jour", "day")
        col_disc = _trouver_colonne(headers_norm, 4, "discipline", "sport")
        col_duree = _trouver_colonne(headers_norm, 5, "duree min", "duree", "temps")
        col_dist = _trouver_colonne(headers_norm, 6, "distance cible", "distance", "dist")
        col_int = _trouver_colonne(headers_norm, 7, "intensite", "zone")
        col_cont = _trouver_colonne(headers_norm, 8, "contenu", "description", "detail")
        col_nutr = _trouver_colonne(headers_norm, 9, "nutrition / consigne", "nutrition", "consigne")
        col_stat = _trouver_colonne(headers_norm, 10, "statut seance", "statut", "etat")
        col_rpe = _trouver_colonne(headers_norm, None, "rpe reel", "rpe")
        col_notes = _trouver_colonne(headers_norm, None, "notes", "note", "commentaire")

        def cell(row, idx):
            return row[idx] if idx is not None and idx < len(row) else None

        semaines_agg = {}
        seances_rows = []
        annee_courante: int | None = None

        for row in lignes[idx_header + 1 :]:
            if not row or not cell(row, col_sem):
                continue

            semaine = str(cell(row, col_sem)).strip()
            if not semaine or _normaliser_texte(semaine).startswith("total"):
                continue

            val_deb = cell(row, col_date_deb) if col_date_deb is not None else None
            val_dates = cell(row, col_dates)
            if val_deb is None and val_dates is None:
                continue

            phase = str(cell(row, col_phase) or "").strip()
            jour = str(cell(row, col_jour) or "").strip()
            discipline = str(cell(row, col_disc) or "").strip()
            duree_brute = str(cell(row, col_duree) or "").strip()
            duree_min = _parser_duree_min(cell(row, col_duree))
            distance = str(cell(row, col_dist) or "").strip()
            intensite = str(cell(row, col_int) or "").strip()
            contenu = str(cell(row, col_cont) or "").strip()
            nutrition = str(cell(row, col_nutr) or "").strip()
            statut = str(cell(row, col_stat) or "À faire").strip()
            rpe_reel = str(cell(row, col_rpe) or "").strip() or None
            notes = str(cell(row, col_notes) or "").strip() or None

            if any(sep in duree_brute for sep in ("-", "–")):
                contenu = f"{contenu} [Durée cible : {duree_brute} min]".strip()

            if semaine in semaines_agg:
                date_debut = semaines_agg[semaine]["date_debut"]
                date_fin = semaines_agg[semaine]["date_fin"]
            else:
                source_date = val_deb if val_deb is not None else val_dates
                date_debut, date_fin, annee_courante = _parser_plage_dates(source_date, annee_courante)

            offset = JOURS_OFFSET.get(_normaliser_texte(jour)[:3], 0)
            date_seance = (datetime.date.fromisoformat(date_debut) + datetime.timedelta(days=offset)).strftime("%Y-%m-%d")

            seances_rows.append((
                semaine,
                date_seance,
                jour,
                discipline,
                duree_min,
                distance,
                intensite,
                contenu,
                nutrition,
                statut,
                rpe_reel,
                notes,
            ))

            if semaine not in semaines_agg:
                phase_low = _normaliser_texte(phase)
                est_assim = 1 if any(k in phase_low for k in ("assimilation", "recuperation", "affutage", "taper")) else 0
                semaines_agg[semaine] = {
                    "semaine_code": semaine,
                    "date_debut": date_debut,
                    "date_fin": date_fin,
                    "phase": phase or "Préparation Ironman",
                    "est_assimilation": est_assim,
                    "volume_total_min": 0,
                    "min_natation": 0,
                    "min_velo": 0,
                    "min_cap": 0,
                    "min_muscu": 0,
                    "nb_seances": 0,
                    "focus_nutrition": [],
                }

            agg = semaines_agg[semaine]
            agg["volume_total_min"] += duree_min
            disc_low = _normaliser_texte(discipline)
            if "nat" in disc_low or "swim" in disc_low:
                agg["min_natation"] += duree_min
                agg["nb_seances"] += 1
            elif "velo" in disc_low or "bike" in disc_low or "cycl" in disc_low:
                agg["min_velo"] += duree_min
                agg["nb_seances"] += 1
            elif "cap" in disc_low or "course" in disc_low or "run" in disc_low:
                agg["min_cap"] += duree_min
                agg["nb_seances"] += 1
            elif "musc" in disc_low or "renf" in disc_low or "ppg" in disc_low or "strength" in disc_low:
                agg["min_muscu"] += duree_min
                agg["nb_seances"] += 1
            elif disc_low not in ("", "-", "—", "repos", "off", "rest") and duree_min > 0:
                agg["nb_seances"] += 1

            if nutrition and nutrition not in agg["focus_nutrition"] and "Priorité technique" not in nutrition:
                agg["focus_nutrition"].append(nutrition)

        # Enrichir focus_nutrition depuis l'onglet hebdo si présent (pour conserver les consignes clés synthétiques exactes)
        for name in wb.sheetnames:
            if "hebdo" in _normaliser_texte(name):
                ws_h = wb[name]
                lignes_h = list(ws_h.iter_rows(values_only=True))
                if len(lignes_h) > 1:
                    h_norm = [_normaliser_texte(c) if c is not None else "" for c in lignes_h[0]]
                    c_sem_h = _trouver_colonne(h_norm, 0, "semaine", "sem")
                    c_cons_h = _trouver_colonne(h_norm, 9, "consignes cles", "consigne", "nutrition")
                    for rh in lignes_h[1:]:
                        if rh and cell(rh, c_sem_h):
                            sc_h = str(cell(rh, c_sem_h)).strip()
                            cons_h = str(cell(rh, c_cons_h) or "").strip()
                            if sc_h in semaines_agg and cons_h:
                                semaines_agg[sc_h]["focus_nutrition"] = [cons_h]

    if not semaines_agg or not seances_rows:
        raise ValueError("Impossible d'extraire des semaines valides depuis ce fichier Excel.")

    maintenant = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_connection() as conn:
        conn.execute("DELETE FROM planning_macro_seances")
        conn.execute("DELETE FROM planning_macro_hebdo")
        conn.execute("DELETE FROM planning_macro_meta")
        conn.execute("DELETE FROM planning_macro_feuilles")

        conn.executemany(
            """
            INSERT INTO planning_macro_seances
            (semaine_code, date_seance, jour, discipline, duree_min, distance_cible, intensite, contenu, nutrition_consigne, statut_excel, rpe_reel, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            seances_rows,
        )

        for agg in semaines_agg.values():
            conn.execute(
                """
                INSERT INTO planning_macro_hebdo
                (semaine_code, date_debut, date_fin, phase, est_assimilation, volume_total_min, min_natation, min_velo, min_cap, min_muscu, nb_seances, focus_nutrition)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    agg["semaine_code"],
                    agg["date_debut"],
                    agg["date_fin"],
                    agg["phase"],
                    agg["est_assimilation"],
                    agg["volume_total_min"],
                    agg["min_natation"],
                    agg["min_velo"],
                    agg["min_cap"],
                    agg["min_muscu"],
                    agg["nb_seances"],
                    " | ".join(agg["focus_nutrition"]),
                ),
            )

        conn.execute(
            "INSERT INTO planning_macro_meta (id, fichier, date_import) VALUES (1, ?, ?)",
            (nom_fichier, maintenant),
        )

        conn.executemany(
            "INSERT INTO planning_macro_feuilles (ordre, nom_feuille, lignes_json) VALUES (?, ?, ?)",
            [
                (f["ordre"], f["nom_feuille"], json.dumps(f["lignes"], ensure_ascii=False))
                for f in feuilles_serialisees
            ],
        )
        conn.commit()

    if LEGACY_PLANNING_JSON.exists():
        try:
            LEGACY_PLANNING_JSON.unlink()
        except OSError:
            pass

    return charger_planning_excel()


def _assurer_feuilles_existantes(conn, fichier_source: str) -> list[dict]:
    """Garantit la présence des onglets bruts dans SQLite même pour un import antérieur à la migration."""
    rows = conn.execute(
        "SELECT ordre, nom_feuille, lignes_json FROM planning_macro_feuilles ORDER BY ordre ASC"
    ).fetchall()
    if rows:
        return [
            {
                "ordre": r[0],
                "nom_feuille": r[1],
                "lignes": json.loads(r[2]) if r[2] else [],
            }
            for r in rows
        ]

    # Tentative de lecture directe si le fichier Excel est présent sur le disque
    candidats = [Path(fichier_source)] if fichier_source else []
    for p in Path(".").glob("*.xlsx"):
        if p not in candidats:
            candidats.append(p)

    for chemin in candidats:
        if chemin.is_file():
            try:
                wb = openpyxl.load_workbook(chemin, data_only=True)
                feuilles = _extraire_toutes_feuilles(wb)
                conn.executemany(
                    "INSERT OR REPLACE INTO planning_macro_feuilles (ordre, nom_feuille, lignes_json) VALUES (?, ?, ?)",
                    [
                        (f["ordre"], f["nom_feuille"], json.dumps(f["lignes"], ensure_ascii=False))
                        for f in feuilles
                    ],
                )
                conn.commit()
                return feuilles
            except Exception:
                pass

    return []


def _formater_semaine_ui(row: dict) -> dict:
    vol_min = int(row.get("volume_total_min") or 0)
    return {
        "semaine_code": row.get("semaine_code", ""),
        "date_debut": row.get("date_debut"),
        "date_fin": row.get("date_fin"),
        "phase": row.get("phase", ""),
        "est_assimilation": row.get("est_assimilation", 0),
        "volume_total_min": vol_min,
        "volume_total_heures": round(vol_min / 60.0, 1),
        "natation_min": int(row.get("min_natation") or 0),
        "velo_min": int(row.get("min_velo") or 0),
        "course_min": int(row.get("min_cap") or 0),
        "muscu_min": int(row.get("min_muscu") or 0),
        "nb_seances": int(row.get("nb_seances") or 0),
        "focus_nutrition": row.get("focus_nutrition") or "",
    }


def charger_planning_excel() -> dict:
    """Charge l'intégralité du planning macro, des séances quotidiennes et des onglets Excel depuis SQLite."""
    init_db()
    with get_connection() as conn:
        ctx = get_contexte_macro_planning(conn)
        if not ctx.get("actif"):
            return {"actif": False}

        rows_hebdo = conn.execute(
            """
            SELECT semaine_code, date_debut, date_fin, phase, est_assimilation,
                   volume_total_min, min_natation, min_velo, min_cap, min_muscu,
                   nb_seances, focus_nutrition
            FROM planning_macro_hebdo
            ORDER BY date_debut ASC, semaine_code ASC
            """
        ).fetchall()

        rows_seances = conn.execute(
            """
            SELECT s.id, s.semaine_code, s.date_seance, s.jour, s.discipline, s.duree_min,
                   s.distance_cible, s.intensite, s.contenu, s.nutrition_consigne,
                   s.statut_excel, s.rpe_reel, s.notes, h.phase
            FROM planning_macro_seances s
            LEFT JOIN planning_macro_hebdo h ON h.semaine_code = s.semaine_code
            ORDER BY s.date_seance ASC, s.id ASC
            """
        ).fetchall()

        feuilles = _assurer_feuilles_existantes(conn, ctx.get("fichier_source") or "")

    semaines = [
        _formater_semaine_ui({
            "semaine_code": r[0],
            "date_debut": r[1],
            "date_fin": r[2],
            "phase": r[3],
            "est_assimilation": r[4],
            "volume_total_min": r[5],
            "min_natation": r[6],
            "min_velo": r[7],
            "min_cap": r[8],
            "min_muscu": r[9],
            "nb_seances": r[10],
            "focus_nutrition": r[11],
        })
        for r in rows_hebdo
    ]

    seances = [
        {
            "id": r[0],
            "semaine_code": r[1],
            "date_seance": r[2],
            "jour": r[3],
            "discipline": r[4],
            "duree_min": int(r[5] or 0),
            "distance_cible": r[6] or "",
            "intensite": r[7] or "",
            "contenu": r[8] or "",
            "nutrition_consigne": r[9] or "",
            "statut_excel": r[10] or "À faire",
            "rpe_reel": r[11] or "",
            "notes": r[12] or "",
            "phase": r[13] or "",
        }
        for r in rows_seances
    ]

    cible_raw = ctx.get("semaine_a_planifier")
    semaine_cible = _formater_semaine_ui(cible_raw) if cible_raw else (semaines[0] if semaines else None)
    prochaines = [_formater_semaine_ui(s) for s in ctx.get("prochaines_semaines", [])]

    return {
        "actif": True,
        "fichier": ctx.get("fichier_source") or "Base SQLite (ironman.db)",
        "date_import": ctx.get("date_import") or "",
        "semaine_a_planifier": semaine_cible,
        "prochaines_semaines": prochaines,
        "semaines": semaines,
        "seances": seances,
        "feuilles": feuilles,
    }