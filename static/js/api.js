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

export async function apiEnvoyerWorkoutGarmin(seance) {
  const res = await fetch("/api/envoyer-workout-garmin", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ seance })
  });
  return parseJsonResponse(res, "Erreur envoi Garmin");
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
