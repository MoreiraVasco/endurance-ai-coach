# Mentions légales

## Licence

Le code d'Endurance AI Coach est distribué sous **licence MIT** (fichier [LICENSE](LICENSE)). Chacun peut l'utiliser,
le copier, le modifier et le redistribuer, y compris dans un cadre commercial. La seule condition est de garder la
mention de copyright et le texte de la licence dans toute copie.

Le texte anglais du fichier LICENSE est le seul qui fait foi. La traduction ci-dessous est donnée à titre
d'information :

> Copyright (c) 2026 MoreiraVasco
>
> L'autorisation est accordée, gratuitement, à toute personne qui obtient une copie de ce logiciel et des fichiers
> de documentation associés (le « Logiciel »), de traiter le Logiciel sans restriction. Cela comprend, sans s'y
> limiter, les droits d'utiliser, de copier, de modifier, de fusionner, de publier, de distribuer, de sous-licencier
> et de vendre des copies du Logiciel. Les personnes à qui le Logiciel est fourni ont les mêmes droits, aux
> conditions suivantes :
>
> la mention de copyright ci-dessus et la présente autorisation doivent figurer dans toutes les copies ou parties
> substantielles du Logiciel.
>
> LE LOGICIEL EST FOURNI « EN L'ÉTAT », SANS GARANTIE D'AUCUNE SORTE, EXPLICITE OU IMPLICITE. CELA COMPREND, SANS S'Y
> LIMITER, LES GARANTIES DE QUALITÉ MARCHANDE, D'ADÉQUATION À UN USAGE PARTICULIER ET D'ABSENCE DE CONTREFAÇON. EN
> AUCUN CAS LES AUTEURS OU LES TITULAIRES DU COPYRIGHT NE PEUVENT ÊTRE TENUS RESPONSABLES DE TOUTE RÉCLAMATION, DE
> TOUT DOMMAGE OU DE TOUTE AUTRE RESPONSABILITÉ, QUE CE SOIT DANS LE CADRE D'UN CONTRAT, D'UN DÉLIT OU AUTRE,
> DÉCOULANT DU LOGICIEL, DE SON UTILISATION OU D'AUTRES OPÉRATIONS SUR LE LOGICIEL.

Cette exclusion de garantie et de responsabilité s'applique dans les limites permises par la loi applicable.

## Composants tiers

L'application s'appuie sur des bibliothèques libres, chacune sous sa propre licence. Elles sont toutes compatibles
avec la licence MIT : MIT, BSD, Apache 2.0, PSF, et MPL 2.0 pour certifi, embarqué sans modification.

| Où                                         | Composants                                                                             | Textes des licences                                                                                       |
|--------------------------------------------|----------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------|
| Interface, servie localement               | Tailwind CSS, Chart.js                                                                 | [static/vendor/LICENCES.txt](static/vendor/LICENCES.txt)                                                  |
| Code Python, installé avec `pip`           | bibliothèques de [requirements.txt](requirements.txt) et leurs dépendances             | fournis par chaque paquet installé                                                                        |
| Programme Windows (installateur)           | Python et toutes les bibliothèques embarquées                                          | fichier `LICENCES_TIERCES.txt` du dossier d'installation, produit par `deploiement/windows/licences_tierces.py` |

## Marques

Garmin et Garmin Connect sont des marques de Garmin Ltd. ou de ses filiales. COROS est une marque de COROS
Wearables Inc. Google et Gemini sont des marques de Google LLC. OpenAI, ChatGPT, GPT, Anthropic, Claude, Mistral AI,
OpenRouter, Ollama et toute autre marque citée appartiennent à leurs propriétaires.

Ces noms servent uniquement à désigner les services auxquels l'application se connecte. Endurance AI Coach est un
projet indépendant : il n'est ni affilié à ces sociétés, ni approuvé, ni sponsorisé par elles, ni par aucun
organisateur de courses. Les formats d'épreuve sont décrits par leurs distances (par exemple « Triathlon longue
distance (3,8 / 180 / 42,2 km) »), sans nom de marque d'organisateur.

## Services tiers

Chaque utilisateur se connecte avec ses propres comptes et ses propres clés. Il reste soumis aux conditions
d'utilisation de ces services :

* **Garmin Connect** est joint par la bibliothèque communautaire `garminconnect`, qui n'est pas une interface
  officielle de Garmin. Garmin peut la modifier ou la bloquer à tout moment.
* **COROS** est joint par son serveur officiel, avec l'autorisation donnée par l'utilisateur sur le site de COROS.
* **L'IA choisie par l'utilisateur** reçoit, à chaque génération, le profil, les séances et les mesures nécessaires au
  coach : fréquence cardiaque, poids, ressentis. Selon son choix, ces données vont à Google (Gemini), OpenAI,
  Anthropic, Mistral AI, OpenRouter et au fournisseur du modèle choisi, ou à un autre service dont il saisit
  l'adresse. Si une IA de secours est réglée, elle les reçoit aussi quand elle prend le relais. Chaque service a ses
  propres conditions sur la conservation et l'utilisation de ces données : à lire avant de s'en servir.
* **Une IA locale** ne les envoie qu'à la machine dont l'utilisateur saisit l'adresse.
* **Google Gemini, offre gratuite :** d'après les conditions de Google en vigueur lors de la rédaction, les
  contenus envoyés avec l'offre gratuite de l'API Gemini peuvent servir à améliorer les produits de Google et être
  lus par des relecteurs humains. À éviter pour des données qu'on ne veut pas partager. L'offre payante ne les
  utilise pas de cette façon.

## Données personnelles

* Chacun installe et utilise l'application sur sa propre machine. L'auteur ne reçoit aucune donnée : il n'y a ni
  compte, ni mesure d'audience, ni serveur central.
* Les données restent sur la machine où l'application tourne :
  * base SQLite ;
  * clés chiffrées par Windows (DPAPI), ou protégées par les droits du fichier sous Linux ;
  * sessions des montres.

  Elles ne sortent que vers les services ci-dessus, à la demande de l'utilisateur.
* La seule requête automatique est la recherche d'une nouvelle version, sur l'API publique de GitHub. Comme pour
  toute connexion, GitHub voit l'adresse IP.
* Si tu installes l'application pour d'autres personnes, par exemple sur un serveur partagé, c'est toi qui traites
  leurs données, dont des données de santé, au sens du RGPD. Informe-les et obtiens leur accord.

## Avertissement santé

Endurance AI Coach n'est pas un dispositif médical et ne remplace ni un médecin ni un entraîneur diplômé. Les plans
et les conseils sont générés automatiquement par l'application et par une intelligence artificielle : ils peuvent
être inadaptés ou faux. Avant de commencer ou d'intensifier un entraînement, demande l'avis d'un médecin. Arrête-toi
et consulte en cas de douleur, de malaise ou de doute.
