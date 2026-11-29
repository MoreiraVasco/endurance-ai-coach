import json
import re
import time
from datetime import datetime
from google import genai
from google.genai import types
import config

GEMINI_API_KEY = (
    getattr(config, "GEMINI_API_KEY", None)
    or getattr(config, "GOOGLE_API_KEY", None)
    or ""
)
GEMINI_MODEL = getattr(config, "GEMINI_MODEL", "gemini-2.5-flash")

COACH_SYSTEM_PROMPT = """Tu es un entraîneur expert de triathlon longue distance (Ironman) et physiologiste du sport.
Tu prépares un athlète pour un Ironman complet prévu le 8 mai 2027.

RÈGLES ABSOLUES DE PROGRAMMATION ET D'ARBITRAGE :
1. CONTRAINTES STRICTES DE L'ATHLÈTE (NON NÉGOCIABLES) :
   - Course à pied : exprimer systématiquement le volume en kilomètres (jamais uniquement en minutes) et maintenir les séances d'endurance fondamentale strictement sous le plafond cardiaque Z2 (<= plafond_z2_bpm, soit 149 BPM par défaut).
   - Natation : planifier obligatoirement les séances de natation le Lundi et le Jeudi (2 séances par semaine).
   - Vélo en semaine : séances en salle sur Body Bike (exprimées en durée et intensité/cadence/FC, en intégrant l'absence de capteur de puissance en salle).
   - Week-end : séparer la sortie longue vélo et la sortie longue course à pied (sauf si un enchaînement / Brick court est explicitement prévu le samedi en phase spécifique).
   - Musculation : prendre en compte la fatigue neuromusculaire des séances de musculation enregistrées (tonnage, groupes musculaires) avant de placer une séance intense en course à pied ou natation.

2. ANALYSE TÉLÉMÉTRIQUE ET CHARGE :
   - Utilise les seuils physiologiques exacts (`profil_athlete` : FTP, allure seuil CAP, CSS natation, plafond Z2) pour calculer les allures, puissances et fréquences cardiaques cibles.
   - Évalue la charge via l'ACWR (`analyses_macro_8_semaines.acwr` : optimal 0,80–1,30 ; vigilance > 1,30 ; surcharge > 1,50), le découplage aérobie isolé hors 10' d'échauffement (< 5 % stable, > 5 % dérive), l'évolution du Facteur d'Efficacité (EF) et l'état de récupération nocturne (HRV, FC repos, sommeil, Training Readiness).

3. FEUILLE DE ROUTE EXCEL ET JUSTIFICATION SÉANCE PAR SÉANCE (`planning_excel`) :
   - Le planning Excel (`semaine_a_planifier` et `seances_reference_excel`) est un cadre macroscopique théorique préparé à l'avance sans visibilité sur la fatigue actuelle. La télémétrie Garmin et la musculation ont toujours priorité sur le tableur.
   - Construis intégralement le contenu original et les étapes Garmin de chaque séance à partir des seuils physiologiques : ne te contente jamais de recopier une structure figée.
   - Pour CHAQUE séance de `programme_semaine_suivante`, remplis obligatoirement `"justification_ecart_excel"` avec la même rigueur, qu'il y ait modification ou maintien :
     * Si tu modifies le volume, la distance, l'intensité, le jour ou la présence d'une séance par rapport à `seances_reference_excel`, explique précisément pourquoi en citant les métriques ou règles concernées (ex. : "Passage de 75 min à 10 km Z2 <= 149 BPM : découplage isolé à 6,4 % sur la dernière sortie et jambes sollicitées en musculation mardi").
     * Si tu conserves le volume et l'intensité prévus dans l'Excel, justifie pourquoi les voyants physiologiques permettent de valider cette charge (ex. : "Enveloppe de 60 min Z2 maintenue : ACWR stable à 1,05, HRV dans la norme et découplage < 3 %").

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
      "justification_ecart_excel": "Volume de 2 200 m maintenu par rapport à l'Excel : récupération HRV stable et aucune surcharge musculaire sur le haut du corps.",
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

        if (reps > 1 or type_etape.lower() in ("repetition", "repeat", "bloc_repetition")) and isinstance(sous_etapes, list) and sous_etapes:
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
) -> str:
    """Interroge Gemini avec l'ensemble du contexte physiologique et retourne le JSON validé."""
    cle_api = (GEMINI_API_KEY or "").strip()
    if not cle_api:
        raise ValueError("GEMINI_API_KEY manquante dans config.py.")

    aujourd_hui = datetime.now()
    date_course = datetime(2027, 5, 8)
    jours_restants = (date_course.date() - aujourd_hui.date()).days
    semaines_restantes = round(jours_restants / 7.0, 1)

    contexte = {
        "date_du_jour": aujourd_hui.strftime("%Y-%m-%d"),
        "objectif_ironman": {
            "date": "2027-05-08",
            "jours_restants": jours_restants,
            "semaines_restantes": semaines_restantes,
        },
        "profil_athlete": profil_athlete,
        "analyses_macro_8_semaines": analyses_macro,
        "planning_excel": planning_excel,
        "seances_7_derniers_jours": donnees_semaine,
        "recuperation_7_derniers_jours": recuperation_semaine,
        "historique_plans_precedents": historique_plans,
    }

    prompt = (
        f"{COACH_SYSTEM_PROMPT}\n\n"
        "DONNÉES DE L'ATHLÈTE POUR ANALYSE ET PLANIFICATION :\n"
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