import { state } from "./state.js";
import { parseJsonResponse } from "./api.js";
import { afficherToast, changerOnglet, chargerDashboard, zoneTexteBouton } from "./main.js";
import { enregistrerProfilSiModifie, fermerModalObjectif } from "./ui_profile.js";
import { exigerIA, ouvrirFenetreSelonErreur } from "./ui_connexions.js";
import { demarrerSuivi } from "./ui_progression.js";

export async function genererMacroPlanningExcelIA(btn = null, { weeks = null, profileId = null } = {}) {
  // Sans IA connectée, la fenêtre ⚙ Connexions s'ouvre à la place
  if (!(await exigerIA())) return;

  const selectSem =
    btn?.parentElement?.querySelector("select") ||
    document.getElementById("macro-ia-weeks-select-active") ||
    document.getElementById("macro-ia-weeks-select");

  let nbSemaines = 8;
  if (weeks !== null && weeks !== undefined) {
    nbSemaines = Number(weeks);
  } else if (selectSem) {
    const parsed = parseInt(selectSem.value, 10);
    nbSemaines = Number.isNaN(parsed) ? 8 : parsed;
  }

  // Si lancé depuis la modale Objectif & Profil, utilise le profil sélectionné dans la modale
  const estDansModalObjectif = Boolean(btn?.closest("#objectif-modal"));
  if (estDansModalObjectif && !(await enregistrerProfilSiModifie())) return;
  let idProfil = profileId ?? state.profilEntrainementActif?.id ?? null;
  if (estDansModalObjectif && state.profilObjectifEditionId) {
    idProfil = state.profilObjectifEditionId;
  }

  const zoneTexte = btn ? zoneTexteBouton(btn) : null;
  const txtOrig = zoneTexte ? zoneTexte.innerText : "";
  if (btn) {
    btn.disabled = true;
    zoneTexte.innerText = "Génération IA...";
  }

  const libelleHorizon = nbSemaines === 0 ? "jusqu'à la course" : `${nbSemaines} sem.`;
  const idProfilAvant = state.profilEntrainementActif?.id ?? null;
  // Panneau d'avancement : étapes de la génération, relues sur le serveur pendant l'attente
  const suivi = demarrerSuivi(
    `Macro-planning IA (${libelleHorizon})`,
    "Construit par blocs de 8 semaines : 1 à 2 min par bloc, bien plus avec une IA locale. Si l'IA sature, les " +
      "semaines déjà obtenues sont gardées et reprises à la relance."
  );

  try {
    const params = new URLSearchParams({ weeks: String(nbSemaines), suivi: suivi.id });
    if (idProfil !== null && idProfil !== undefined) {
      params.set("profile_id", String(idProfil));
    }

    const response = await fetch(`/api/macro-plan/export-xlsx?${params.toString()}`, {
      method: "POST",
    });

    if (!response.ok) {
      await parseJsonResponse(response, "Erreur génération macro-planning");
    }

    const disposition = response.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="([^"]+)"/);
    const filename = match ? match[1] : `Macro_Planning_IA_${nbSemaines || "auto"}sem.xlsx`;

    const reprises = Number(response.headers.get("X-Macro-Semaines-Reprises") || 0);
    const iaUtilisee = decodeURIComponent(response.headers.get("X-Macro-IA") || "");
    const blob = await response.blob();
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
    await suivi.terminer(true);

    if (typeof fermerModalObjectif === "function") {
      fermerModalObjectif();
    }
    await chargerDashboard();
    changerOnglet("excel");
    // Le serveur active le profil pour lequel le plan a été construit (référence du Coach Hebdo)
    const profilActif = state.profilEntrainementActif;
    const profilChange =
      idProfil !== null && idProfilAvant !== null && profilActif && Number(profilActif.id) !== Number(idProfilAvant);
    afficherToast(
      `Macro-planning IA (${libelleHorizon}) généré${iaUtilisee ? ` avec ${iaUtilisee}` : ""} et téléchargé !` +
        (reprises ? ` ${reprises} semaines reprises de la génération interrompue (non redemandées à l'IA).` : "") +
        (profilChange ? ` Le profil « ${profilActif.nom_profil} » est maintenant le profil actif.` : ""),
      "success"
    );
  } catch (err) {
    await suivi.terminer(false, err.message);
    afficherToast("Erreur génération Excel IA : " + err.message, "error", true);
    ouvrirFenetreSelonErreur(err.message);
  } finally {
    if (btn) {
      btn.disabled = false;
      zoneTexte.innerText = txtOrig;
    }
  }
}