import { ETATS_FORME, NIVEAUX_OBJECTIF, state } from "./state.js";
import * as api from "./api.js";
import { genererMacroPlanningExcelIA } from "./macroPlanExport.js";

import {
  ouvrirModalObjectif,
  fermerModalObjectif,
  peuplerSelecteurProfilsObjectif,
  selectionnerProfilObjectifForm,
  nouveauProfilObjectif,
  remplirFormulaireObjectif,
  toggleModeIaProfilObjectif,
  toggleFormatPersonnalise,
  majCompteurSeancesObjectif,
  majApercuEcheanceObjectif,
  renderSelecteursJoursObjectif,
  toggleJourFixeObjectif,
  toggleJourReposObjectif,
  collecterPayloadProfilObjectif,
  enregistrerProfilObjectif,
  activerProfilObjectifSelectionne,
  ajouterObjectifIntermediaire,
  majObjectifIntermediaire,
  renderObjectifsIntermediaires,
  supprimerObjectifIntermediaire,
  supprimerProfilObjectifSelectionne,
  genererTrameDepuisProfil,
  ouvrirModalProfil,
  fermerModalProfil,
  renderProfilAthlete,
  enregistrerProfilAthlete,
  recalculerZ2AutoSite
} from "./ui_profile.js";
import {
  styleBadgeDiscipline,
  changerSousOngletExcel,
  majCompteurSousOngletExcel,
  changerModeVueQuotidien,
  allerSemaineCibleExcel,
  ouvrirSemaineDansQuotidien,
  naviguerSemaineExcel,
  reinitialiserFiltresExcel,
  styleBadgeStatutExcel,
  correspondDisciplineExcel,
  renderPageProgrammeExcel,
  renderPlanningQuotidienExcel,
  renderLigneSeanceExcel,
  changerStatutSeanceExcel,
  ouvrirModalNoteExcel,
  fermerModalNoteExcel,
  enregistrerNoteSeanceExcel,
  renderVueMacroHebdoExcel,
  renderReperesEtNutritionExcel,
  renderReglesEtFeuillesBrutesExcel,
  selectionnerFeuilleBruteExcel,
  renderFeuilleBruteActive,
  importerPlanningExcel
} from "./ui_planning.js";
import {
  ouvrirModalMuscu,
  fermerModalMuscu,
  genererOptionsExercices,
  renderExercicesMuscu,
  ajouterExerciceMuscu,
  supprimerExerciceMuscu,
  ajouterSerieMuscu,
  supprimerSerieMuscu,
  ajusterSerieMuscu,
  definirSerieMuscu,
  choisirExerciceMuscu,
  dupliquerSeanceMuscu,
  enregistrerMusculation,
  renderPlanIA,
  filtrerHistorique,
  renderActivites,
  supprimerSeance,
  ouvrirModalCorbeille,
  fermerModalCorbeille,
  restaurerSeance,
  formaterDureeMin,
  ouvrirDetailSeance,
  renderDetailMusculation,
  ouvrirEditionMusculation,
  renderDetailTelemetryChart,
  renderDetailZonesFC,
  renderDetailLaps,
  fermerDetailDrawer,
  renderGraphiques
} from "./ui_dashboard.js";

export { api };

export function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

export function afficherToast(message, type = "info", persistant = false) {
  const el = document.getElementById("toast-container");
  if (!el) return;
  if (state.toastTimer) clearTimeout(state.toastTimer);

  el.classList.remove(
    "hidden",
    "bg-slate-900/95",
    "border-sky-500/50",
    "text-sky-200",
    "bg-emerald-950/95",
    "border-emerald-500/50",
    "text-emerald-200",
    "bg-rose-950/95",
    "border-rose-500/50",
    "text-rose-200"
  );

  if (type === "success") {
    el.classList.add("bg-emerald-950/95", "border-emerald-500/50", "text-emerald-200");
  } else if (type === "error") {
    el.classList.add("bg-rose-950/95", "border-rose-500/50", "text-rose-200");
  } else {
    el.classList.add("bg-slate-900/95", "border-sky-500/50", "text-sky-200");
  }

  el.innerText = message;
  if (!persistant) {
    state.toastTimer = setTimeout(() => el.classList.add("hidden"), 6000);
  }
}

export function formaterDateFr(dateIso) {
  if (!dateIso || dateIso.length < 10) return "";
  const [y, m, d] = dateIso.slice(0, 10).split("-");
  const mois = [
    "",
    "Jan",
    "Fév",
    "Mar",
    "Avr",
    "Mai",
    "Juin",
    "Juil",
    "Août",
    "Sep",
    "Oct",
    "Nov",
    "Déc"
  ];
  return `${parseInt(d, 10)} ${mois[parseInt(m, 10)] || m} ${y}`;
}

export function majCompteARebours() {
  const badge = document.getElementById("countdown-badge");
  const headerLabel = document.getElementById("header-profil-actif-label");
  const subHeader = document.getElementById("header-subtitle");
  if (!badge) return;

  const p = state.profilEntrainementActif;
  if (!p) {
    badge.innerText = "Aucun objectif configuré";
    return;
  }

  if (headerLabel) {
    headerLabel.innerText = p.nom_profil || "Profil actif";
  }

  // Prochain objectif intermédiaire (course pendant la prépa)
  const badgeInter = document.getElementById("objectif-intermediaire-badge");
  if (badgeInter) {
    const d = new Date();
    const aujourdHui = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const prochain = (p.objectifs_intermediaires || []).find(
      (o) => o.date >= aujourdHui && o.date !== p.date_competition
    );
    if (prochain) {
      const jours = Math.round(
        (new Date(`${prochain.date}T12:00:00`) - new Date(`${aujourdHui}T12:00:00`)) / 86400000
      );
      badgeInter.innerText = `${prochain.nom} • ${formaterDateFr(prochain.date)} • ${jours ? `J-${jours}` : "aujourd'hui"}`;
      badgeInter.title = `Objectif intermédiaire — envie de performer : ${NIVEAUX_OBJECTIF[prochain.niveau] || ""}`;
      badgeInter.classList.remove("hidden");
    } else {
      badgeInter.classList.add("hidden");
    }
  }

  const nomComp = p.nom_competition || p.nom_profil || "Objectif";
  const quotasResume = p.quotas_ia_auto
    ? "Séances optimisées par l'IA"
    : [
        `${p.quotas_ia_auto_natation ? "IA" : p.nb_natation} Nat`,
        `${p.quotas_ia_auto_velo ? "IA" : p.nb_velo} Vélo`,
        `${p.quotas_ia_auto_course ? "IA" : p.nb_course} CAP`,
        `${p.quotas_ia_auto_renfo ? "IA" : p.nb_renfo} Renfo`
      ].join(", ");
  const ech = p.echeance || {};
  if (ech.valide && ech.jours_restants !== null && ech.jours_restants !== undefined) {
    const signe = ech.jours_restants >= 0 ? `J-${ech.jours_restants}` : `J+${Math.abs(ech.jours_restants)}`;
    badge.innerText = `${nomComp} • ${formaterDateFr(p.date_competition)} • ${signe}`;
    badge.title = `${ech.phase_periodisation || ""} (${ech.semaines_restantes} semaines)`;
    if (subHeader) {
      subHeader.innerText = `${ech.phase_periodisation || "Préparation"} • Cible ${p.volume_hebdo_cible_h} h/sem. (${quotasResume})`;
    }
  } else {
    badge.innerText = `${nomComp} • ${p.format_epreuve || "Profil actif"}`;
    if (subHeader) {
      subHeader.innerText = `Cible ${p.volume_hebdo_cible_h} h/sem. (${quotasResume})`;
    }
  }
}

export function changerOnglet(nom) {
  const onglets = ["plan", "excel", "charts", "history"];
  onglets.forEach((key) => {
    const panel = document.getElementById(`tab-panel-${key}`);
    const btn = document.getElementById(`tab-btn-${key}`);
    if (!panel || !btn) return;

    if (key === nom) {
      panel.classList.remove("hidden");
      btn.classList.remove("text-slate-400", "hover:text-slate-200");
      btn.classList.add("bg-sky-500", "text-slate-950");
    } else {
      panel.classList.add("hidden");
      btn.classList.remove("bg-sky-500", "text-slate-950");
      btn.classList.add("text-slate-400", "hover:text-slate-200");
    }
  });

  if (window.location.hash !== `#${nom}`) {
    history.replaceState(null, "", `#${nom}`);
  }

  if (nom === "charts") {
    if (state.macroVolumeChartInstance) state.macroVolumeChartInstance.resize();
    if (state.efChartInstance) state.efChartInstance.resize();
    if (state.chartInstance) state.chartInstance.resize();
  }
}

// ---------------------------------------------------------------------------
// État de forme déclaré avant la génération du training hebdomadaire
// ---------------------------------------------------------------------------
const AIDES_ETAT_FORME = {
  rien: "Le coach suit ton profil et le macro-planning.",
  bien: "Le coach suit le macro-planning, sans charge supplémentaire.",
  fatigue: "Semaine allégée : volume réduit et pas d'intensité en début de semaine.",
  malade: "Priorité à la guérison : repos ou séances très légères, puis reprise progressive.",
  blessure: "Coche les sports qui font mal : leurs séances seront retirées et le coach pourra les remplacer par un sport sans douleur. Décris la blessure ci-dessous."
};
const EXEMPLES_ETAT_FORME = {
  rien: "ex. déplacement mercredi, pas de piscine possible",
  bien: "ex. bien récupéré de la sortie longue",
  fatigue: "ex. grosse semaine de travail, mal dormi",
  malade: "ex. rhume sans fièvre depuis lundi",
  blessure: "ex. douleur au genou droit en descente depuis jeudi (4/10), vélo sans douleur"
};
// Un état déclaré il y a moins de 14 jours (ex. blessure en cours) est proposé à nouveau
const DUREE_RAPPEL_ETAT_MS = 14 * 24 * 3600 * 1000;

export function ouvrirModalEtatForme() {
  const dateRapport = state.dateDernierRapport ? new Date(state.dateDernierRapport.replace(" ", "T")) : null;
  const recent = state.dernierEtatForme && dateRapport && Date.now() - dateRapport.getTime() < DUREE_RAPPEL_ETAT_MS;
  const etat = recent ? state.dernierEtatForme : { etat: "rien", precisions: "", disciplines_a_eviter: [] };

  document.getElementById("etat-forme-select").value = ETATS_FORME[etat.etat] ? etat.etat : "rien";
  document.getElementById("etat-forme-precisions").value = etat.precisions || "";
  document.querySelectorAll('input[name="etat-forme-discipline"]').forEach((cb) => {
    cb.checked = (etat.disciplines_a_eviter || []).includes(cb.value);
  });
  majChampsEtatForme();
  document.getElementById("etat-forme-modal").classList.remove("hidden");
}

export function fermerModalEtatForme() {
  document.getElementById("etat-forme-modal").classList.add("hidden");
}

export function majChampsEtatForme() {
  const etat = document.getElementById("etat-forme-select").value;
  document.getElementById("etat-forme-aide").innerText = AIDES_ETAT_FORME[etat] || "";
  document.getElementById("etat-forme-precisions").placeholder = EXEMPLES_ETAT_FORME[etat] || EXEMPLES_ETAT_FORME.rien;
  document.getElementById("etat-forme-disciplines-bloc").classList.toggle("hidden", etat !== "blessure");
}

function lireEtatFormeSaisi() {
  const etat = document.getElementById("etat-forme-select").value;
  return {
    etat,
    precisions: document.getElementById("etat-forme-precisions").value.trim().slice(0, 500),
    disciplines_a_eviter:
      etat === "blessure"
        ? [...document.querySelectorAll('input[name="etat-forme-discipline"]:checked')].map((cb) => cb.value)
        : []
  };
}

export async function confirmerGenerationTraining() {
  const etatForme = lireEtatFormeSaisi();
  fermerModalEtatForme();
  await lancerAction("/api/generer-training", document.getElementById("btn-generer-training"), etatForme);
}

export async function lancerAction(url, btn, corps = null) {
  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "En cours...";
  if (url.includes("generer-training")) {
    const etatTxt = corps && corps.etat && corps.etat !== "rien" ? ` (état : ${ETATS_FORME[corps.etat] || corps.etat})` : "";
    afficherToast(
      `Génération du plan IA selon le profil « ${state.profilEntrainementActif?.nom_profil || "actif"} »${etatTxt}...`,
      "info",
      true
    );
  }

  try {
    const data = await api.apiPostAction(url, corps);

    if (url.includes("sync-garmin")) {
      const recup = data.recuperation || {};
      const nbJours = recup.jours || 0;
      const morceaux = [`${data.nouvelles_seances ?? 0} nouvelle(s) séance(s)`];
      if (data.seances_validees) {
        morceaux.push(`${data.seances_validees} séance(s) du planning validée(s) automatiquement`);
      }
      if (nbJours) {
        morceaux.push(`récupération : HRV ${recup.hrv}/${nbJours} j, sommeil ${recup.sommeil}/${nbJours} j`);
      }
      const erreursRecup = Object.keys(recup.erreurs || {});
      afficherToast(
        `Synchronisation terminée : ${morceaux.join(" • ")}.` +
          (erreursRecup.length ? ` Données Garmin indisponibles : ${erreursRecup.join(", ")} (détail dans la console du serveur).` : ""),
        erreursRecup.length ? "info" : "success",
        erreursRecup.length > 0
      );
    } else if (url.includes("enrichir-activites")) {
      afficherToast(`${data.seances_enrichies} activité(s) enrichie(s).`, "success");
    } else if (url.includes("generer-training")) {
      afficherToast("Nouveau programme hebdomadaire généré par le Coach IA !", "success");
    }
    await chargerDashboard();
  } catch (e) {
    afficherToast("Erreur : " + e.message, "error", true);
  } finally {
    btn.disabled = false;
    btn.innerText = txtOrig;
  }
}

export async function envoyerVersGarmin(idx, btn) {
  const seance = state.planActuel[idx];
  if (!seance) return;
  const txtOrig = btn.innerText;
  btn.disabled = true;
  btn.innerText = "Envoi...";

  try {
    const data = await api.apiEnvoyerWorkoutGarmin(seance);
    btn.innerText = `Planifié (${data.date_planifiee})`;
    afficherToast(`Séance envoyée sur Garmin Connect pour le ${data.date_planifiee} !`, "success");
  } catch (e) {
    btn.disabled = false;
    btn.innerText = txtOrig;
    afficherToast("Erreur Garmin : " + e.message, "error");
  }
}

export async function chargerDashboard() {
  try {
    const data = await api.apiFetchDashboard();

    state.profilEntrainementActif = data.profil_entrainement || null;
    state.profilsEntrainement = data.profils_entrainement || [];
    majCompteARebours();

    if (data.profil) {
      renderProfilAthlete(data.profil);
    }

    const physio = data.physio || {};
    const acwr = data.macro?.acwr || {};
    document.getElementById("physio-acwr").innerText = acwr.disponible ? `${acwr.acwr}` : "-";
    document.getElementById("physio-acwr-sub").innerText = acwr.statut || "Données insuffisantes";
    document.getElementById("physio-hrv").innerText = physio.hrv_nuit ? `${physio.hrv_nuit} ms` : "-";
    document.getElementById("physio-date").innerText = physio.date || "-";
    document.getElementById("physio-rhr").innerText = physio.fc_repos ? `${physio.fc_repos} bpm` : "-";
    // Sous-titre : FC de repos de référence (nuits mesurées en priorité) et origine du dernier relevé
    const rhrSub = document.getElementById("physio-rhr-sub");
    if (rhrSub) {
      const reference = physio.fc_repos_reference ? `Réf. ${physio.fc_repos_reference} bpm` : "Réf. -";
      const origine = physio.fc_repos ? (physio.fc_repos_de_nuit ? " · nuit" : " · relevé de jour") : "";
      rhrSub.innerText = `${reference}${origine}`;
      rhrSub.title = physio.fc_repos_reference_methode
        ? `Référence : ${physio.fc_repos_reference_methode}. Sans port de la montre la nuit, Garmin relève la FC de repos en journée (valeur surestimée).`
        : "";
    }
    document.getElementById("physio-tr").innerText = physio.training_readiness ? `${physio.training_readiness}/100` : "-";
    document.getElementById("physio-sleep").innerText = physio.score_sommeil ? `${physio.score_sommeil}/100` : "-";

    state.planningExcelActuel = data.planning_excel || { actif: false };
    const macroVal = document.getElementById("excel-macro-val");
    const macroSub = document.getElementById("excel-macro-sub");
    if (state.planningExcelActuel.actif && state.planningExcelActuel.semaine_a_planifier) {
      const c = state.planningExcelActuel.semaine_a_planifier;
      macroVal.innerText = `${c.semaine_code} • ${c.volume_total_min} min`;
      macroSub.innerText = c.phase || "Plan actif";
    } else {
      macroVal.innerText = "Non importé";
      macroSub.innerText = "Importer ou générer trame";
    }
    renderPageProgrammeExcel(state.planningExcelActuel);

    renderPlanIA(data.rapport);

    state.toutesActivites = data.activites || [];
    renderActivites();

    state.activitesIgnorees = data.ignorees || [];
    const btnIgn = document.getElementById("ignorees-btn");
    const cntIgn = document.getElementById("ignorees-count");
    if (btnIgn && cntIgn) {
      if (state.activitesIgnorees.length > 0) {
        cntIgn.innerText = `${state.activitesIgnorees.length}`;
        btnIgn.classList.remove("hidden");
      } else {
        btnIgn.classList.add("hidden");
      }
    }

    renderGraphiques(data.macro, state.toutesActivites);
  } catch (e) {
    console.error("Erreur chargement dashboard:", e);
    afficherToast("Erreur de chargement du tableau de bord : " + e.message, "error");
  }
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    fermerDetailDrawer();
    fermerModalObjectif();
    fermerModalProfil();
    fermerModalMuscu();
    fermerModalNoteExcel();
    fermerModalCorbeille();
  }
});

// Exposition globale pour les attributs HTML (onclick, onchange, oninput) en mode ES Module
Object.assign(window, {
  activerProfilObjectifSelectionne,
  afficherToast,
  ajouterExerciceMuscu,
  ajouterObjectifIntermediaire,
  ajouterSerieMuscu,
  ajusterSerieMuscu,
  allerSemaineCibleExcel,
  changerModeVueQuotidien,
  changerOnglet,
  changerSousOngletExcel,
  changerStatutSeanceExcel,
  chargerDashboard,
  choisirExerciceMuscu,
  collecterPayloadProfilObjectif,
  correspondDisciplineExcel,
  definirSerieMuscu,
  dupliquerSeanceMuscu,
  enregistrerMusculation,
  enregistrerNoteSeanceExcel,
  enregistrerProfilAthlete,
  enregistrerProfilObjectif,
  envoyerVersGarmin,
  escapeHtml,
  fermerDetailDrawer,
  confirmerGenerationTraining,
  fermerModalCorbeille,
  fermerModalEtatForme,
  fermerModalMuscu,
  fermerModalNoteExcel,
  fermerModalObjectif,
  fermerModalProfil,
  filtrerHistorique,
  formaterDateFr,
  formaterDureeMin,
  genererMacroPlanningExcelIA,
  genererOptionsExercices,
  genererTrameDepuisProfil,
  importerPlanningExcel,
  lancerAction,
  majApercuEcheanceObjectif,
  majChampsEtatForme,
  majCompteARebours,
  majCompteurSeancesObjectif,
  majCompteurSousOngletExcel,
  majObjectifIntermediaire,
  naviguerSemaineExcel,
  nouveauProfilObjectif,
  ouvrirDetailSeance,
  ouvrirEditionMusculation,
  ouvrirModalCorbeille,
  ouvrirModalEtatForme,
  ouvrirModalMuscu,
  ouvrirModalNoteExcel,
  ouvrirModalObjectif,
  ouvrirModalProfil,
  ouvrirSemaineDansQuotidien,
  peuplerSelecteurProfilsObjectif,
  recalculerZ2AutoSite,
  reinitialiserFiltresExcel,
  remplirFormulaireObjectif,
  renderActivites,
  renderDetailLaps,
  renderDetailMusculation,
  renderDetailTelemetryChart,
  renderDetailZonesFC,
  renderExercicesMuscu,
  renderFeuilleBruteActive,
  renderGraphiques,
  renderLigneSeanceExcel,
  renderObjectifsIntermediaires,
  renderPageProgrammeExcel,
  renderPlanIA,
  renderPlanningQuotidienExcel,
  renderProfilAthlete,
  renderReglesEtFeuillesBrutesExcel,
  renderReperesEtNutritionExcel,
  renderSelecteursJoursObjectif,
  renderVueMacroHebdoExcel,
  restaurerSeance,
  selectionnerFeuilleBruteExcel,
  selectionnerProfilObjectifForm,
  styleBadgeDiscipline,
  styleBadgeStatutExcel,
  supprimerExerciceMuscu,
  supprimerObjectifIntermediaire,
  supprimerProfilObjectifSelectionne,
  supprimerSeance,
  supprimerSerieMuscu,
  toggleFormatPersonnalise,
  toggleJourFixeObjectif,
  toggleJourReposObjectif,
  toggleModeIaProfilObjectif
});

document.addEventListener("DOMContentLoaded", () => {
  const hash = (window.location.hash || "").replace("#", "");
  if (["plan", "excel", "charts", "history"].includes(hash)) {
    changerOnglet(hash);
  }
  chargerDashboard();
});