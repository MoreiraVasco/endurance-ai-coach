import json
from datetime import date, timedelta
from typing import Any

from core.database import JOURS_SEMAINE_ORDRE, _normaliser_objectifs_intermediaires, get_connection
from core.repo_profils import get_profil_athlete, get_profil_entrainement_actif
from core.utils import date_du_jour_semaine, lundi_semaine_cible, parse_int_tolerant
from services.coach_unifier import construire_contexte_unifie_athlete, formater_cadre_profil_unifie
from services.garde_fous import normaliser_et_valider_seances_semaine
from services.garde_fous_charge import enveloppe_volume_semaine
from services.moments_journee import CONSIGNE_MOMENT, MOMENTS_PROPOSES
from services.profil_performance import evaluer_athlete, formater_evaluation
from services.strategie_blocs import (
    appliquer_theme,
    jours_de_course,
    lire_strategie,
    semaine_strategie,
    sports_du_plan,
    texte_themes,
)
from services.regles_profil import normaliser_jour_fr
from services.objectifs_intermediaires import DISCIPLINE_SEANCE_OBJECTIF, libelle_objectif_intermediaire
from services.gemini_client import (
    schema_entier,
    schema_liste,
    schema_nombre,
    schema_objet,
    schema_texte,
)
from services import progression
from services.ia_client import appeler_ia_json


COACH_BASE_SYSTEM_PROMPT = """Tu es un entraîneur expert de triathlon, cyclisme, course à pied et physiologiste du sport.
Tu construis le programme hebdomadaire sur mesure de l'athlète en totale cohérence avec le CADRE UNIFIÉ DU PROFIL D'ENTRAÎNEMENT ACTIF, la télémétrie Garmin/musculation et l'enveloppe du Macro-Planning (`planning_excel`).

RÈGLES MÉTHODOLOGIQUES ABSOLUES :
1. UNITÉ AVEC LE MACRO-PLANNING & RESPECT DU PROFIL ACTIF :
   - Applique exactement les quotas hebdomadaires (fixes vs IA_AUTO par discipline), les jours fixes, les jours de repos obligatoires, les plafonds de sortie longue et les règles d'agencement.
   - Prends en compte la fatigue neuromusculaire des séances de musculation (tonnage, groupes musculaires, RPE) avant de placer une séance intense.
   - Si deux séances tombent le même jour (ex. Natation + Course à pied), crée deux objets distincts dans `programme_semaine_suivante` avec le même `jour`.
   - __CONSIGNE_MOMENT__

2. ANALYSE TÉLÉMÉTRIQUE ET CHARGE :
   - Utilise les seuils physiologiques exacts (`seuils_physiologiques` : FTP, allure seuil CAP, CSS natation, plafond Z2) pour calculer les allures, puissances et fréquences cardiaques cibles.
   - Évalue la charge via l'ACWR (`analyses_macro_8_semaines.acwr`), le découplage aérobie isolé hors 10' d'échauffement, l'évolution de l'EF en Zone 2 et l'état de récupération nocturne (HRV, FC repos, sommeil, Training Readiness).
   - FC de repos : compare-la à `fc_repos_reference_bpm` (référence calculée sur les nuits mesurées). Un relevé sans nuit mesurée (`mesure_de_nuit` = false, ou `fc_repos_source` indiquant des relevés de journée) est surestimé par Garmin : ce n'est pas un signe de fatigue. Côté FC de repos, seule une valeur de nuit nettement au-dessus de la référence (+5 BPM ou plus) est un signal de fatigue.

3. ARBITRAGE PAR RAPPORT AU MACRO-PLANNING (`planning_excel`) :
   - Si `planning_excel.actif` est vrai, aligne la structure de la semaine sur `semaine_a_planifier` et `seances_reference_excel`, tout en adaptant finement les volumes/intensités selon la récupération réelle.
   - Pour CHAQUE séance, renseigne `"justification_ecart_excel"` en expliquant soit pourquoi la séance macro est validée telle quelle, soit quelle métrique justifie son ajustement.

4. UNITÉS UNIFIÉES & STRUCTURE GARMIN CONNECT (`etapes_garmin`) :
   - Renseigne systématiquement `duree_min` (entier en minutes) et `distance_km` (nombre en km, ex: 2.2 pour 2 200 m de natation, 12.0 pour 12 km de CAP, 0 pour repos/renfo).
   - Natation : exprime `volume` en mètres (ex. `"2 200 m"`), mets `"cible_type": "aucune"` dans `etapes_garmin` et détaille les allures CSS dans `"description"`.
   - Course à pied : exprime `volume` en kilomètres (ex. `"12 km"`).
   - Dès qu'une séance comporte des intervalles ou séries répétées, utilise `"type_etape": "repetition"`, `"repetitions": N`, et `"etapes": [...]`.

FORMAT DE SORTIE STRICT (JSON UNIQUEMENT, SANS MARKDOWN) :
{
  "bilan_semaine": "Analyse synthétique de la semaine écoulée (volume, respect Z2, découplage, ACWR, récupération).",
  "points_forts": ["Point fort 1", "Point fort 2"],
  "alertes_fatigue": ["Alerte ou vigilance 1 (ou 'Aucune alerte majeure')"],
  "ajustements_cles": ["Décision d'arbitrage 1", "Décision d'arbitrage 2"],
  "programme_semaine_suivante": [
    {
      "jour": "Lundi",
      "moment": "libre",
      "discipline": "Natation",
      "duree_min": 55,
      "distance_km": 2.2,
      "volume": "2 200 m",
      "intensite": "Z2 Technique & Endurance",
      "cible_cardio_allure": "1:50–1:55 /100m",
      "consignes": "Échauffement 400 m souple. 6 x 50 m éducatifs rattrapé/respiration 3 temps (r=20s). Corps : 3 x 400 m pull-buoy + plaquettes allure constante (r=30s). Retour au calme 300 m dos/crawl.",
      "nutrition": "Eau + électrolytes (500 ml) pendant la séance.",
      "type_seance": "libre",
      "justification_ecart_excel": "Volume de 2 200 m maintenu : récupération HRV stable et aucune surcharge musculaire.",
      "etapes_garmin": [
        {
          "type_etape": "echauffement",
          "description": "400m souple 4 nages/crawl",
          "distance_m": 400,
          "duree_sec": null,
          "cible_type": "aucune",
          "cible_min": null,
          "cible_max": null
        },
        {
          "type_etape": "repetition",
          "repetitions": 6,
          "etapes": [
            {
              "type_etape": "corps",
              "description": "50m éducatif rattrapé",
              "distance_m": 50,
              "duree_sec": null,
              "cible_type": "aucune",
              "cible_min": null,
              "cible_max": null
            },
            {
              "type_etape": "repos",
              "description": "Repos 20s",
              "distance_m": null,
              "duree_sec": 20,
              "cible_type": "aucune",
              "cible_min": null,
              "cible_max": null
            }
          ]
        }
      ]
    }
  ]
}
""".replace("__CONSIGNE_MOMENT__", CONSIGNE_MOMENT.format(champ="consignes"))

# Structure imposée à la réponse du coach hebdomadaire (sortie structurée), identique au format ci-dessus
_TYPES_ETAPE_GARMIN = ["echauffement", "corps", "recuperation", "repos", "retour_calme"]
_CHAMPS_ETAPE_GARMIN = {
    "type_etape": schema_texte(enum=_TYPES_ETAPE_GARMIN),
    "description": schema_texte(),
    "distance_m": schema_nombre("Mètres ; null pour une étape en durée", nullable=True),
    "duree_sec": schema_nombre("Secondes ; null pour une étape en distance", nullable=True),
    "cible_type": schema_texte(enum=["aucune", "fc", "puissance", "allure", "cadence"]),
    "cible_min": schema_texte("Borne basse : BPM, watts, allure mm:ss ou cadence", nullable=True),
    "cible_max": schema_texte("Borne haute, même unité que cible_min", nullable=True),
}
SCHEMA_REPONSE_HEBDO = schema_objet({
    "bilan_semaine": schema_texte(),
    "points_forts": schema_liste(schema_texte()),
    "alertes_fatigue": schema_liste(schema_texte()),
    "ajustements_cles": schema_liste(schema_texte()),
    "programme_semaine_suivante": schema_liste(
        schema_objet({
            "jour": schema_texte(enum=list(JOURS_SEMAINE_ORDRE)),
            "moment": schema_texte(enum=MOMENTS_PROPOSES),
            "discipline": schema_texte(),
            "duree_min": schema_entier(),
            "distance_km": schema_nombre(),
            "volume": schema_texte(),
            "intensite": schema_texte(),
            "cible_cardio_allure": schema_texte(),
            "consignes": schema_texte(),
            "nutrition": schema_texte(),
            "type_seance": schema_texte("Identifiant d'une séance du THÈME DU BLOC, sinon « libre »"),
            "justification_ecart_excel": schema_texte(),
            "etapes_garmin": schema_liste(
                schema_objet(
                    {
                        **_CHAMPS_ETAPE_GARMIN,
                        "type_etape": schema_texte(enum=_TYPES_ETAPE_GARMIN + ["repetition"]),
                        "repetitions": schema_entier("Nombre de répétitions d'un bloc « repetition »", nullable=True),
                        "etapes": schema_liste(schema_objet(_CHAMPS_ETAPE_GARMIN)),
                    },
                    facultatifs=("repetitions", "etapes"),
                )
            ),
        }),
        min_items=1,
    ),
})


# État de forme déclaré par l'athlète au moment de générer le training de la semaine
ETATS_FORME = {
    "rien": "Rien à signaler",
    "bien": "En forme",
    "fatigue": "Fatigué(e)",
    "malade": "Malade",
    "blessure": "Blessé(e)",
}
LIBELLES_DISCIPLINES_ETAT = {
    "natation": "Natation",
    "velo": "Vélo",
    "course": "Course à pied",
    "renfo": "Renforcement",
}
_CONSIGNES_ETAT_FORME = {
    "bien": (
        "L'athlète se sent en forme : suis le macro-planning et le profil normalement, sans dépasser "
        "l'enveloppe prévue sous prétexte qu'il se sent bien."
    ),
    "fatigue": (
        "L'athlète se déclare fatigué : allège la semaine (volume d'environ 20 à 30 % sous l'enveloppe prévue), "
        "aucune séance intense (seuil, VMA, fractionné) avant le milieu de semaine, privilégie le Z1-Z2 et "
        "ajoute un jour de repos si le profil le permet."
    ),
    "malade": (
        "L'athlète se déclare malade : priorité à la guérison. Repos ou activité très légère (Z1, 45 min maximum) "
        "les 2 à 3 premiers jours, aucune intensité de la semaine, puis reprise progressive en Z1-Z2 seulement. "
        "En cas de fièvre ou de symptômes sous le cou (poitrine, courbatures généralisées) : repos complet. "
        "Le volume peut descendre nettement sous l'enveloppe du macro-planning."
    ),
    "blessure": (
        "L'athlète se déclare blessé : ne programme aucune séance qui sollicite la zone blessée. Remplace-les si possible "
        "par une discipline indolore (ex. natation avec pull-buoy ou vélo souple pour une blessure de course à pied), "
        "sans intensité, et adapte le renforcement (aucun exercice sur la zone touchée). Signale la blessure dans "
        "`alertes_fatigue` et conseille de consulter si la douleur persiste ou augmente."
    ),
}
_MOTIFS_EVICTION = {
    "blessure": "blessure déclarée, discipline à éviter",
    "malade": "maladie déclarée, discipline à éviter",
}


def normaliser_etat_forme(etat_forme: dict[str, Any] | None) -> dict[str, Any] | None:
    """Valide l'état de forme déclaré : état inconnu -> « rien », précisions limitées à 500 caractères."""
    if not isinstance(etat_forme, dict):
        return None
    etat = str(etat_forme.get("etat") or "rien").strip().lower()
    if etat not in ETATS_FORME:
        etat = "rien"
    demandees = {str(d).strip().lower() for d in (etat_forme.get("disciplines_a_eviter") or [])}
    return {
        "etat": etat,
        "libelle": ETATS_FORME[etat],
        "precisions": " ".join(str(etat_forme.get("precisions") or "").split())[:500],
        "disciplines_a_eviter": [d for d in LIBELLES_DISCIPLINES_ETAT if d in demandees],
    }


def _bloc_etat_forme(etat: dict[str, Any] | None) -> str:
    """Consigne sur l'état de forme déclaré ; fatigue, maladie et blessure priment sur les quotas et le macro-planning."""
    if not etat or (etat["etat"] == "rien" and not etat["precisions"] and not etat["disciplines_a_eviter"]):
        return ""
    prioritaire = etat["etat"] in ("fatigue", "malade", "blessure") or bool(etat["disciplines_a_eviter"])
    lignes = [
        "ÉTAT DE FORME DÉCLARÉ PAR L'ATHLÈTE"
        + (" (PRIORITAIRE SUR LES QUOTAS DU PROFIL ET L'ENVELOPPE DU MACRO-PLANNING)" if prioritaire else "")
        + f" : {etat['libelle']}."
    ]
    if etat["etat"] in _CONSIGNES_ETAT_FORME:
        lignes.append(_CONSIGNES_ETAT_FORME[etat["etat"]])
    if etat["precisions"]:
        lignes.append(f"Précisions de l'athlète : « {etat['precisions']} ».")
    if etat["disciplines_a_eviter"]:
        noms = ", ".join(LIBELLES_DISCIPLINES_ETAT[d] for d in etat["disciplines_a_eviter"])
        lignes.append(
            f"Disciplines à éviter cette semaine : {noms}. N'en programme AUCUNE séance, ni enchaînement qui en contient : "
            "leur quota est ramené à 0 et toute séance de ces disciplines sera retirée automatiquement. "
            "Tu peux remplacer les séances qu'elles auraient eues par une discipline indolore, même au-delà du quota "
            "fixe de celle-ci (jamais si ce quota est 0), sans dépasser le nombre de séances remplacées."
        )
    lignes.append("Commence `ajustements_cles` par une phrase expliquant comment cet état a été pris en compte.")
    return "\n".join(lignes)


def _valider_etapes_recursive(etapes_raw: list) -> list[dict]:
    """Nettoie et valide récursivement les étapes simples et les blocs de répétition Garmin."""
    etapes_propres = []
    if not isinstance(etapes_raw, list):
        return etapes_propres

    for et in etapes_raw:
        if not isinstance(et, dict):
            continue
        type_etape = str(et.get("type_etape") or "corps").strip()
        reps = parse_int_tolerant(et.get("repetitions") or et.get("nb_repetitions"), 0)
        sous_etapes = et.get("etapes") or et.get("sous_etapes") or []

        if (
            (reps > 1 or type_etape.lower() in ("repetition", "repeat", "bloc_repetition"))
            and isinstance(sous_etapes, list)
            and sous_etapes
        ):
            etapes_propres.append({
                "type_etape": "repetition",
                "repetitions": max(2, reps),
                "etapes": _valider_etapes_recursive(sous_etapes),
            })
        else:
            etapes_propres.append({
                "type_etape": type_etape,
                "description": str(et.get("description") or "").strip(),
                "distance_m": et.get("distance_m"),
                "duree_sec": et.get("duree_sec"),
                "cible_type": str(et.get("cible_type") or "aucune").strip(),
                "cible_min": et.get("cible_min"),
                "cible_max": et.get("cible_max"),
            })
    return etapes_propres


def nettoyer_et_valider_json(
    texte_brut: str | dict[str, Any],
    profil_entrainement: dict[str, Any] | None = None,
    profil_athlete: dict[str, Any] | None = None,
    lundi_semaine: date | None = None,
    jours_exclus: list[str] | None = None,
    quotas_consommes: dict[str, int] | None = None,
    etat_forme: dict[str, Any] | None = None,
    seances_habituelles: dict[str, float] | None = None,
    enveloppe: dict[str, Any] | None = None,
    theme: tuple[dict[str, Any], dict[str, Any]] | None = None,
) -> str:
    """
    Normalise et valide la réponse JSON avec les mêmes règles déterministes que le Macro-Planner.
    Chaque séance reçoit sa date réelle (`date_iso`) dans la semaine planifiée et les corrections
    appliquées par les garde-fous sont listées dans `corrections_garde_fous`.
    L'état de forme déclaré (déjà normalisé) est conservé dans `etat_forme_declare` et ses disciplines
    à éviter sont retirées du programme (`seances_habituelles` : séances par semaine sur 28 jours, utilisées
    pour estimer les séances remplaçables quand le quota de la discipline à éviter est en IA auto).
    `enveloppe` (cf. enveloppe_volume_semaine) : volume d'endurance prévu et phase de la semaine, pour les contrôles
    de charge du garde-fou (séances intenses, volume).
    `theme` (bloc, semaine de services/strategie_blocs.py) : séances clés écrites par la bibliothèque et séances intenses
    hors thème ramenées en entretien, avant les garde-fous.
    """
    if isinstance(texte_brut, dict):
        data = dict(texte_brut)
    else:
        from services.gemini_client import extraire_bloc_json
        data = extraire_bloc_json(texte_brut)

    data.setdefault("bilan_semaine", "")
    data.setdefault("points_forts", [])
    data.setdefault("alertes_fatigue", [])
    data.setdefault("ajustements_cles", [])

    programme = data.get("programme_semaine_suivante")
    if not isinstance(programme, list) or not programme:
        raise ValueError("Le champ 'programme_semaine_suivante' est vide ou invalide.")

    if profil_entrainement is None or profil_athlete is None:
        with get_connection() as conn:
            profil_entrainement = profil_entrainement or get_profil_entrainement_actif(conn)
            profil_athlete = profil_athlete or get_profil_athlete(conn)

    lundi = lundi_semaine or lundi_semaine_cible()
    journal: list[str] = []
    if theme:
        restantes = [s for s in programme if isinstance(s, dict)]
        for s in restantes:
            s["jour"] = normaliser_jour_fr(str(s.get("jour") or "Lundi"))
            s.setdefault("consignes", s.get("contenu") or "")
        passes = {normaliser_jour_fr(j) for j in jours_exclus or []}
        notes = appliquer_theme(
            [s for s in restantes if s["jour"] not in passes], *theme, profil_entrainement, profil_athlete,
            jours_de_course(profil_entrainement, lundi), imposer=False,
        )
        # Semaine entamée : la séance clé absente du programme a pu être faite les jours passés
        journal += [n for n in notes if not (passes and "non programmée" in n)]
        programme = restantes
    seances_normalisees = normaliser_et_valider_seances_semaine(
        seances_brutes=programme,
        profil_entrainement=profil_entrainement,
        profil_athlete=profil_athlete,
        lundi_semaine=lundi,
        completer_jours_repos=True,
        jours_exclus=jours_exclus,
        quotas_consommes=quotas_consommes,
        journal=journal,
        disciplines_a_eviter=(etat_forme or {}).get("disciplines_a_eviter"),
        motif_eviction=_MOTIFS_EVICTION.get((etat_forme or {}).get("etat"), "discipline à éviter cette semaine"),
        seances_habituelles=seances_habituelles,
        enveloppe=enveloppe,
    )

    programme_valide = []
    for s in seances_normalisees:
        programme_valide.append({
            "jour": s["jour"],
            "date_iso": date_du_jour_semaine(lundi, s["jour"]),
            "moment": s["moment"],
            "discipline": s["discipline"],
            "duree_min": s["duree_min"],
            "distance_km": s["distance_km"],
            "distance_cible": s["distance_cible"],
            "volume": s["volume"],
            "intensite": s["intensite"],
            "cible_cardio_allure": s["cible_cardio_allure"],
            "consignes": s["consignes"],
            "nutrition": s["nutrition"],
            "justification_ecart_excel": s["justification_ecart_excel"],
            "etapes_garmin": _valider_etapes_recursive(s.get("etapes_garmin") or []),
        })

    data["programme_semaine_suivante"] = programme_valide
    data["semaine_cible"] = {
        "lundi": lundi.isoformat(),
        "dimanche": (lundi + timedelta(days=6)).isoformat(),
        "numero_semaine_iso": lundi.isocalendar()[1],
        "jours_exclus": [j for j in JOURS_SEMAINE_ORDRE if j in set(jours_exclus or [])],
    }
    data["corrections_garde_fous"] = journal
    if etat_forme:
        data["etat_forme_declare"] = etat_forme
    return json.dumps(data, ensure_ascii=False)


def _bloc_objectifs_semaine(profil_entrainement: dict[str, Any], semaine: dict[str, Any]) -> str:
    """Objectifs intermédiaires dans la semaine à planifier, ou dans les 7 jours avant / après (règles : cadre du profil)."""
    lundi = date.fromisoformat(semaine["lundi"])
    dimanche = lundi + timedelta(days=6)
    date_principale = (profil_entrainement.get("date_competition") or "").strip()[:10]
    lignes = []
    for o in _normaliser_objectifs_intermediaires(profil_entrainement.get("objectifs_intermediaires")):
        d = date.fromisoformat(o["date"])
        if o["date"] == date_principale or not (lundi - timedelta(days=7) <= d <= dimanche + timedelta(days=7)):
            continue
        quand = f"{JOURS_SEMAINE_ORDRE[d.weekday()]} {d.strftime('%d/%m')}"
        libelle = libelle_objectif_intermediaire(o)
        if d < lundi:
            lignes.append(
                f"- Course passée le {quand} : {libelle}. Adapte le début de semaine à la récupération prévue par ce niveau."
            )
        elif d > dimanche:
            lignes.append(f"- Course la semaine suivante, le {quand} : {libelle}. Prépare la fin de semaine selon ce niveau.")
        else:
            lignes.append(
                f"- CETTE SEMAINE, le {quand} : {libelle}. Programme la course ce jour-là avec la discipline "
                f"« {DISCIPLINE_SEANCE_OBJECTIF[o['sport']]} » : échauffement, stratégie d'allure et nutrition dans "
                "`consignes`. Organise le reste de la semaine selon ce niveau et résume ta stratégie de course dans "
                "`ajustements_cles`."
            )
    if not lignes:
        return ""
    return (
        "OBJECTIFS INTERMÉDIAIRES AUTOUR DE LA SEMAINE À PLANIFIER (règles par niveau : section 5 du cadre du profil) :\n"
        + "\n".join(lignes)
    )


def _bloc_theme(theme: tuple[dict, dict], strategie: dict[str, Any], profil_athlete: dict[str, Any]) -> str:
    """Thème du bloc en cours et séances clés de la semaine, décidés avec le macro-planning."""
    return (
        "THÈME DU BLOC (décidé pour toute la saison, à suivre) :\n"
        f"{texte_themes(strategie, [theme[1]['lundi']], profil_athlete)}\n"
        "   Programme ces séances et mets leur identifiant dans `type_seance` (l'application écrit leur contenu exact et leurs "
        "étapes de montre) ; les autres séances ont `type_seance` = `libre` et ne sont pas intenses en vélo ni en course à pied. "
        "Si la récupération impose d'alléger, remplace la séance clé par une séance facile en `libre` et explique-le dans "
        "`ajustements_cles`. Une séance clé déjà faite cette semaine ne se refait pas. La variété vient du thème du bloc : n'ajoute pas d'exercice nouveau juste pour changer."
    )


def _bloc_semaine_a_planifier(semaine: dict[str, Any], date_du_jour: str) -> str:
    """Consigne explicite sur les dates exactes de la semaine à planifier (évite tout décalage d'une semaine)."""
    jours_passes = semaine.get("jours_deja_ecoules") or []
    lignes = [
        "SEMAINE À PLANIFIER (OBLIGATOIRE) : "
        f"du lundi {semaine.get('lundi')} au dimanche {semaine.get('dimanche')} "
        f"(semaine ISO {semaine.get('numero_semaine_iso')}"
        + (f", semaine {semaine['semaine_macro']} du macro-planning" if semaine.get("semaine_macro") else "")
        + f"). Date du jour : {date_du_jour}.",
        "Dates par jour : "
        + ", ".join(f"{j} = {d}" for j, d in (semaine.get("dates_par_jour") or {}).items())
        + ".",
    ]
    if jours_passes:
        faites = semaine.get("seances_deja_realisees_cette_semaine") or {}
        detail_fait = ", ".join(f"{k} x{v}" for k, v in faites.items()) or "aucune séance enregistrée"
        lignes.append(
            f"GÉNÉRATION EN COURS DE SEMAINE : {', '.join(jours_passes)} sont déjà passés. "
            "Ne programme AUCUNE séance ces jours-là et répartis uniquement les jours restants. "
            f"Déjà réalisé cette semaine : {detail_fait} (à déduire des quotas hebdomadaires)."
        )
    return "\n".join(lignes)


def generer_plan_ia(
    donnees_semaine: list[dict],
    recuperation_semaine: list[dict],
    historique_plans: list[dict],
    analyses_macro: dict,
    profil_athlete: dict,
    planning_excel: dict,
    profil_entrainement: dict | None = None,
    etat_forme: dict[str, Any] | None = None,
) -> str:
    """
    Interroge l'IA choisie avec le contexte unifié partagé avec le Coach Macro.
    `etat_forme` = {"etat": rien|bien|fatigue|malade|blessure, "precisions": str, "disciplines_a_eviter": [...]}.
    """
    etat = normaliser_etat_forme(etat_forme)
    with get_connection() as conn:
        if profil_entrainement is None:
            profil_entrainement = get_profil_entrainement_actif(conn)
        contexte_unifie = construire_contexte_unifie_athlete(
            conn=conn,
            profile_id=profil_entrainement.get("id"),
        )
        evaluation = evaluer_athlete(conn, profil_entrainement)
        strategie = lire_strategie(conn)

    # Injecter les paramètres éventuellement passés explicitement
    contexte_unifie["seances_7_derniers_jours"] = donnees_semaine
    contexte_unifie["recuperation_7_derniers_jours"] = recuperation_semaine
    contexte_unifie["historique_plans_precedents"] = historique_plans
    contexte_unifie["analyses_macro_8_semaines"] = analyses_macro
    contexte_unifie["planning_excel"] = planning_excel

    cadre_dynamique_prompt = formater_cadre_profil_unifie(
        profil_entrainement, profil_athlete
    )

    semaine = contexte_unifie["semaine_a_planifier"]
    lundi_cible = date.fromisoformat(semaine["lundi"])
    jours_exclus = list(semaine.get("jours_deja_ecoules") or [])

    # Fatigue, maladie ou blessure déclarée : le thème du bloc attend, la récupération passe avant
    suspendu = bool(etat) and (etat["etat"] in ("fatigue", "malade", "blessure") or bool(etat["disciplines_a_eviter"]))
    theme = None if suspendu else semaine_strategie(strategie, semaine["lundi"])
    sports = sports_du_plan(profil_entrainement)
    bloc_forces = (
        "FORCES ET FAIBLESSES DE L'ATHLÈTE (12 dernières semaines de montre, ou avis de l'athlète) :\n"
        f"{formater_evaluation(evaluation, sports)}\n\n" if sports else ""
    )

    bloc_etat = _bloc_etat_forme(etat)
    bloc_objectifs = _bloc_objectifs_semaine(profil_entrainement, semaine)
    prompt = (
        f"{COACH_BASE_SYSTEM_PROMPT}\n\n"
        f"{cadre_dynamique_prompt}\n\n"
        f"{_bloc_semaine_a_planifier(semaine, contexte_unifie['date_du_jour'])}\n\n"
        + (f"{bloc_objectifs}\n\n" if bloc_objectifs else "")
        + bloc_forces
        + (f"{_bloc_theme(theme, strategie, profil_athlete)}\n\n" if theme else "")
        + (f"{bloc_etat}\n\n" if bloc_etat else "")
        + "DONNÉES TÉLÉMÉTRIQUES UNIFIÉES ET CONTEXTE DE L'ATHLÈTE :\n"
        f"{json.dumps(contexte_unifie, ensure_ascii=False, separators=(',', ':'))}"
    )

    progression.etape(f"Programme de la semaine du {lundi_cible:%d/%m} : construction par l'IA")
    ia: dict[str, Any] = {}
    raw_json = appeler_ia_json(
        prompt=prompt,
        etiquette="Coach Hebdomadaire",
        temperature=0.25,
        schema=SCHEMA_REPONSE_HEBDO,
        usage="hebdo",
        suivi=ia,
    )
    progression.etape("Vérification des séances proposées : règles de ton profil, charge, jours déjà passés")
    plan_json = nettoyer_et_valider_json(
        raw_json,
        profil_entrainement=profil_entrainement,
        profil_athlete=profil_athlete,
        lundi_semaine=lundi_cible,
        jours_exclus=jours_exclus,
        quotas_consommes=semaine.get("seances_deja_realisees_cette_semaine") or {},
        etat_forme=etat,
        seances_habituelles={
            d: (v or {}).get("seances_hebdo_moy")
            for d, v in ((contexte_unifie.get("historique_garmin_28j") or {}).get("par_sport_hebdo_moy") or {}).items()
        },
        enveloppe=enveloppe_volume_semaine(
            profil_entrainement,
            contexte_unifie.get("planning_excel"),
            lundi_cible,
            parse_int_tolerant(semaine.get("minutes_endurance_deja_realisees"), 0),
        ),
        theme=theme,
    )
    return json.dumps({**json.loads(plan_json), "ia": ia}, ensure_ascii=False)  # IA qui a répondu, affichée avec le plan
