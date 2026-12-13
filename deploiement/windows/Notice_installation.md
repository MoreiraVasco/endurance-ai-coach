# Installer Endurance AI Coach

Coach d'entraînement avec IA pour le triathlon, le vélo, la course à pied et la natation. Il fonctionne sur **Windows 10 ou 11**.

## 1. Télécharger

Télécharge le fichier `EnduranceAICoach-Setup-….exe` depuis le lien reçu.

Si ton navigateur indique que le fichier est rarement téléchargé, choisis **Conserver**. Il faut parfois passer par le menu « … » du téléchargement.

## 2. Installer

1. Ouvre le fichier téléchargé.
2. Windows peut afficher « Windows a protégé votre ordinateur ». C'est normal pour une petite application sans signature payante : clique sur **Informations complémentaires**, puis sur **Exécuter quand même**.
3. Laisse cochée la case « Créer une icône sur le Bureau », puis clique sur **Installer**. Aucun mot de passe administrateur n'est demandé.
4. À la fin, laisse cochée la case « Ouvrir Endurance AI Coach », puis clique sur **Terminer**.

## 3. Premier lancement : le guide de démarrage

L'application s'ouvre dans sa propre fenêtre, avec un guide en quatre étapes. Clique sur une étape pour la faire.

1. **L'IA du coach.** Le plus simple est Google Gemini, gratuit : va sur [aistudio.google.com/apikey](https://aistudio.google.com/apikey) avec ton compte Google. Clique sur « Create API key », copie la clé, puis colle-la dans l'application. Tu peux aussi choisir GPT, Claude, Mistral, une autre IA, ou une IA installée chez toi.
2. **Ta montre.**
   * **Garmin :** l'e-mail et le mot de passe de ton compte Garmin Connect, puis le code que Garmin envoie parfois par e-mail.
   * **COROS :** la page officielle de COROS s'ouvre dans ton navigateur. Connecte-toi, puis reviens dans l'application.
3. **Ton objectif.** Ta course, ton volume d'entraînement par semaine et tes jours fixes.
4. **Tes seuils (facultatif).** FTP, allures et plafond cardiaque, si tu les connais.

Ensuite, deux boutons en haut de l'écran :

* **Sync** importe tes séances, ton sommeil et ta récupération.
* **Générer Training IA** prépare ton programme de la semaine.

Tu pourras revenir au guide depuis le bouton ⚙ (Connexions).

## Bon à savoir

* **Tes données restent sur ton ordinateur.** Elles sont rangées dans `%LOCALAPPDATA%\Endurance AI Coach`. Pour préparer tes programmes, l'application envoie à l'IA que tu as choisie, avec ta clé, ce dont le coach a besoin : séances, récupération et objectif. Ta clé est enregistrée chiffrée avec ton compte Windows. Pour la montre, l'application garde seulement la session de connexion, jamais ton mot de passe.
* **Limite de la clé gratuite.** La clé gratuite de Gemini a une limite d'utilisation par jour. Si le coach indique que la limite est atteinte, réessaie le lendemain, ou ajoute une deuxième IA dans ⚙ et clique sur **Secours** : elle prendra le relais toute seule.
* **IA payantes.** Les abonnements ChatGPT et Claude ne suffisent pas : GPT et Claude demandent une clé API, facturée à l'usage par leur fournisseur.
* **Mise à jour.** Quand une nouvelle version sort, un bandeau te la propose en haut de l'application. Clique sur **Mettre à jour** : l'application se ferme, s'installe toute seule, puis se rouvre. Tes données sont gardées.
* **Désinstaller.** Va dans Paramètres > Applications > Endurance AI Coach > Désinstaller. Tes données sont gardées, sauf si tu choisis de les effacer à ce moment-là.
* **En cas de souci,** envoie le fichier `%LOCALAPPDATA%\Endurance AI Coach\journal\endurance-coach.log` à la personne qui t'a donné l'application. Il ne sert qu'au dépannage : l'application n'y écrit ni ta clé ni ton mot de passe.
