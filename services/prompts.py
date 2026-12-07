import json
from datetime import date, timedelta
from typing import Any

from core.database import JOURS_SEMAINE_ORDRE, get_connection
from core.repositories import get_profil_athlete, get_profil_entrainement_actif
from core.utils import date_du_jour_semaine, lundi_semaine_cible, parse_int_tolerant
from services.coach_unifier import (
    LIBELLES_DISCIPLINES_FIXES,
    LIBELLES_REGLES_AGENCEMENT,
    appeler_gemini_json,
    construire_contexte_unifie_athlete,
    formater_cadre_profil_unifie,
    normaliser_et_valider_seances_semaine,
)


def formater_profil_pour_prompt(
    profil_entrainement: dict, profil_athlete: dict | None = None
) -> str:
    """Délègue au formateur unifié partagé avec le Macro-Planner."""
    return formater_cadre_profil_unifie(profil_entrainement, profil_athlete)


COACH_BASE_SYSTEM_PROMPT = """Tu es un entraîneur expert de triathlon, cyclisme, course à pied et physiologiste du sport.
Tu construis le programme hebdomadaire sur mesure de l'athlète en totale cohérence avec le CADRE UNIFIÉ DU PROFIL D'ENTRAÎNEMENT ACTIF, la télémétrie Garmin/musculation et l'enveloppe du Macro-Planning (`planning_excel`).

RÈGLES MÉTHODOLOGIQUES ABSOLUES :
1. UNITÉ AVEC LE MACRO-PLANNING & RESPECT DU PROFIL ACTIF :
   - Applique exactement les quotas hebdomadaires (fixes vs IA_AUTO par discipline), les jours fixes, les jours de repos obligatoires, les plafonds de sortie longue et les règles d'agencement.
   - Prends en compte la fatigue neuromusculaire des séances de musculation (tonnage, groupes musculaires, RPE) avant de placer une séance intense.
   - Si deux séances tombent le même jour (ex. Natation + Course à pied), crée deux objets distincts dans `programme_semaine_suivante` avec le même `jour`.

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
      "discipline": "Natation",
      "duree_min": 55,
      "distance_km": 2.2,
      "volume": "2 200 m",
      "intensite": "Z2 Technique & Endurance",
      "cible_cardio_allure": "1:50–1:55 /100m",
      "consignes": "Échauffement 400 m souple. 6 x 50 m éducatifs rattrapé/respiration 3 temps (r=20s). Corps : 3 x 400 m pull-buoy + plaquettes allure constante (r=30s). Retour au calme 300 m dos/crawl.",
      "nutrition": "Eau + électrolytes (500 ml) pendant la séance.",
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
"""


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
) -> str:
    """
    Normalise et valide la réponse JSON avec les mêmes règles déterministes que le Macro-Planner.
    Chaque séance reçoit sa date réelle (`date_iso`) dans la semaine planifiée et les corrections
    appliquées par les garde-fous sont listées dans `corrections_garde_fous`.
    """
    if isinstance(texte_brut, dict):
        data = dict(texte_brut)
    else:
        from services.coach_unifier import extraire_bloc_json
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
    seances_normalisees = normaliser_et_valider_seances_semaine(
        seances_brutes=programme,
        profil_entrainement=profil_entrainement,
        profil_athlete=profil_athlete,
        lundi_semaine=lundi,
        completer_jours_repos=True,
        jours_exclus=jours_exclus,
        quotas_consommes=quotas_consommes,
        journal=journal,
    )

    programme_valide = []
    for s in seances_normalisees:
        programme_valide.append({
            "jour": s["jour"],
            "date_iso": date_du_jour_semaine(lundi, s["jour"]),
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
    return json.dumps(data, ensure_ascii=False)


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
) -> str:
    """Interroge Gemini avec le contexte unifié partagé avec le Coach Macro."""
    with get_connection() as conn:
        if profil_entrainement is None:
            profil_entrainement = get_profil_entrainement_actif(conn)
        contexte_unifie = construire_contexte_unifie_athlete(
            conn=conn,
            profile_id=profil_entrainement.get("id"),
        )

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

    prompt = (
        f"{COACH_BASE_SYSTEM_PROMPT}\n\n"
        f"{cadre_dynamique_prompt}\n\n"
        f"{_bloc_semaine_a_planifier(semaine, contexte_unifie['date_du_jour'])}\n\n"
        "DONNÉES TÉLÉMÉTRIQUES UNIFIÉES ET CONTEXTE DE L'ATHLÈTE :\n"
        f"{json.dumps(contexte_unifie, ensure_ascii=False, separators=(',', ':'))}"
    )

    raw_json = appeler_gemini_json(
        prompt=prompt,
        etiquette="Coach Hebdomadaire",
        temperature=0.25,
    )
    return nettoyer_et_valider_json(
        raw_json,
        profil_entrainement=profil_entrainement,
        profil_athlete=profil_athlete,
        lundi_semaine=lundi_cible,
        jours_exclus=jours_exclus,
        quotas_consommes=semaine.get("seances_deja_realisees_cette_semaine") or {},
    )