import json
import re
import time
from datetime import datetime
from google import genai
from google.genai import types
import config
from database import (
    calculer_echeance_et_phase,
    get_connection,
    get_profil_entrainement_actif,
)

GEMINI_API_KEY = (
    getattr(config, "GEMINI_API_KEY", None)
    or getattr(config, "GOOGLE_API_KEY", None)
    or ""
)
GEMINI_MODEL = getattr(config, "GEMINI_MODEL", "gemini-2.5-flash")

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


def formater_profil_pour_prompt(
    profil_entrainement: dict, profil_athlete: dict | None = None
) -> str:
    """
    Génère dynamiquement le bloc de contraintes, d'objectifs, de quotas et d'échéance
    injecté dans le prompt du Coach IA à partir du profil d'entraînement actif.
    """
    p = profil_entrainement or {}
    plafond_z2 = (profil_athlete or {}).get("plafond_z2_bpm")

    nom_profil = p.get("nom_profil") or "Profil actif"
    nom_comp = p.get("nom_competition") or "Objectif principal"
    format_epreuve = p.get("format_epreuve") or "Triathlon / Endurance"
    date_comp = (p.get("date_competition") or "").strip()
    obj_principal = p.get("objectif_principal") or "Progression aérobie régulière et régularité"
    obj_chrono = p.get("objectif_chrono") or "Non spécifié"

    echeance = p.get("echeance") or calculer_echeance_et_phase(date_comp)
    if echeance.get("valide"):
        jours_restants = echeance["jours_restants"]
        semaines_restantes = echeance["semaines_restantes"]
        phase_periodisation = echeance["phase_periodisation"]
        ligne_echeance = (
            f"Date cible : {date_comp} (J-{jours_restants} jours / {semaines_restantes} semaines) "
            f"— Phase de périodisation calculée : {phase_periodisation}"
        )
    else:
        ligne_echeance = (
            f"Date cible : {date_comp or 'Non fixée'} — "
            f"Phase : {echeance.get('phase_periodisation', 'Développement général')}"
        )

    quotas_ia_auto = bool(p.get("quotas_ia_auto"))
    sortie_longue_ia_auto = bool(p.get("sortie_longue_ia_auto"))

    nb_nat = int(p.get("nb_natation") or 0)
    nb_velo = int(p.get("nb_velo") or 0)
    nb_cap = int(p.get("nb_course") or 0)
    nb_renfo = int(p.get("nb_renfo") or 0)
    total_seances = nb_nat + nb_velo + nb_cap + nb_renfo

    vol_h = float(p.get("volume_hebdo_cible_h") or 0.0)
    vol_min = int(round(vol_h * 60))
    max_velo_min = int(p.get("duree_max_sortie_longue_velo") or 0)
    max_cap_km = float(p.get("distance_max_sortie_longue_cap") or 0.0)

    # Formatage des jours fixes imposés
    jours_fixes = p.get("jours_fixes") or {}
    lignes_jours_fixes = []
    for disc_key, jours_list in jours_fixes.items():
        if jours_list:
            label_disc = LIBELLES_DISCIPLINES_FIXES.get(
                disc_key.lower(), disc_key.capitalize()
            )
            lignes_jours_fixes.append(f"     * {label_disc} : {', '.join(jours_list)}")
    bloc_jours_fixes = (
        "\n".join(lignes_jours_fixes)
        if lignes_jours_fixes
        else "     * Aucun jour fixe imposé (répartition libre selon la récupération)."
    )

    # Formatage des jours de repos obligatoires
    jours_repos = p.get("jours_repos") or []
    txt_repos = (
        ", ".join(jours_repos)
        if jours_repos
        else "Aucun jour de repos imposé (placer au minimum 1 journée allégée ou off selon la fatigue)"
    )

    # Formatage des règles d'agencement
    regles_raw = p.get("regles_agencement") or []
    lignes_regles = []
    for r in regles_raw:
        texte_regle = LIBELLES_REGLES_AGENCEMENT.get(r, r)
        if r == "z2_strict_endurance" and plafond_z2:
            texte_regle = texte_regle.replace("plafond_z2_bpm", f"{plafond_z2} BPM")
        lignes_regles.append(f"     * {texte_regle}")
    bloc_regles = (
        "\n".join(lignes_regles)
        if lignes_regles
        else "     * Équilibrer l'alternance charge / récupération sur la semaine."
    )

    materiel = (p.get("materiel_disponible") or "").strip() or "Équipement standard triathlon."
    consignes_libres = (p.get("consignes_specifiques") or "").strip() or "Aucune consigne particulière."

    if quotas_ia_auto:
        titre_sec2 = "2. VOLUME HEBDOMADAIRE & RÉPARTITION DES SÉANCES (MODE IA AUTO ACTIVÉ) :"
        bloc_quotas_txt = (
            "   - Quotas hebdomadaires par discipline : OPTIMISATION LIBRE PAR LE COACH IA.\n"
            "     * L'athlète t'a délégué le choix optimal du nombre de séances par discipline (Natation, Vélo, Course à pied, Renforcement).\n"
            "     * Détermine le nombre exact de séances et leur équilibre selon le format de l'épreuve, la phase de périodisation, le volume cible ({vol_h} h), l'ACWR et la récupération nocturne, tout en honorant les éventuels jours fixes et jours de repos."
        ).format(vol_h=vol_h)
    else:
        titre_sec2 = f"2. VOLUME HEBDOMADAIRE & QUOTAS STRICTEMENT ATTENDUS ({total_seances} séances/semaine) :"
        bloc_quotas_txt = (
            "   - Quotas hebdomadaires par discipline :\n"
            f"     * Natation : {nb_nat} séance(s)\n"
            f"     * Vélo : {nb_velo} séance(s)\n"
            f"     * Course à pied : {nb_cap} séance(s)\n"
            f"     * Renforcement / Musculation : {nb_renfo} séance(s)"
        )

    if sortie_longue_ia_auto:
        bloc_sl_txt = (
            "   - Durée / distance des sorties longues : CALIBRAGE PROGRESSIF LIBRE PAR LE COACH IA.\n"
            "     * L'athlète t'a délégué l'optimisation de la durée de la sortie longue vélo et de la distance de la sortie longue course à pied.\n"
            "     * Calibre-les de manière progressive et sécurisée en fonction de l'échéance (J-jours), de la phase de périodisation, de l'historique récent des sorties longues, de l'ACWR et de la fatigue."
        )
    else:
        bloc_sl_txt = (
            "   - Plafonds de sécurité sur les sorties longues (ne jamais dépasser) :\n"
            f"     * Sortie longue vélo maximale : {max_velo_min} min ({round(max_velo_min / 60.0, 1)} h)\n"
            f"     * Sortie longue course à pied maximale : {max_cap_km} km"
        )

    return f"""CADRE DYNAMIQUE DU PROFIL D'ENTRAÎNEMENT ACTIF (« {nom_profil} ») :
1. COMPÉTITION & PÉRIODISATION :
   - Épreuve : {nom_comp} — Format : {format_epreuve}
   - {ligne_echeance}
   - Objectif principal : {obj_principal}
   - Objectif chronométrique : {obj_chrono}

{titre_sec2}
   - Enveloppe horaire cible de référence : {vol_h} h / semaine (soit ~{vol_min} min), à moduler à la baisse en cas d'alerte fatigue/ACWR ou de semaine d'assimilation.
{bloc_quotas_txt}
{bloc_sl_txt}

3. CONTRAINTES D'AGENDA & RÈGLES D'AGENCEMENT (NON NÉGOCIABLES) :
   - Jours fixes imposés par discipline :
{bloc_jours_fixes}
   - Jours de repos obligatoires (marquer « Repos » sans séance) : {txt_repos}
   - Règles d'agencement à respecter impérativement :
{bloc_regles}

4. MATÉRIEL & ENVIRONNEMENT DISPONIBLE :
   - {materiel}

5. CONSIGNES SPÉCIFIQUES DU COACH / PRÉVENTION / NUTRITION :
   - {consignes_libres}"""


COACH_BASE_SYSTEM_PROMPT = """Tu es un entraîneur expert de triathlon, cyclisme, course à pied et physiologiste du sport.
Tu construis le programme hebdomadaire sur mesure de l'athlète en respectant scrupuleusement le CADRE DYNAMIQUE DU PROFIL D'ENTRAÎNEMENT ACTIF fourni ci-dessous ainsi que sa télémétrie réelle.

RÈGLES MÉTHODOLOGIQUES ABSOLUES :
1. RESPECT DU PROFIL ACTIF & DE LA FATIGUE :
   - Applique exactement les quotas hebdomadaires, les jours fixes, les jours de repos obligatoires, les plafonds de sortie longue, le matériel disponible et les consignes spécifiques du profil d'entraînement actif.
   - Prends en compte la fatigue neuromusculaire des séances de musculation/renforcement enregistrées (tonnage, groupes musculaires) avant de placer une séance intense en course à pied, vélo ou natation.

2. ANALYSE TÉLÉMÉTRIQUE ET CHARGE :
   - Utilise les seuils physiologiques exacts (`profil_athlete` : FTP, allure seuil CAP, CSS natation, plafond Z2) pour calculer les allures, puissances et fréquences cardiaques cibles.
   - Évalue la charge via l'ACWR (`analyses_macro_8_semaines.acwr` : optimal 0,80–1,30 ; vigilance > 1,30 ; surcharge > 1,50), le découplage aérobie isolé hors 10' d'échauffement (< 5 % stable, > 5 % dérive), l'évolution du Facteur d'Efficacité (EF) et l'état de récupération nocturne (HRV, FC repos, sommeil, Training Readiness).

3. FEUILLE DE ROUTE EXCEL ET JUSTIFICATION SÉANCE PAR SÉANCE (`planning_excel`) :
   - Si `planning_excel.actif` est vrai, le planning Excel (`semaine_a_planifier` et `seances_reference_excel`) sert de repère macroscopique théorique. La télémétrie Garmin, la musculation et les règles du profil actif ont toujours priorité sur le tableur.
   - Construis intégralement le contenu original et les étapes Garmin de chaque séance à partir des seuils physiologiques : ne te contente jamais de recopier une structure figée.
   - Pour CHAQUE séance de `programme_semaine_suivante`, remplis obligatoirement `"justification_ecart_excel"` avec la même rigueur, qu'il y ait modification, maintien ou absence d'Excel :
     * Si tu modifies le volume, la distance, l'intensité ou le jour par rapport à `seances_reference_excel`, explique précisément pourquoi en citant les métriques ou règles concernées.
     * Si tu conserves le volume et l'intensité prévus, justifie pourquoi les voyants physiologiques valident cette charge.

4. STRUCTURE GARMIN CONNECT (`etapes_garmin`) :
   - Pour chaque séance d'endurance (Natation, Vélo, Course à pied), génère la liste complète des étapes structurées pour l'envoi vers la montre Garmin.
   - Dès qu'une séance comporte du fractionné, des intervalles ou des séries d'éducatifs répétés, utilise OBLIGATOIREMENT un objet de répétition (`"type_etape": "repetition"`, `"repetitions": N`, et `"etapes": [...]` contenant l'étape d'effort et l'étape de récupération/repos).
   - Renseigne toujours `"description"` (consigne courte lisible sur l'écran de la montre).
   - En natation, mets toujours `"cible_type": "aucune"` (Garmin ne gère pas les cibles d'allure/FC sur les étapes piscine) et indique les allures/éducatifs dans `"description"`.
   - En course à pied et vélo, utilise `"cible_type"` parmi `"fc"`, `"allure"` (en sec/km, ex. 330 pour 5:30/km), `"puissance"` (en Watts), `"cadence"` (en rpm) ou `"aucune"`.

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
      "volume": "2 200 m",
      "intensite": "Z2 Technique & Endurance",
      "cible_cardio_allure": "1:50–1:55 /100m",
      "consignes": "Échauffement 400 m souple. 6 x 50 m éducatifs rattrapé/respiration 3 temps (r=20s). Corps : 3 x 400 m pull-buoy + plaquettes allure constante (r=30s). Retour au calme 300 m dos/crawl.",
      "nutrition": "Eau + électrolytes (500 ml) pendant la séance.",
      "justification_ecart_excel": "Volume de 2 200 m maintenu : récupération HRV stable et aucune surcharge musculaire sur le haut du corps.",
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
        reps = int(et.get("repetitions") or et.get("nb_repetitions") or 0)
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


def nettoyer_et_valider_json(texte_brut: str) -> str:
    """Extrait, normalise et valide la structure JSON renvoyée par Gemini."""
    propre = (texte_brut or "").strip()
    if propre.startswith("```"):
        propre = re.sub(r"^```(?:json)?\s*", "", propre)
        propre = re.sub(r"\s*```$", "", propre)

    data = json.loads(propre)
    if not isinstance(data, dict):
        raise ValueError("La réponse du coach IA n'est pas un objet JSON valide.")

    data.setdefault("bilan_semaine", "")
    data.setdefault("points_forts", [])
    data.setdefault("alertes_fatigue", [])
    data.setdefault("ajustements_cles", [])

    programme = data.get("programme_semaine_suivante")
    if not isinstance(programme, list) or not programme:
        raise ValueError("Le champ 'programme_semaine_suivante' est vide ou invalide.")

    programme_valide = []
    for s in programme:
        if not isinstance(s, dict):
            continue
        seance_propre = {
            "jour": str(s.get("jour") or "Lundi").strip(),
            "discipline": str(s.get("discipline") or "Course à pied").strip(),
            "volume": str(s.get("volume") or "").strip(),
            "intensite": str(s.get("intensite") or "").strip(),
            "cible_cardio_allure": str(s.get("cible_cardio_allure") or "").strip(),
            "consignes": str(s.get("consignes") or "").strip(),
            "nutrition": str(s.get("nutrition") or "").strip(),
            "justification_ecart_excel": str(s.get("justification_ecart_excel") or "").strip(),
            "etapes_garmin": _valider_etapes_recursive(s.get("etapes_garmin") or []),
        }
        programme_valide.append(seance_propre)

    data["programme_semaine_suivante"] = programme_valide
    return json.dumps(data, ensure_ascii=False)


def generer_plan_ia(
    donnees_semaine: list[dict],
    recuperation_semaine: list[dict],
    historique_plans: list[dict],
    analyses_macro: dict,
    profil_athlete: dict,
    planning_excel: dict,
    profil_entrainement: dict | None = None,
) -> str:
    """Interroge Gemini avec l'ensemble du contexte physiologique + profil d'entraînement actif."""
    cle_api = (GEMINI_API_KEY or "").strip()
    if not cle_api:
        raise ValueError("GEMINI_API_KEY manquante dans config.py.")

    if profil_entrainement is None:
        with get_connection() as conn:
            profil_entrainement = get_profil_entrainement_actif(conn)

    aujourd_hui = datetime.now()
    date_comp = (profil_entrainement.get("date_competition") or "").strip()
    echeance = calculer_echeance_et_phase(date_comp, aujourd_hui.date())

    cadre_dynamique_prompt = formater_profil_pour_prompt(
        profil_entrainement, profil_athlete
    )

    contexte = {
        "date_du_jour": aujourd_hui.strftime("%Y-%m-%d"),
        "profil_entrainement_actif": {
            "nom_profil": profil_entrainement.get("nom_profil"),
            "nom_competition": profil_entrainement.get("nom_competition"),
            "format_epreuve": profil_entrainement.get("format_epreuve"),
            "date_competition": date_comp,
            "jours_restants": echeance.get("jours_restants"),
            "semaines_restantes": echeance.get("semaines_restantes"),
            "phase_periodisation": echeance.get("phase_periodisation"),
            "objectif_principal": profil_entrainement.get("objectif_principal"),
            "objectif_chrono": profil_entrainement.get("objectif_chrono"),
            "quotas_ia_auto": bool(profil_entrainement.get("quotas_ia_auto")),
            "quotas_hebdomadaires": (
                "Optimisation libre par le Coach IA"
                if profil_entrainement.get("quotas_ia_auto")
                else {
                    "natation": profil_entrainement.get("nb_natation"),
                    "velo": profil_entrainement.get("nb_velo"),
                    "course": profil_entrainement.get("nb_course"),
                    "renfo": profil_entrainement.get("nb_renfo"),
                }
            ),
            "volume_hebdo_cible_h": profil_entrainement.get("volume_hebdo_cible_h"),
            "sortie_longue_ia_auto": bool(profil_entrainement.get("sortie_longue_ia_auto")),
            "plafonds_sortie_longue": (
                "Calibrage progressif libre par le Coach IA"
                if profil_entrainement.get("sortie_longue_ia_auto")
                else {
                    "velo_max_min": profil_entrainement.get("duree_max_sortie_longue_velo"),
                    "cap_max_km": profil_entrainement.get("distance_max_sortie_longue_cap"),
                }
            ),
            "jours_fixes": profil_entrainement.get("jours_fixes"),
            "jours_repos": profil_entrainement.get("jours_repos"),
            "regles_agencement": profil_entrainement.get("regles_agencement"),
            "materiel_disponible": profil_entrainement.get("materiel_disponible"),
            "consignes_specifiques": profil_entrainement.get("consignes_specifiques"),
        },
        "profil_athlete": profil_athlete,
        "analyses_macro_8_semaines": analyses_macro,
        "planning_excel": planning_excel,
        "seances_7_derniers_jours": donnees_semaine,
        "recuperation_7_derniers_jours": recuperation_semaine,
        "historique_plans_precedents": historique_plans,
    }

    prompt = (
        f"{COACH_BASE_SYSTEM_PROMPT}\n\n"
        f"{cadre_dynamique_prompt}\n\n"
        "DONNÉES TÉLÉMÉTRIQUES ET CONTEXTE DE L'ATHLÈTE POUR ANALYSE ET PLANIFICATION :\n"
        f"{json.dumps(contexte, ensure_ascii=False)}"
    )

    utiliser_vertex = False
    client = genai.Client(api_key=cle_api, vertexai=utiliser_vertex)

    for tentative in range(1, 5):
        debut = time.time()
        print(
            f"[{datetime.now().strftime('%H:%M:%S')}] Tentative {tentative}/4 : appel Gemini en cours...",
            flush=True,
        )
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
            json_valide = nettoyer_et_valider_json(response.text or "")
            print(
                f"[{datetime.now().strftime('%H:%M:%S')}] Succès en {round(time.time() - debut, 1)} s.",
                flush=True,
            )
            return json_valide
        except Exception as e:
            err_str = str(e)
            print(
                f"[{datetime.now().strftime('%H:%M:%S')}] Échec tentative {tentative} : {err_str[:140]}",
                flush=True,
            )
            if not utiliser_vertex and "API_KEY_INVALID" in err_str and cle_api.startswith("AQ."):
                utiliser_vertex = True
                client = genai.Client(api_key=cle_api, vertexai=True)
                continue
            if ("503" in err_str or "UNAVAILABLE" in err_str) and tentative < 4:
                time.sleep(3 * tentative)
                continue
            raise