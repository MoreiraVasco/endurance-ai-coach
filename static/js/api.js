export async function parseJsonResponse(res, fallbackMsg = "Erreur serveur") {
  const rawText = await res.text();
  let data = {};
  if (rawText) {
    try {
      data = JSON.parse(rawText);
    } catch {
      throw new Error(rawText.slice(0, 180) || `${fallbackMsg} (HTTP ${res.status})`);
    }
  }
  if (!res.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((e) => `${e.loc?.join(".")}: ${e.msg}`).join(" | ")
      : data.detail || `${fallbackMsg} (HTTP ${res.status})`;
    throw new Error(detail);
  }
  return data;
}

export async function apiFetchDashboard() {
  const res = await fetch("/api/dashboard");
  return parseJsonResponse(res, "Erreur chargement dashboard");
}

export async function apiSaveProfilObjectif(profilId, payload) {
  const url = profilId ? `/api/profils/${profilId}` : "/api/profils";
  const method = profilId ? "PUT" : "POST";
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  return parseJsonResponse(res, "Erreur enregistrement profil");
}

export async function apiActiverProfilObjectif(profilId) {
  const res = await fetch(`/api/profils/${profilId}/activer`, { method: "POST" });
  return parseJsonResponse(res, "Erreur activation profil");
}

export async function apiSupprimerProfilObjectif(profilId) {
  const res = await fetch(`/api/profils/${profilId}`, { method: "DELETE" });
  return parseJsonResponse(res, "Erreur suppression profil");
}

export async function apiGenererTrameProfil() {
  const res = await fetch("/api/generer-planning-excel-profil", { method: "POST" });
  return parseJsonResponse(res, "Erreur génération trame");
}

export async function apiSaveProfilAthlete(payload) {
  const res = await fetch("/api/profil", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  return parseJsonResponse(res, "Erreur lors de la mise à jour du profil");
}

export async function apiRecalculerZ2Auto() {
  const res = await fetch("/api/profil/recalculer-z2-auto", { method: "POST" });
  return parseJsonResponse(res, "Erreur lors du calcul Z2 automatique");
}

export async function apiImporterPlanningExcel(formData) {
  const res = await fetch("/api/importer-planning-excel", {
    method: "POST",
    body: formData
  });
  return parseJsonResponse(res, "Erreur import Excel");
}

export async function apiPatchSeanceExcel(seanceId, payload) {
  const res = await fetch(`/api/planning-excel/seance/${seanceId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  return parseJsonResponse(res, "Erreur mise à jour séance Excel");
}

export async function apiSaveMusculation(editId, payload) {
  const url = editId ? `/api/musculation/${encodeURIComponent(editId)}` : "/api/musculation";
  const method = editId ? "PUT" : "POST";
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  return parseJsonResponse(res, "Erreur enregistrement musculation");
}

export async function apiPostAction(url, corps = null) {
  const options = { method: "POST" };
  if (corps) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(corps);
  }
  const res = await fetch(url, options);
  return parseJsonResponse(res, "Erreur exécution action");
}

// Envoi d'une séance du plan sur la montre choisie (Garmin ou COROS)
export async function apiEnvoyerSeanceMontre(seance, disciplinesAvant = []) {
  const res = await fetch("/api/envoyer-seance-montre", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ seance, disciplines_avant: disciplinesAvant })
  });
  return parseJsonResponse(res, "Erreur envoi vers la montre");
}

// Montre connectée (Garmin ou COROS)
export async function apiGetMontre() {
  const res = await fetch("/api/montre");
  return parseJsonResponse(res, "Erreur lecture de la montre");
}

export async function apiChoisirMarqueMontre(marque) {
  const res = await fetch("/api/montre", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ marque })
  });
  return parseJsonResponse(res, "Erreur choix de la montre");
}

export async function apiDemarrerConnexionCoros() {
  const res = await fetch("/api/montre/coros/connexion", { method: "POST" });
  return parseJsonResponse(res, "Erreur connexion COROS");
}

export async function apiVerifierConnexionCoros() {
  const res = await fetch("/api/montre/coros/connexion/verifier", { method: "POST" });
  return parseJsonResponse(res, "Erreur vérification COROS");
}

export async function apiDeconnecterCoros() {
  const res = await fetch("/api/montre/coros/deconnexion", { method: "POST" });
  return parseJsonResponse(res, "Erreur déconnexion COROS");
}

export async function apiDiagnosticCoros() {
  const res = await fetch("/api/montre/coros/diagnostic", { method: "POST" });
  return parseJsonResponse(res, "Erreur diagnostic COROS");
}

// Compte Garmin connecté depuis le site (fenêtre ⌚) : le mot de passe ne sert qu'à ouvrir la session
function posterJson(url, corps) {
  return fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(corps)
  });
}

export async function apiConnecterGarmin(email, motDePasse) {
  const res = await posterJson("/api/montre/garmin/connexion", { email, mot_de_passe: motDePasse });
  return parseJsonResponse(res, "Erreur connexion Garmin");
}

export async function apiValiderCodeGarmin(code) {
  const res = await posterJson("/api/montre/garmin/code", { code });
  return parseJsonResponse(res, "Erreur code Garmin");
}

export async function apiAnnulerConnexionGarmin() {
  const res = await fetch("/api/montre/garmin/annuler", { method: "POST" });
  return parseJsonResponse(res, "Erreur annulation Garmin");
}

export async function apiDeconnecterGarmin() {
  const res = await fetch("/api/montre/garmin/deconnexion", { method: "POST" });
  return parseJsonResponse(res, "Erreur déconnexion Garmin");
}

// Clés API Gemini saisies sur le site (fenêtre ⚙) : une seule est utilisée à la fois. Le serveur ne renvoie
// jamais une clé, seulement sa fin.
export async function apiGetConnexions() {
  const res = await fetch("/api/connexions");
  return parseJsonResponse(res, "Erreur lecture des connexions");
}

export async function apiAjouterCleGemini(cle, nom) {
  const res = await posterJson("/api/connexions/gemini/cles", { cle, nom });
  return parseJsonResponse(res, "Erreur ajout de la clé");
}

export async function apiActiverCleGemini(idCle) {
  const res = await fetch(`/api/connexions/gemini/cles/${encodeURIComponent(idCle)}/activer`, { method: "POST" });
  return parseJsonResponse(res, "Erreur changement de clé");
}

export async function apiRenommerCleGemini(idCle, nom) {
  const res = await fetch(`/api/connexions/gemini/cles/${encodeURIComponent(idCle)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ nom })
  });
  return parseJsonResponse(res, "Erreur renommage de la clé");
}

export async function apiSupprimerCleGemini(idCle) {
  const res = await fetch(`/api/connexions/gemini/cles/${encodeURIComponent(idCle)}`, { method: "DELETE" });
  return parseJsonResponse(res, "Erreur suppression de la clé");
}

export async function apiImporterCleEnv() {
  const res = await fetch("/api/connexions/gemini/importer-env", { method: "POST" });
  return parseJsonResponse(res, "Erreur reprise de la clé du fichier .env");
}

export async function apiGetActiviteDetail(actId) {
  const res = await fetch(`/api/activite/${encodeURIComponent(actId)}`);
  return parseJsonResponse(res, "Séance introuvable");
}

export async function apiSupprimerActivite(actId) {
  const res = await fetch(`/api/activite/${encodeURIComponent(actId)}`, { method: "DELETE" });
  return parseJsonResponse(res, "Erreur suppression séance");
}

export async function apiRestaurerActivite(actId) {
  const res = await fetch(`/api/activite/${encodeURIComponent(actId)}/restaurer`, { method: "POST" });
  return parseJsonResponse(res, "Erreur restauration");
}

// Guide de démarrage (premier lancement)
export async function apiLireAccueil() {
  const res = await fetch("/api/accueil");
  return parseJsonResponse(res, "Erreur chargement du guide de démarrage");
}

export async function apiTerminerAccueil() {
  const res = await fetch("/api/accueil/terminer", { method: "POST" });
  return parseJsonResponse(res, "Erreur fin du guide de démarrage");
}

// Nouvelle version du programme Windows installé
export async function apiLireMiseAJour() {
  const res = await fetch("/api/mise-a-jour");
  return parseJsonResponse(res, "Erreur vérification de mise à jour");
}
